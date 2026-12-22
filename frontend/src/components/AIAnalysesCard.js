import React from 'react';
import PropTypes from 'prop-types';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { useTranslation } from '../contexts/TranslationContext';
import { formatDate } from '../utils/dateUtils';
import ModelDropdown from './ModelDropdown';
import { AlertIcon, LoaderIcon, FileSearchIcon } from './Icons';
import './DecisionAICards.css';

/**
 * AIAnalysesCard — multi-model AI summaries for a decision.
 *
 * Variants:
 *   summary – compact request control (model picker + AI Summary button)
 *             plus the latest completed analysis and any running ones.
 *   history – past completed analyses and failed attempts, rendered further
 *             down the page; returns null when there is nothing to show.
 *
 * Props:
 *   analyses        – [{ id, status, model_used, summary, cost_usd,
 *                       completed_at, error_message }]
 *   models          – available models passed to ModelDropdown
 *   selectedModel   – currently selected model id ('' for pipeline default)
 *   onSelectModel   – (modelId) => void
 *   onRequestSummary– (modelId | null) => void
 *   requesting      – true while the request is in flight
 *   variant         – 'summary' (default) | 'history'
 */
const AIAnalysesCard = ({
  analyses,
  models,
  selectedModel,
  onSelectModel,
  onRequestSummary,
  requesting,
  variant,
}) => {
  const { t } = useTranslation();

  const completed = analyses.filter((a) => a.status === 'COMPLETED');
  const running = analyses.filter((a) => a.status === 'RUNNING');
  const failed = analyses.filter((a) => a.status === 'FAILED');

  const sortedCompleted = [...completed].sort((a, b) => {
    const bTime = b.completed_at ? new Date(b.completed_at).getTime() : 0;
    const aTime = a.completed_at ? new Date(a.completed_at).getTime() : 0;
    return (Number.isNaN(bTime) ? 0 : bTime) - (Number.isNaN(aTime) ? 0 : aTime);
  });
  const latestCompleted = sortedCompleted[0] || null;
  const pastCompleted = sortedCompleted.slice(1);

  const renderCompleted = (a, index) => {
    const key = a.id || index;
    return (
      <div key={key} className="ai-summary-item">
        <div className="ai-summary-item-header">
          <span className="ai-model-badge">{a.model_used || t('decisionCard.defaultModel')}</span>
          <span className="ai-summary-item-cost">
            {a.cost_usd && `$${a.cost_usd}`}
            {a.completed_at && ` · ${formatDate(a.completed_at)}`}
          </span>
        </div>
        <div className="ai-summary-text">
          <ReactMarkdown remarkPlugins={[remarkGfm]}>
            {a.summary}
          </ReactMarkdown>
        </div>
      </div>
    );
  };

  const renderRunning = (a, i) => (
    <div key={`running-${i}`} className="ai-summary-item ai-summary-item--running">
      <div className="ai-summary-item-header">
        <span className="ai-model-badge">{a.model_used || t('decisionCard.defaultModel')}</span>
        <div className="spinner ai-summary-spinner" />
      </div>
      <p className="ai-summary-item-status">{t('decisionDetail.aiSummaryRunning')}</p>
    </div>
  );

  const renderFailed = (a, i) => (
    <div key={`failed-${i}`} className="ai-summary-item ai-summary-item--failed">
      <div className="ai-summary-item-header">
        <span className="ai-model-badge">{a.model_used || t('decisionCard.defaultModel')}</span>
        <AlertIcon size={14} />
      </div>
      <p className="ai-summary-item-error">{a.error_message || t('decisionDetail.aiSummaryFailed')}</p>
    </div>
  );

  if (variant === 'history') {
    if (!pastCompleted.length && !failed.length) return null;
    return (
      <section
        className="ai-analysis-section ai-analysis-history"
        aria-label={t('decisionDetail.aiAnalysesHistory', {
          count: pastCompleted.length + failed.length,
        })}
      >
        {pastCompleted.length > 0 && (
          <div className="ai-history-group">
            <span className="ai-history-label">
              {t('decisionDetail.aiAnalysesHistory', { count: pastCompleted.length })}
            </span>
            {pastCompleted.map(renderCompleted)}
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
    <section className="ai-analysis-section ai-analysis-summary" aria-label={t('decisionDetail.aiAnalysis')}>
      <div className="ai-analysis-controls">
        <div className="ai-model-picker-row">
          <ModelDropdown
            models={models}
            value={selectedModel}
            onChange={onSelectModel}
            placeholder={t('aiSettings.usePipelineDefault')}
            t={t}
          />
        </div>
        <button
          className="document-link ai-summary-retry"
          onClick={() => onRequestSummary(selectedModel || null)}
          disabled={requesting}
          title={t('decisionDetail.aiAnalysisDescription')}
        >
          {requesting ? <LoaderIcon className="icon-spin" size={14} /> : <FileSearchIcon size={14} />}
          {' '}{t('decisionDetail.requestAISummary')}
        </button>
      </div>

      {running.map(renderRunning)}
      {latestCompleted && renderCompleted(latestCompleted)}
    </section>
  );
};

AIAnalysesCard.propTypes = {
  analyses: PropTypes.arrayOf(PropTypes.shape({
    id: PropTypes.oneOfType([PropTypes.string, PropTypes.number]),
    status: PropTypes.string,
    model_used: PropTypes.string,
    summary: PropTypes.string,
    cost_usd: PropTypes.oneOfType([PropTypes.string, PropTypes.number]),
    completed_at: PropTypes.oneOfType([PropTypes.string, PropTypes.number]),
    error_message: PropTypes.string,
  })),
  models: PropTypes.array,
  selectedModel: PropTypes.string,
  onSelectModel: PropTypes.func,
  onRequestSummary: PropTypes.func,
  requesting: PropTypes.bool,
  variant: PropTypes.oneOf(['summary', 'history']),
};

AIAnalysesCard.defaultProps = {
  analyses: [],
  models: [],
  selectedModel: '',
  onSelectModel: () => {},
  onRequestSummary: () => {},
  requesting: false,
  variant: 'summary',
};

export default AIAnalysesCard;
