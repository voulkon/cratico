import React, { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { useTranslation } from '../contexts/TranslationContext';
import { useAuth } from '../contexts/AuthContext';
import apiClient from '../api/client';
import { useDecisionOneLiner } from '../hooks/useDecisionOneLiner';
import { useSkipAiConfirmation } from '../hooks/useSkipAiConfirmation';
import CollapsibleCard from './CollapsibleCard';
import DecisionCounterparts from './DecisionCounterparts';
import OneLinerAttemptsCard from './OneLinerAttemptsCard';
import './DecisionCard.css';

import {PenIcon, EyeIcon, DownloadIcon, ExternalLinkIcon, BookOpenIcon, AlertIcon} from './Icons.js';

import { getMainRecipient, getDecisionTotalAmount, getCounterpartAmount, getCounterpartEntities } from '../utils/decisionUtils';
import { formatDate } from '../utils/dateUtils';

const DecisionCard = ({ decision, formatAmount, index, isLastItem, onViewDocumentContent }) => {
  const { t } = useTranslation();
  const navigate = useNavigate();

 // Document content (self-contained)
  const [docContent, setDocContent] = useState(null);
  const [docStatus, setDocStatus] = useState(null);
  const [docMeta, setDocMeta] = useState(null);
  const [docLoading, setDocLoading] = useState(false);
  const docPollRef = useRef(null);

  // One-liner (seeded from the list payload; full attempts loaded on demand)
  const { isLoaded, isSignedIn } = useAuth();
  const skipAiConfirmation = useSkipAiConfirmation(isLoaded && isSignedIn);
  const [oneLinerData, setOneLinerData] = useState(null);

  // Content is fetched only when its collapsible section opens.
  const [docOpen, setDocOpen] = useState(false);

  const [entityRelationships, setEntityRelationships] = useState(null);

 // Fetch document content
  const fetchDocumentContent = useCallback(async () => {
    try {
      setDocLoading(true);
      const response = await apiClient.get(`/decisions/${decision.id}/content/`);
      const data = response.data;
      setDocStatus(data.status);
      if (data.status === 'COMPLETED' && data.raw_text) {
        setDocContent(data.raw_text);
        setDocMeta({
          character_count: data.character_count,
          page_count: data.page_count,
          extraction_provider: data.extraction_provider,
          processing_time_ms: data.processing_time_ms,
        });
      } else {
        setDocContent(null);
        setDocMeta(null);
      }
    } catch {
      setDocStatus('ERROR');
    } finally {
      setDocLoading(false);
    }
  }, [decision.id]);

  // One-liner history (running/failed attempts) is not in the list payload;
  // pull the detail row only when a one-liner request needs syncing.
  const fetchOneLinerDetail = useCallback(async () => {
    try {
      const response = await apiClient.get(`/decisions/${decision.id}/`);
      const data = response.data;
      if (data?.one_liners !== undefined) {
        setOneLinerData({
          attempts: data.one_liners || [],
          defaultId: data.default_one_liner?.id ?? null,
        });
      }
    } catch {
      // silently fail
    }
  }, [decision.id]);

  // Load content lazily: a collapsed card must not fan out one request
  // per list row.
  const handleDocumentToggle = (open) => {
    setDocOpen(open);
    if (open && decision.has_document_content && docStatus === null && !docLoading) {
      fetchDocumentContent();
    }
  };

  // Polling for document extraction
  useEffect(() => {
    if (docStatus === 'PENDING' || docStatus === 'PROCESSING') {
      docPollRef.current = setInterval(fetchDocumentContent, 4000);
    } else {
      if (docPollRef.current) { clearInterval(docPollRef.current); docPollRef.current = null; }
    }
    return () => { if (docPollRef.current) clearInterval(docPollRef.current); };
    // eslint-disable-next-line no-restricted-syntax
  }, [docStatus, fetchDocumentContent]);

  // Check if entity data is already included in decision (from optimized endpoint)
  const hasPreloadedEntityData = decision.entity_amount !== undefined
    || decision.main_recipient !== undefined
    || decision.entities !== undefined;

  const listOneLinerAttempts = useMemo(() => {
    if (Array.isArray(decision.one_liners)) return decision.one_liners;
    if (decision.one_liner) {
      return [
        {
          id: decision.default_one_liner?.id ?? 'list-one-liner',
          attempt: 1,
          status: 'COMPLETED',
          one_liner: decision.one_liner,
          model: decision.one_liner_model || null,
        },
      ];
    }
    return [];
  }, [
    decision.one_liners,
    decision.one_liner,
    decision.default_one_liner,
    decision.one_liner_model,
  ]);
  const oneLinerAttempts = oneLinerData ? oneLinerData.attempts : listOneLinerAttempts;
  const defaultOneLinerId = oneLinerData
    ? oneLinerData.defaultId
    : (decision.default_one_liner?.id ?? (decision.one_liner ? 'list-one-liner' : null));

  const { requesting: oneLinerRequesting, requestOneLiner } = useDecisionOneLiner({
    decisionRef: decision.id,
    attempts: oneLinerAttempts,
    refresh: fetchOneLinerDetail,
    errorMessage: t('decisionDetail.oneLinerFailed', 'One-liner generation failed'),
  });

  const handleRequestOneLiner = () => {
    const hasCurrent = oneLinerAttempts.some(
      (a) => a.status === 'COMPLETED' && a.one_liner
    );
    requestOneLiner(hasCurrent);
  };

  // Request extraction (reuse parent callback or direct call)
  const handleRequestContent = async () => {
    try {
      await apiClient.post(`/ai/decisions/${decision.id}/extract/`);
      setDocStatus('PENDING');
    } catch {
      // silently fail
    }
  };

  const handleOrganizationClick = (organizationUid) => {
    navigate(`/entity/organization/${organizationUid}`);
  };

  const handleSignerClick = (signerUid) => {
    navigate(`/entity/signer/${signerUid}`);
  };

  const handleEntityClick = (afm) => {
    navigate(`/entity/afm/${afm}`);
  };

  // NEW: Handle ADA click to navigate to decision detail page
  const handleAdaClick = () => {
    navigate(`/decision/${decision.id}`);
  };

  // Populate entity relationships from preloaded data (avoids N+1 API calls)
  useEffect(() => {
    if (decision.entities && !entityRelationships) {
      setEntityRelationships({ relationships: decision.entities });
    }
  }, [decision.entities, entityRelationships]);

  // NOTE: The auto-fetch useEffect was intentionally removed.
  // Entity data is now embedded in the decision list response by the backend
  // (via serialize_decision_with_entities + batch prefetch).  If a backend
  // endpoint still omits entities, the card gracefully degrades to showing
  // only the decision-level amount and the user can click "View Entities"
  // to fetch on demand.

  // Use utility functions to calculate recipient and amount
  const mainRecipient = getMainRecipient(decision, entityRelationships, hasPreloadedEntityData);
  const decisionTotalAmount = getDecisionTotalAmount(
    decision,
    entityRelationships,
    hasPreloadedEntityData,
    mainRecipient
  );
  const counterpartAmount = getCounterpartAmount(decision);
  const counterpartEntities = getCounterpartEntities(decision);
  const counterpartList = counterpartEntities || [];
  const viewedCounterpart = counterpartEntities?.find(
    (ent) => ent.entity?.afm === decision.counterpart_afm
  );
  const isMultiCounterpart = counterpartList.length > 1;
  const counterpartSum = counterpartList.reduce(
    (sum, ent) => sum + (ent.total_amount || 0),
    0
  );
  const totalAmountToShow =
    decisionTotalAmount ?? counterpartAmount ?? (counterpartSum || null);
  const totalAmountLabel = formatAmount(totalAmountToShow);
  const hideCounterpartAmounts =
    !isMultiCounterpart &&
    !!totalAmountLabel &&
    (counterpartList.length === 0 ||
      (counterpartList.length === 1 &&
        Number(counterpartList[0].total_amount || 0) === Number(totalAmountToShow)));

  return (
    <div className={`decision-card ${isLastItem ? 'last-item' : ''}`}>

      {/* Clickable Title */}
      <button
        className="decision-subject clickable-title"
        onClick={handleAdaClick}
        title={t('decisionCard.viewDecisionDetails')}
      >
        {decision.subject}
      </button>

      {/* Quick AI summary — same one-liner shell as the detail page */}
      <OneLinerAttemptsCard
        variant="summary"
        attempts={oneLinerAttempts}
        defaultOneLinerId={defaultOneLinerId}
        onRegenerate={handleRequestOneLiner}
        requesting={oneLinerRequesting}
        skipConfirmation={!!skipAiConfirmation}
      />

      {/* Organization — first fact under the title, no icon */}
      {decision.organization && (
        <div className="decision-org-above" title={t('decisionCard.organization')}>
          <button
            className="metadata-value clickable"
            onClick={(e) => {
              e.stopPropagation();
              handleOrganizationClick(decision.organization.uid);
            }}
          >
            {decision.organization.label}
          </button>
        </div>
      )}

      {/* Amount and counterparts. One counterpart: amount then counterpart.
          Several: counterpart rows with the total aligned to the amount column. */}
      <div className="decision-main-info">
        <div className="info-content">
          {isMultiCounterpart ? (
            <DecisionCounterparts
              entities={counterpartEntities}
              counterpartAmount={counterpartAmount}
              viewedCounterpart={viewedCounterpart}
              mainRecipient={mainRecipient}
              onEntityClick={handleEntityClick}
              formatAmount={formatAmount}
              totalAmount={totalAmountToShow}
            />
          ) : (
            <>
              {totalAmountLabel && (
                <div className="amount-display">{totalAmountLabel}</div>
              )}
              <DecisionCounterparts
                entities={counterpartEntities}
                counterpartAmount={counterpartAmount}
                viewedCounterpart={viewedCounterpart}
                mainRecipient={mainRecipient}
                onEntityClick={handleEntityClick}
                formatAmount={formatAmount}
                hideAmounts={hideCounterpartAmounts}
              />
            </>
          )}
        </div>
      </div>

      {/* Date (no icon) and Decision Type */}
      <div className="decision-header-info">
        <div className="decision-date-prominent" title={t('decisionCard.issueDate')}>
          <span className="date-value">
            {formatDate(decision.issue_date)}
          </span>
        </div>

        {decision.decision_type && (
          <div className="decision-type-badge" title={t('decisionCard.decisionType')}>
            {decision.decision_type.label}
          </div>
        )}
      </div>

      {/* Signers */}
      {decision.signers && decision.signers.length > 0 && (
        <div className="decision-signers-below" title={decision.signers.length > 1 ? t('decisionCard.signers') : t('decisionCard.signer')}>
          <PenIcon size={14} />
          {decision.signers.map((signer, idx) => (
            <React.Fragment key={signer.uid}>
              {idx > 0 && <span className="separator">, </span>}
              <button
                className="metadata-value clickable"
                onClick={(e) => {
                  e.stopPropagation();
                  handleSignerClick(signer.uid);
                }}
              >
                {signer.first_name} {signer.last_name}
              </button>
            </React.Fragment>
          ))}
        </div>
      )}

      {/* External links — compact icon actions (labels hide on mobile) */}
      <div className="document-actions">
        {decision.ada && (
          <a
            href={`https://diavgeia.gov.gr/decision/view/${decision.ada}`}
            target="_blank"
            rel="noopener noreferrer"
            className="document-link external"
            title={t('decisionCard.viewOnDiavgeia')}
            aria-label={t('decisionCard.viewOnDiavgeia')}
          >
            <ExternalLinkIcon size={14} />
            <span className="document-link-label">{decision.ada}</span>
          </a>
        )}

        {decision.ada && (
          <a
            href={`https://diavgeia.gov.gr/doc/${decision.ada}?inline=true`}
            target="_blank"
            rel="noopener noreferrer"
            className="document-link view"
            title={t('decisionCard.viewOriginalDocument')}
            aria-label={t('decisionCard.viewDocument')}
          >
            <EyeIcon size={14} />
            <span className="document-link-label">{t('decisionCard.viewDocument')}</span>
          </a>
        )}

        {decision.document_url && (
          <a
            href={decision.document_url}
            target="_blank"
            rel="noopener noreferrer"
            className="document-link download"
            title={t('decisionCard.downloadOriginalDocument')}
            aria-label={t('decisionCard.downloadDocument')}
          >
            <DownloadIcon size={14} />
            <span className="document-link-label">{t('decisionCard.downloadDocument')}</span>
          </a>
        )}
      </div>

 {/* Document Content (collapsible) */}
      <CollapsibleCard
        title={
          <span className="dc-collapsible-title">
            <BookOpenIcon size={14} /> {t('decisionCard.documentContent')}
          </span>
        }
        subtitle={
          docStatus === 'COMPLETED' && docMeta ? (
            <span className="dc-collapsible-subtitle">
              {docMeta.character_count?.toLocaleString() || '?'} chars
              {docMeta.page_count != null && ` · ${docMeta.page_count}p`}
              {docMeta.extraction_provider && ` · ${docMeta.extraction_provider}`}
            </span>
          ) : null
        }
        open={docOpen}
        onToggle={handleDocumentToggle}
        className="dc-collapsible dc-content-collapsible"
      >
        {docStatus === 'COMPLETED' && docContent ? (
          <div className="dc-collapsible-body">
            <ReactMarkdown remarkPlugins={[remarkGfm]}>
              {docContent}
            </ReactMarkdown>
          </div>
        ) : docStatus === 'PENDING' || docStatus === 'PROCESSING' ? (
          <div className="dc-collapsible-placeholder">
            <div className="spinner" /><p>{t('decisionCard.extractionInProgress')}</p>
          </div>
        ) : docStatus === 'FAILED' ? (
          <div className="dc-collapsible-placeholder">
            <AlertIcon size={20} />
            <p>{t('decisionCard.extractionFailed')}</p>
            <button className="document-link" onClick={handleRequestContent}>{t('decisionCard.retry')}</button>
          </div>
        ) : docStatus === 'NOT_FOUND' || !decision.has_document_content ? (
          <div className="dc-collapsible-placeholder">
            <BookOpenIcon size={20} />
            <p>{t('decisionCard.noDocumentContent')}</p>
            <button className="document-link" onClick={handleRequestContent}>{t('decisionCard.requestExtraction')}</button>
          </div>
        ) : docLoading ? (
          <div className="dc-collapsible-placeholder">
            <div className="spinner" /><p>{t('common.loading')}</p>
          </div>
        ) : null}
      </CollapsibleCard>
    </div>
  );
};

export default DecisionCard;
