import React from 'react';
import PropTypes from 'prop-types';
import { useTranslation } from '../contexts/TranslationContext';
import { formatDate } from '../utils/dateUtils';
import { AlertIcon, LoaderIcon, QuoteIcon } from './Icons';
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
}) => {
  const { t } = useTranslation();

  const pending = attempts.filter(
    (a) => a.status === 'RUNNING' || a.status === 'PENDING'
  );
  const completed = attempts.filter((a) => a.status === 'COMPLETED' && a.one_liner);
  const failed = attempts.filter((a) => a.status === 'FAILED');

  const current =
    completed.find((a) => a.id === defaultOneLinerId) || completed[0] || null;
  const history = completed.filter((a) => a !== current);

  const actionLabel = current
    ? t('decisionDetail.regenerateOneLiner', 'Regenerate one-liner')
    : t('decisionDetail.createOneLiner', 'Create summary');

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
    onRegenerate?.();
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
    </section>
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
};

OneLinerAttemptsCard.defaultProps = {
  attempts: [],
  defaultOneLinerId: null,
  onRegenerate: () => {},
  requesting: false,
  variant: 'summary',
  requiresAuth: false,
};

export default OneLinerAttemptsCard;
