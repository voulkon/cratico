import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useTranslation } from '../contexts/TranslationContext';
import organizationApi from '../api/organizationApi';
import {
  ChevronDown,
  ChevronRight,
  ExternalLinkIcon,
  LoaderIcon,
  OrganizationIcon,
  UnitIcon,
  UserIcon,
} from './Icons';
import './org-chart.css';

const NODE_ICONS = {
  organization: OrganizationIcon,
  unit: UnitIcon,
  signer: UserIcon,
};

const ROOT_PATH = 'root';

const getChildKey = (parentPath, child, index) =>
  `${parentPath}/${child.type}:${child.id}:${child.position_id ?? index}`;

const OrgChartTreeNode = ({
  node,
  path,
  nodesById,
  onToggle,
  onRetry,
  onViewDetails,
}) => {
  const { t } = useTranslation();
  const entry = nodesById[path] || {};
  const hasChildren = Boolean(node.has_children);
  const expanded = Boolean(entry.expanded);
  const childList = Array.isArray(entry.children) ? entry.children : [];
  const loading = Boolean(entry.loading);
  const error = entry.error;

  const Icon = NODE_ICONS[node.type] || UserIcon;

  return (
    <li className={`org-tree-node org-tree-node--${node.type}`}>
      <div className="org-node-card">
        <button
          type="button"
          className="org-node-main"
          onClick={() => {
            if (hasChildren) {
              onToggle(path, node);
            } else {
              onViewDetails(node);
            }
          }}
          aria-expanded={hasChildren ? expanded : undefined}
          title={
            hasChildren
              ? expanded
                ? t('organizations.collapse')
                : t('organizations.expand')
              : t('organizations.viewDetails')
          }
        >
          <span className="org-node-icon" aria-hidden="true">
            <Icon size={16} />
          </span>
          <span className="org-node-text">
            <span className="org-node-name">
              {node.name || t('organizations.unknownOrganization')}
            </span>
            {node.title && <span className="org-node-title">{node.title}</span>}
          </span>
          {hasChildren && (
            <span className="org-node-chevron" aria-hidden="true">
              {expanded ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
            </span>
          )}
        </button>
        <button
          type="button"
          className="org-node-details"
          onClick={() => onViewDetails(node)}
          aria-label={t('organizations.viewDetails')}
          title={t('organizations.viewDetails')}
        >
          <ExternalLinkIcon size={14} aria-hidden="true" />
        </button>
      </div>

      {expanded && (
        <div className="org-tree-children">
          {loading && (
            <div className="org-tree-status" role="status">
              <LoaderIcon
                className="org-tree-spinner"
                size={14}
                aria-hidden="true"
              />
              <span>{t('organizations.loadingChildren')}</span>
            </div>
          )}
          {error && (
            <div className="org-tree-status org-tree-status--error" role="alert">
              <span>{error}</span>
              <button
                type="button"
                className="org-tree-retry"
                onClick={() => onRetry(path, node)}
              >
                {t('organizations.retry')}
              </button>
            </div>
          )}
          {!loading && !error && childList.length > 0 && (
            <ul className="org-tree-list">
              {childList.map((child, index) => {
                const childPath = getChildKey(path, child, index);
                return (
                  <OrgChartTreeNode
                    key={childPath}
                    node={child}
                    path={childPath}
                    nodesById={nodesById}
                    onToggle={onToggle}
                    onRetry={onRetry}
                    onViewDetails={onViewDetails}
                  />
                );
              })}
            </ul>
          )}
        </div>
      )}
    </li>
  );
};

const OrgChartViewer = ({ orgUid, onNodeClick }) => {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [chart, setChart] = useState(null);
  const [nodesById, setNodesById] = useState({});
  const [loading, setLoading] = useState(Boolean(orgUid));
  const [error, setError] = useState(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [expandingAll, setExpandingAll] = useState(false);
  const expandRunRef = useRef(0);

  useEffect(() => {
    let cancelled = false;

    if (!orgUid) {
      setChart(null);
      setNodesById({});
      setLoading(false);
      setError(null);
      return undefined;
    }

    expandRunRef.current += 1;
    setLoading(true);
    setError(null);
    setExpandingAll(false);
    setNodesById({});

    organizationApi
      .getOrgChart(orgUid)
      .then((data) => {
        if (cancelled) return;
        setChart(data);
        setNodesById({
          [ROOT_PATH]: {
            expanded: Boolean(data?.node?.has_children),
            children: data?.children || [],
            loading: false,
            error: null,
          },
        });
      })
      .catch((err) => {
        console.error('Failed to load organization chart:', err);
        if (!cancelled) {
          setChart(null);
          setError(err.message || t('organizations.errorTitle'));
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [orgUid, reloadKey, t]);

  const handleViewDetails = useCallback(
    (node) => {
      if (onNodeClick) {
        onNodeClick(node.type, node.id);
        return;
      }
      navigate(`/entity/${node.type}/${node.id}`);
    },
    [navigate, onNodeClick]
  );

  const requestChildren = useCallback(
    (path, node) => {
      setNodesById((prev) => ({
        ...prev,
        [path]: {
          ...(prev[path] || {}),
          expanded: true,
          loading: true,
          error: null,
        },
      }));

      organizationApi
        .getOrgChartChildren(orgUid, node.type, node.id)
        .then((data) => {
          setNodesById((prev) => {
            const current = prev[path] || {};
            return {
              ...prev,
              [path]: {
                ...current,
                children: data.children || [],
                loading: false,
                error: null,
              },
            };
          });
        })
        .catch((err) => {
          console.error('Failed to load organization chart children:', err);
          setNodesById((prev) => {
            const current = prev[path] || {};
            return {
              ...prev,
              [path]: {
                ...current,
                children: null,
                loading: false,
                error: err.message || t('organizations.childrenLoadFailed'),
              },
            };
          });
        });
    },
    [orgUid, t]
  );

  const handleToggle = useCallback(
    (path, node) => {
      const current = nodesById[path] || {};
      if (current.expanded) {
        setNodesById((prev) => ({
          ...prev,
          [path]: {
            ...(prev[path] || {}),
            expanded: false,
          },
        }));
        return;
      }

      if (Array.isArray(current.children)) {
        setNodesById((prev) => ({
          ...prev,
          [path]: {
            ...(prev[path] || {}),
            expanded: true,
            error: null,
          },
        }));
        return;
      }

      requestChildren(path, node);
    },
    [nodesById, requestChildren]
  );

  const handleRetry = useCallback(
    (path, node) => {
      requestChildren(path, node);
    },
    [requestChildren]
  );

  const handleCollapseAll = useCallback(() => {
    expandRunRef.current += 1;
    setExpandingAll(false);
    setNodesById((prev) => {
      const next = {};
      Object.entries(prev).forEach(([path, entry]) => {
        next[path] = {
          ...entry,
          expanded: false,
          loading: false,
        };
      });
      return next;
    });
  }, []);

  const handleExpandAll = useCallback(async () => {
    if (!chart?.node?.has_children) return;

    const runId = expandRunRef.current + 1;
    expandRunRef.current = runId;
    setExpandingAll(true);

    const currentState = nodesById;
    const nextState = {};
    Object.entries(currentState).forEach(([path, entry]) => {
      nextState[path] = {
        ...entry,
        expanded: true,
        loading: false,
        error: null,
      };
    });
    nextState[ROOT_PATH] = {
      ...(nextState[ROOT_PATH] || {}),
      expanded: true,
      children: chart.children || [],
      loading: false,
      error: null,
    };
    setNodesById({ ...nextState });

    const queue = [];
    const scheduled = new Set();

    const scheduleChildren = (parentPath, children) => {
      (children || []).forEach((child, index) => {
        if (!child.has_children) return;
        const childPath = getChildKey(parentPath, child, index);
        if (scheduled.has(childPath)) return;
        scheduled.add(childPath);
        queue.push({ path: childPath, node: child });
      });
    };

    const scheduleLoadedTree = (parentPath, children) => {
      (children || []).forEach((child, index) => {
        if (!child.has_children) return;
        const childPath = getChildKey(parentPath, child, index);
        if (!scheduled.has(childPath)) {
          scheduled.add(childPath);
          queue.push({ path: childPath, node: child });
        }
        const entry = currentState[childPath];
        if (entry && Array.isArray(entry.children)) {
          scheduleLoadedTree(childPath, entry.children);
        }
      });
    };

    scheduleLoadedTree(ROOT_PATH, chart.children || []);

    while (queue.length > 0) {
      if (expandRunRef.current !== runId) return;

      const batch = queue.splice(0, queue.length);
      const results = await Promise.all(
        batch.map(async ({ path, node }) => {
          const existing = currentState[path];
          if (existing && Array.isArray(existing.children)) {
            return { path, node, children: existing.children, error: null };
          }
          try {
            const data = await organizationApi.getOrgChartChildren(
              orgUid,
              node.type,
              node.id
            );
            return { path, node, children: data.children || [], error: null };
          } catch (err) {
            console.error(
              'Failed to load organization chart children:',
              err
            );
            return {
              path,
              node,
              children: null,
              error: err.message || t('organizations.childrenLoadFailed'),
            };
          }
        })
      );

      if (expandRunRef.current !== runId) return;

      results.forEach(({ path, children, error: childError }) => {
        nextState[path] = {
          expanded: true,
          children,
          loading: false,
          error: childError,
        };
        if (!childError) {
          scheduleChildren(path, children);
        }
      });

      setNodesById({ ...nextState });
    }

    if (expandRunRef.current === runId) {
      setExpandingAll(false);
    }
  }, [chart, nodesById, orgUid, t]);

  if (loading) {
    return (
      <div className="org-chart-state" role="status">
        <LoaderIcon
          className="org-chart-spinner"
          size={24}
          aria-hidden="true"
        />
        <p>{t('organizations.loadingChart')}</p>
      </div>
    );
  }

  if (error) {
    return (
      <div className="org-chart-state org-chart-state--error" role="alert">
        <h2>{t('organizations.errorTitle')}</h2>
        <p>{t('organizations.failedToLoad', { message: error })}</p>
        <button
          type="button"
          className="org-chart-retry"
          onClick={() => setReloadKey((key) => key + 1)}
        >
          {t('organizations.retry')}
        </button>
      </div>
    );
  }

  if (!chart?.node) {
    return (
      <div className="org-chart-state">
        <p>{t('organizations.unknownOrganization')}</p>
      </div>
    );
  }

  const hasChildren = Boolean(chart.node.has_children);

  return (
    <div className="org-chart-container">
      <div className="org-chart-toolbar">
        <button
          type="button"
          className="org-chart-action"
          onClick={handleExpandAll}
          disabled={!hasChildren || expandingAll}
        >
          {expandingAll
            ? t('organizations.expandingAll')
            : t('organizations.expandAll')}
        </button>
        <button
          type="button"
          className="org-chart-action"
          onClick={handleCollapseAll}
          disabled={!hasChildren}
        >
          {t('organizations.collapseAll')}
        </button>
      </div>
      <ul className="org-tree-list org-tree-list--root">
        <OrgChartTreeNode
          node={chart.node}
          path={ROOT_PATH}
          nodesById={nodesById}
          onToggle={handleToggle}
          onRetry={handleRetry}
          onViewDetails={handleViewDetails}
        />
      </ul>
    </div>
  );
};

export default OrgChartViewer;
