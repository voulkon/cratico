import React, { useEffect, useRef, useState } from 'react';
import PropTypes from 'prop-types';
import { useTranslation } from '../contexts/TranslationContext';
import { formatDate } from '../utils/dateUtils';
import { formatCostUsd } from '../utils/format';
import {
  getAIModels,
  getModelPreference,
  getOneLinerEstimate,
} from '../api/aiApi';
import { AlertIcon, ChevronDown, LoaderIcon, QuoteIcon } from './Icons';
import AppDialog from './AppDialog';
import ModelDropdown from './ModelDropdown';
import './DecisionAICards.css';

/**
 * OneLinerAttemptsCard — current one-liner plus its attempt history.
 *
 * Variants:
 *   summary – current/default one-liner inline with a compact icon-only
 *             create/regenerate control, plus any running attempts.
 *   history – older completed attempts and failures, rendered further down
 *             the page; returns null when there is nothing to show.
 *
 * Props:
 *   attempts             – [{ id, attempt, status, model, one_liner,
 *                             prompt_kind, extraction_provider, cost_usd,
 *                             completed_at, error_message }]
 *   defaultOneLinerId    – id of the currently selected one-liner
 *   onRegenerate         – () => void
 *   requesting           – true while the request is in flight
 *   variant              – 'summary' (default) | 'history'
 *   requiresAuth         – prompt sign-in instead of running the action
 */
const OneLinerAttemptsCard = ({
  attempts,
  defaultOneLinerId,
  onRegenerate,
  requesting,
  variant,
  requiresAuth,
  decisionRef,
}) => {
  const { t } = useTranslation();
  const [confirmRegenerate, setConfirmRegenerate] = useState(false);
  const [estimate, setEstimate] = useState(null);
  const [estimateLoading, setEstimateLoading] = useState(false);
  const [models, setModels] = useState([]);
  const [defaultModel, setDefaultModel] = useState(null);
  const [selectedModel, setSelectedModel] = useState(null);
  const [selectedOneLinerId, setSelectedOneLinerId] = useState(null);
  const [variantsHover, setVariantsHover] = useState(false);
  const [variantsPinned, setVariantsPinned] = useState(false);
  const estimateRequestRef = useRef(0);
  const initialModelAppliedRef = useRef(false);
  const variantsRef = useRef(null);
  const variantsOpen = variantsHover || variantsPinned;

  useEffect(() => {
    setSelectedOneLinerId(null);
  }, [defaultOneLinerId]);

  useEffect(() => {
    if (!variantsOpen) return undefined;
    const handlePointer = (event) => {
      if (variantsRef.current && !variantsRef.current.contains(event.target)) {
        setVariantsHover(false);
        setVariantsPinned(false);
      }
    };
    const handleKey = (event) => {
      if (event.key === 'Escape') {
        setVariantsHover(false);
        setVariantsPinned(false);
      }
    };
    document.addEventListener('mousedown', handlePointer);
    document.addEventListener('keydown', handleKey);
    return () => {
      document.removeEventListener('mousedown', handlePointer);
      document.removeEventListener('keydown', handleKey);
    };
  }, [variantsOpen]);

  const pending = attempts.filter(
    (a) => a.status === 'RUNNING' || a.status === 'PENDING'
  );
  const completed = attempts.filter((a) => a.status === 'COMPLETED' && a.one_liner);
  const failed = attempts.filter((a) => a.status === 'FAILED');

  const current =
    completed.find((a) => a.id === selectedOneLinerId) ||
    completed.find((a) => a.id === defaultOneLinerId) ||
    completed[0] ||
    null;
  const history = completed.filter((a) => a !== current);

  const actionLabel = current
    ? t('decisionDetail.regenerateOneLiner', 'Regenerate one-liner')
    : t('decisionDetail.createOneLiner', 'Create summary');

  const fetchEstimate = (model) => {
    if (decisionRef == null) {
      setEstimate(null);
      setEstimateLoading(false);
      return;
    }
    const requestId = ++estimateRequestRef.current;
    setEstimate(null);
    setEstimateLoading(true);
    getOneLinerEstimate(decisionRef, model || null)
      .then((data) => {
        if (requestId === estimateRequestRef.current) setEstimate(data || null);
      })
      .catch(() => {
        if (requestId === estimateRequestRef.current) setEstimate(null);
      })
      .finally(() => {
        if (requestId === estimateRequestRef.current) setEstimateLoading(false);
      });
  };

  const openRegenerateDialog = () => {
    estimateRequestRef.current += 1;
    initialModelAppliedRef.current = false;
    setConfirmRegenerate(true);
    setEstimate(null);
    setEstimateLoading(false);
    setModels([]);
    setDefaultModel(null);
    setSelectedModel(null);

    getAIModels()
      .then((data) => {
        setModels(data?.models || []);
        setDefaultModel(data?.default_model || null);
      })
      .catch(() => {});

    getModelPreference()
      .then((pref) => pref?.preferred_model || '')
      .catch(() => '')
      .then((initial) => {
        if (initialModelAppliedRef.current) return;
        initialModelAppliedRef.current = true;
        setSelectedModel(initial);
      });
  };

  const handleAction = () => {
    if (requiresAuth) {
      window.dispatchEvent(new CustomEvent('authRequired', {
        detail: {
          supertitle: t('auth.signInToAi', 'AI Summary'),
          message: t('auth.aiSignInExplanation', 'Sign in to generate AI summaries. AI usage is tied to your account.')
        }
      }));
      return;
    }
    if (current) {
      openRegenerateDialog();
      return;
    }
    onRegenerate?.();
  };

  const handleModelChange = (modelId) => {
    initialModelAppliedRef.current = true;
    estimateRequestRef.current += 1;
    setSelectedModel(modelId || '');
    setEstimate(null);
    setEstimateLoading(false);
  };

  const handleConfirmRegenerate = () => {
    setConfirmRegenerate(false);
    onRegenerate?.(selectedModel || null);
  };

  const renderHistoryItem = (a) => {
    const isDefault = defaultOneLinerId === a.id;
    return (
      <div key={`ol-${a.id}`} className="ai-summary-item">
        <div className="ai-summary-item-header">
          <span className="ai-model-badge">
            #{a.attempt} {a.model || t('decisionCard.defaultModel')}
            {isDefault && (
              <span title={t('decisionDetail.oneLinerDefault', 'Current one-liner')}> ★</span>
            )}
          </span>
          <span className="ai-summary-item-cost">
            {a.prompt_kind && `${a.prompt_kind}`}
            {a.extraction_provider && ` · ${a.extraction_provider}`}
            {a.cost_usd && ` · $${a.cost_usd}`}
            {a.completed_at && ` · ${formatDate(a.completed_at)}`}
          </span>
        </div>
        <div className="ai-summary-text one-liner-text">{a.one_liner}</div>
      </div>
    );
  };

  const renderPending = (a) => (
    <div key={`ol-running-${a.id}`} className="ai-summary-item ai-summary-item--running">
      <div className="ai-summary-item-header">
        <span className="ai-model-badge">{a.model || t('decisionCard.defaultModel')}</span>
        <div className="spinner ai-summary-spinner" />
      </div>
      <p className="ai-summary-item-status">
        #{a.attempt} · {t('decisionDetail.oneLinerRunning', 'Generating one-liner…')}
      </p>
    </div>
  );

  const renderFailed = (a) => (
    <div key={`ol-failed-${a.id}`} className="ai-summary-item ai-summary-item--failed">
      <div className="ai-summary-item-header">
        <span className="ai-model-badge">
          #{a.attempt} {a.model || t('decisionCard.defaultModel')}
        </span>
        <AlertIcon size={14} />
      </div>
      <p className="ai-summary-item-error">
        {a.error_message || t('decisionDetail.oneLinerFailed', 'Η δημιουργία σύνοψης απέτυχε')}
      </p>
    </div>
  );

  if (variant === 'history') {
    if (!history.length && !failed.length) return null;
    return (
      <section
        className="ai-analysis-section ai-analysis-history"
        aria-label={t('decisionDetail.oneLinerHistory', { count: history.length + failed.length })}
      >
        {history.length > 0 && (
          <div className="ai-history-group">
            <span className="ai-history-label">
              {t('decisionDetail.oneLinerHistory', { count: history.length })}
            </span>
            {history.map(renderHistoryItem)}
          </div>
        )}
        {failed.length > 0 && (
          <div className="ai-history-group">
            {failed.map(renderFailed)}
          </div>
        )}
      </section>
    );
  }

  return (
    <>
      <section
        className="ai-analysis-section ai-oneliner-section"
        aria-label={t('decisionDetail.oneLinerAttempts', 'One-liner attempts')}
      >
        {pending.map(renderPending)}

        {current ? (
          <div className="ai-summary-item ai-one-liner-current">
            <div className="ai-summary-text one-liner-text">{current.one_liner}</div>
            <button
              type="button"
              className="ai-summary-icon-btn"
              onClick={handleAction}
              disabled={requesting}
              title={actionLabel}
              aria-label={actionLabel}
            >
              {requesting ? <LoaderIcon className="icon-spin" size={14} /> : <QuoteIcon size={14} />}
            </button>
          </div>
        ) : (
          <div className="ai-one-liner-empty">
            <button
              type="button"
              className="ai-summary-icon-btn ai-summary-icon-btn--create"
              onClick={handleAction}
              disabled={requesting}
              title={actionLabel}
              aria-label={actionLabel}
            >
              {requesting ? <LoaderIcon className="icon-spin" size={14} /> : <QuoteIcon size={14} />}
            </button>
          </div>
        )}

        {completed.length > 1 && (
          <div
            className="ai-one-liner-variants"
            ref={variantsRef}
            onMouseEnter={() => setVariantsHover(true)}
            onMouseLeave={() => setVariantsHover(false)}
          >
            <button
              type="button"
              className="ai-one-liner-variants-trigger"
              onClick={() => setVariantsPinned((open) => !open)}
              aria-haspopup="menu"
              aria-expanded={variantsOpen}
              aria-label={`${t('decisionDetail.oneLinerSelectLabel', 'Choose one-liner')}: ${current?.model || t('decisionCard.defaultModel')}`}
              title={t('decisionDetail.oneLinerSelectLabel', 'Choose one-liner')}
            >
              <span className="ai-one-liner-variants-model">
                {current?.model || t('decisionCard.defaultModel')}
              </span>
              <ChevronDown
                size={12}
                className={`ai-one-liner-variants-chevron${variantsOpen ? ' ai-one-liner-variants-chevron--open' : ''}`}
              />
            </button>
            {variantsOpen && (
              <div
                className="ai-one-liner-variants-menu"
                role="menu"
                aria-label={t('decisionDetail.oneLinerSelectLabel', 'Choose one-liner')}
              >
                {completed.map((a) => {
                  const isActive = current?.id === a.id;
                  const modelLabel = a.model || t('decisionCard.defaultModel');
                  return (
                    <button
                      key={a.id}
                      type="button"
                      role="menuitemradio"
                      aria-checked={isActive}
                      className={`ai-one-liner-variants-option${isActive ? ' ai-one-liner-variants-option--active' : ''}`}
                      onClick={() => {
                        setSelectedOneLinerId(a.id);
                        setVariantsHover(false);
                        setVariantsPinned(false);
                      }}
                      title={[
                        `#${a.attempt}`,
                        modelLabel,
                        a.completed_at ? formatDate(a.completed_at) : null,
                      ].filter(Boolean).join(' · ')}
                    >
                      <span className="ai-one-liner-variants-attempt">#{a.attempt}</span>
                      <span className="ai-one-liner-variants-option-model">{modelLabel}</span>
                    </button>
                  );
                })}
              </div>
            )}
          </div>
        )}
      </section>

      <AppDialog
        open={confirmRegenerate}
        title={t('decisionDetail.regenerateConfirmTitle', 'One-liner already exists')}
        className="ai-regenerate-dialog"
        onClose={() => setConfirmRegenerate(false)}
        actions={
          <>
            <button
              type="button"
              className="app-dialog-btn app-dialog-btn-outline"
              onClick={() => setConfirmRegenerate(false)}
            >
              {t('common.cancel', 'Cancel')}
            </button>
            <button
              type="button"
              className="app-dialog-btn app-dialog-btn-primary"
              onClick={handleConfirmRegenerate}
            >
              {t('decisionDetail.regenerateConfirmAction', 'Regenerate anyway')}
            </button>
          </>
        }
      >
        <p className="app-dialog-message">
          {t(
            'decisionDetail.regenerateConfirmMessage',
            'This decision already has a shared one-liner summary. Pick a different model for a different result, or regenerate with the current model.'
          )}
        </p>
        <div className="ai-one-liner-model-picker">
          <label className="ai-one-liner-model-label">
            {t('decisionDetail.regenerateModelLabel', 'Model')}
          </label>
          <ModelDropdown
            models={models}
            value={selectedModel || ''}
            onChange={handleModelChange}
            disabled={selectedModel === null}
            defaultModel={defaultModel}
            placeholder={t('aiSettings.usePipelineDefault')}
            t={t}
          />
        </div>
        <div className="ai-one-liner-estimate-row">
          <button
            type="button"
            className="ai-one-liner-estimate-btn"
            onClick={() => fetchEstimate(selectedModel)}
            disabled={estimateLoading || decisionRef == null || selectedModel == null}
          >
            {estimateLoading
              ? t('decisionDetail.regenerateCostCalculating', 'Calculating estimated cost…')
              : t('decisionDetail.estimateCost', 'Estimate cost')}
          </button>
        </div>
        {estimate?.pricing_available && estimate.estimated_cost_usd != null && (
          <div className="ai-one-liner-cost">
            <button type="button" className="ai-one-liner-cost-trigger">
              {t('decisionDetail.regenerateCostEstimate', {
                cost: formatCostUsd(estimate.estimated_cost_usd),
                model: estimate.model,
              })}
              <span className="ai-one-liner-cost-popover" role="tooltip">
                <span className="ai-one-liner-cost-row">
                  <span>{t('decisionDetail.costBreakdownInput', 'Input tokens')}</span>
                  <span>
                    {Number(estimate.input_tokens).toLocaleString()} ·{' '}
                    {formatCostUsd(estimate.input_cost_usd)}
                  </span>
                </span>
                <span className="ai-one-liner-cost-row">
                  <span>{t('decisionDetail.costBreakdownSystem', 'System tokens')}</span>
                  <span>
                    {Number(estimate.system_tokens).toLocaleString()} ·{' '}
                    {formatCostUsd(estimate.system_cost_usd)}
                  </span>
                </span>
                <span className="ai-one-liner-cost-row">
                  <span>{t('decisionDetail.costBreakdownOutput', 'Output tokens (est.)')}</span>
                  <span>
                    {Number(estimate.output_tokens).toLocaleString()} ·{' '}
                    {formatCostUsd(estimate.output_cost_usd)}
                  </span>
                </span>
              </span>
            </button>
          </div>
        )}
        {!estimateLoading && estimate && !estimate.pricing_available && (
          <p className="ai-one-liner-cost">
            {t('decisionDetail.regenerateCostUnavailable', 'Cost estimate unavailable for this model.')}
          </p>
        )}
        {!estimateLoading && estimate?.input_basis === 'subject' && (
          <p className="ai-one-liner-cost">
            {t('decisionDetail.regenerateCostSubjectBasis', 'Document text is not extracted yet; the estimate uses the subject only.')}
          </p>
        )}
      </AppDialog>
    </>
  );
};

OneLinerAttemptsCard.propTypes = {
  attempts: PropTypes.arrayOf(PropTypes.shape({
    id: PropTypes.oneOfType([PropTypes.string, PropTypes.number]),
    attempt: PropTypes.oneOfType([PropTypes.string, PropTypes.number]),
    status: PropTypes.string,
    model: PropTypes.string,
    one_liner: PropTypes.string,
    prompt_kind: PropTypes.string,
    extraction_provider: PropTypes.string,
    cost_usd: PropTypes.oneOfType([PropTypes.string, PropTypes.number]),
    completed_at: PropTypes.oneOfType([PropTypes.string, PropTypes.number]),
    error_message: PropTypes.string,
  })),
  defaultOneLinerId: PropTypes.oneOfType([PropTypes.string, PropTypes.number]),
  onRegenerate: PropTypes.func,
  requesting: PropTypes.bool,
  variant: PropTypes.oneOf(['summary', 'history']),
  requiresAuth: PropTypes.bool,
  decisionRef: PropTypes.oneOfType([PropTypes.string, PropTypes.number]),
};

OneLinerAttemptsCard.defaultProps = {
  attempts: [],
  defaultOneLinerId: null,
  onRegenerate: () => {},
  requesting: false,
  variant: 'summary',
  requiresAuth: false,
  decisionRef: null,
};

export default OneLinerAttemptsCard;
