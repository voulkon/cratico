import React, { useState, useEffect, useCallback } from 'react';
import { Link } from 'react-router-dom';
import TopBarSlot from '../components/TopBarSlot';
import { useTranslation } from '../contexts/TranslationContext';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import { getAIInteractions, getAIInteractionsSummary, getAIInteractionDetail } from '../api/aiApi';
import { ChevronRight, ChevronDown, X as XIcon } from 'lucide-react';
import './AIInteractionsPage.css';

const TRIGGER_LABEL_KEYS = {
  decision_one_liner: 'decisionOneLiner',
  decision_ai_summary: 'decisionAiSummary',
  notification_batch_summary: 'notificationBatchSummary',
  counterpart_recovery: 'counterpartRecovery',
  amount_verification: 'amountVerification',
  high_value_analysis: 'highValueAnalysis',
  daily_summary: 'dailySummary',
  prompt_iteration: 'promptIteration',
  manual: 'manual',
  import: 'import',
};

const SHOW_ADVANCED_FILTERS = false;

const PROVIDER_LABEL_KEYS = {
  OPENROUTER: 'openRouter',
  AWS_BEDROCK: 'awsBedrock',
};

const getProviderLabel = (provider, t) => {
  if (!provider) return '';
  const key = PROVIDER_LABEL_KEYS[provider.toUpperCase()];
  if (key) {
    const translated = t(`aiInteractions.providers.${key}`);
    if (translated !== `aiInteractions.providers.${key}`) return translated;
  }
  const words = provider.replace(/_/g, ' ');
  return words.charAt(0).toUpperCase() + words.slice(1);
};

const getTriggerLabel = (trigger, t) => {
  if (!trigger) return '';
  const key = TRIGGER_LABEL_KEYS[trigger];
  if (key) {
    const translated = t(`aiInteractions.triggers.${key}`);
    if (translated !== `aiInteractions.triggers.${key}`) return translated;
  }
  const words = trigger.replace(/_/g, ' ');
  return words.charAt(0).toUpperCase() + words.slice(1);
};

const getTriggerTargetPath = (target) => {
  if (!target) return null;
  if (target.type === 'decision') {
    return `/decision/${target.ada || target.id}`;
  }
  if (target.type === 'group') return `/group/${target.id}`;
  if (target.type === 'batch') return `/batch/${target.id}`;
  return null;
};

const HOUR_MS = 60 * 60 * 1000;
const DAY_MS = 24 * HOUR_MS;

const DATE_PRESET_MS = {
  '1h': HOUR_MS,
  '24h': DAY_MS,
  '48h': 2 * DAY_MS,
  '5d': 5 * DAY_MS,
  '7d': 7 * DAY_MS,
  '30d': 30 * DAY_MS,
};

const pad2 = (value) => String(value).padStart(2, '0');

const toDateTimeLocalValue = (date) =>
  `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}T${pad2(date.getHours())}:${pad2(date.getMinutes())}`;

const toApiDateTime = (value) => {
  if (!value) return null;
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toISOString();
};

const getPresetRange = (preset) => {
  const span = DATE_PRESET_MS[preset];
  if (!span) return null;
  const now = new Date();
  return {
    from: toDateTimeLocalValue(new Date(now.getTime() - span)),
    to: toDateTimeLocalValue(now),
  };
};

const buildFilterParams = ({ provider, trigger, dateFrom, dateTo }) => {
  const params = {};
  if (provider) params.provider = provider;
  if (trigger) params.trigger = trigger;
  const from = toApiDateTime(dateFrom);
  const to = toApiDateTime(dateTo);
  if (from) params.date_from = from;
  if (to) params.date_to = to;
  return params;
};

const AIInteractionsPage = () => {
  const { t } = useTranslation();
  useDocumentTitle(t('aiInteractions.title'));

  const [interactions, setInteractions] = useState([]);
  const [summary, setSummary] = useState(null);
  const [loading, setLoading] = useState(true);
  const [page, setPage] = useState(1);
  const [count, setCount] = useState(0);
  const pageSize = 50;

  // Detail modal
  const [selectedDetail, setSelectedDetail] = useState(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [inputExpanded, setInputExpanded] = useState(false);
  const [outputExpanded, setOutputExpanded] = useState(false);

  // Filters
  const [provider, setProvider] = useState('');
  const [trigger, setTrigger] = useState('');
  const [datePreset, setDatePreset] = useState('all');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');

  const loadInteractions = useCallback(async () => {
    setLoading(true);
    try {
      const params = {
        page,
        page_size: pageSize,
        ...buildFilterParams({ provider, trigger, dateFrom, dateTo }),
      };
      const data = await getAIInteractions(params);
      setInteractions(data.results || []);
      setCount(data.count || 0);
    } catch (err) {
      // Silent fail
    } finally {
      setLoading(false);
    }
  }, [page, provider, trigger, dateFrom, dateTo]);

  const loadSummary = useCallback(async () => {
    try {
      const data = await getAIInteractionsSummary(
        buildFilterParams({ provider, trigger, dateFrom, dateTo })
      );
      setSummary(data);
    } catch (err) {
      // Silent fail
    }
  }, [provider, trigger, dateFrom, dateTo]);

  useEffect(() => {
    Promise.all([loadInteractions(), loadSummary()]).finally(() =>
      setLoading(false)
    );
  }, [loadInteractions, loadSummary]);

  const handleRowClick = async (interaction) => {
    setDetailLoading(true);
    setSelectedDetail(null);
    setInputExpanded(false);
    setOutputExpanded(false);
    try {
      const detail = await getAIInteractionDetail(interaction.id);
      setSelectedDetail(detail);
    } catch (err) {
      setSelectedDetail(null);
    } finally {
      setDetailLoading(false);
    }
  };

  const handleCloseModal = () => {
    setSelectedDetail(null);
    setInputExpanded(false);
    setOutputExpanded(false);
  };

  const handlePresetChange = (value) => {
    setDatePreset(value);
    setPage(1);
    if (value === 'all') {
      setDateFrom('');
      setDateTo('');
    } else if (DATE_PRESET_MS[value]) {
      const range = getPresetRange(value);
      setDateFrom(range.from);
      setDateTo(range.to);
    }
  };

  const handleDateChange = (setter) => (event) => {
    setter(event.target.value);
    setDatePreset('custom');
    setPage(1);
  };

  const totalPages = Math.ceil(count / pageSize);

  return (
    <div className="ai-interactions-page">
      {/* ── Title rendered into the fixed top bar via portal ──── */}
      <TopBarSlot>
        <div className="ai-interactions-topbar">
          <span className="ai-interactions-title-topbar">{t('aiInteractions.title')}</span>
        </div>
      </TopBarSlot>

      <div className="ai-interactions-container">

        {/* Summary cards */}
        {summary && (
          <div className="ai-interactions-summary-cards">
            <div className="ai-summary-card">
              <span className="ai-summary-label">{t('aiInteractions.totalSpend')}</span>
              <span className="ai-summary-value">
                ${parseFloat(summary.total_cost_usd || 0).toFixed(4)}
              </span>
            </div>
            <div className="ai-summary-card">
              <span className="ai-summary-label">{t('aiInteractions.totalTokens')}</span>
              <span className="ai-summary-value">
                {(summary.total_input_tokens || 0) +
                  (summary.total_output_tokens || 0)}
              </span>
            </div>
            <div className="ai-summary-card">
              <span className="ai-summary-label">{t('aiInteractions.calls')}</span>
              <span className="ai-summary-value">{summary.call_count || 0}</span>
            </div>
            <div className="ai-summary-card">
              <span className="ai-summary-label">{t('aiInteractions.avgCost')}</span>
              <span className="ai-summary-value">
                $
                {summary.call_count
                  ? (
                      parseFloat(summary.total_cost_usd || 0) /
                      summary.call_count
                    ).toFixed(4)
                  : '0.0000'}
              </span>
            </div>
          </div>
        )}

        {/* Filters */}
        <div className="ai-interactions-filters">
          <select
            aria-label={t('aiInteractions.datePreset')}
            value={datePreset}
            onChange={(e) => handlePresetChange(e.target.value)}
          >
            <option value="all">{t('aiInteractions.allTime')}</option>
            <option value="1h">{t('aiInteractions.last1Hour')}</option>
            <option value="24h">{t('aiInteractions.last24Hours')}</option>
            <option value="48h">{t('aiInteractions.last48Hours')}</option>
            <option value="5d">{t('aiInteractions.last5Days')}</option>
            <option value="7d">{t('aiInteractions.last7Days')}</option>
            <option value="30d">{t('aiInteractions.last30Days')}</option>
            <option value="custom">{t('aiInteractions.customRange')}</option>
          </select>
          <input
            type="datetime-local"
            aria-label={t('aiInteractions.from')}
            title={t('aiInteractions.from')}
            value={dateFrom}
            onChange={handleDateChange(setDateFrom)}
          />
          <input
            type="datetime-local"
            aria-label={t('aiInteractions.to')}
            title={t('aiInteractions.to')}
            value={dateTo}
            onChange={handleDateChange(setDateTo)}
          />
          <button onClick={() => { setPage(1); loadInteractions(); }}>{t('aiInteractions.filter')}</button>
          {SHOW_ADVANCED_FILTERS && (
            <>
              <select
                aria-label={t('aiInteractions.provider')}
                value={provider}
                onChange={(e) => setProvider(e.target.value)}
              >
                <option value="">{t('aiInteractions.allProviders')}</option>
                {Object.keys(PROVIDER_LABEL_KEYS).map((value) => (
                  <option key={value} value={value}>
                    {getProviderLabel(value, t)}
                  </option>
                ))}
              </select>
              <select
                aria-label={t('aiInteractions.trigger')}
                value={trigger}
                onChange={(e) => setTrigger(e.target.value)}
              >
                <option value="">{t('aiInteractions.allTriggers')}</option>
                {Object.keys(TRIGGER_LABEL_KEYS).map((value) => (
                  <option key={value} value={value}>
                    {getTriggerLabel(value, t)}
                  </option>
                ))}
              </select>
            </>
          )}
        </div>

        {/* Table */}
        <div className="ai-interactions-table-wrapper">
          {loading ? (
            <div className="ai-interactions-loading">{t('common.loading')}</div>
          ) : interactions.length === 0 ? (
            <div className="ai-interactions-empty">{t('aiInteractions.empty')}</div>
          ) : (
            <table className="ai-interactions-table">
              <thead>
                <tr>
                  <th>{t('aiInteractions.date')}</th>
                  <th>{t('aiInteractions.trigger')}</th>
                  <th>{t('aiInteractions.provider')}</th>
                  <th>{t('aiInteractions.model')}</th>
                  <th>{t('aiInteractions.tokensIn')}</th>
                  <th>{t('aiInteractions.tokensOut')}</th>
                  <th>{t('aiInteractions.cost')}</th>
                  <th>{t('aiInteractions.billed')}</th>
                  <th>{t('aiInteractions.status')}</th>
                </tr>
              </thead>
              <tbody>
                {interactions.map((log) => (
                  <tr
                    key={log.id}
                    className="ai-interaction-row"
                    onClick={() => handleRowClick(log)}
                  >
                    <td data-label={t('aiInteractions.date')}>
                      {new Date(log.created_at).toLocaleString()}
                    </td>
                    <td data-label={t('aiInteractions.trigger')}>
                      <div className="ai-trigger-cell">
                        <span>{getTriggerLabel(log.trigger, t)}</span>
                        {log.trigger_target &&
                          getTriggerTargetPath(log.trigger_target) && (
                            <Link
                              className="ai-trigger-link"
                              to={getTriggerTargetPath(log.trigger_target)}
                              onClick={(e) => e.stopPropagation()}
                            >
                              {log.trigger_target.label}
                            </Link>
                          )}
                      </div>
                    </td>
                    <td data-label={t('aiInteractions.provider')}>
                      {getProviderLabel(log.provider, t)}
                    </td>
                    <td className="ai-model-cell" data-label={t('aiInteractions.model')}>
                      {log.model_name}
                    </td>
                    <td data-label={t('aiInteractions.tokensIn')}>{log.input_tokens}</td>
                    <td data-label={t('aiInteractions.tokensOut')}>{log.output_tokens}</td>
                    <td data-label={t('aiInteractions.cost')}>
                      ${parseFloat(log.cost_usd).toFixed(6)}
                    </td>
                    <td data-label={t('aiInteractions.billed')}>{log.billed_to}</td>
                    <td data-label={t('aiInteractions.status')}>
                      <span
                        className={`ai-status-badge ${log.status.toLowerCase()}`}
                      >
                        {log.status}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>

        {/* Detail Modal */}
        {(selectedDetail || detailLoading) && (
          <div className="ai-detail-overlay" onClick={handleCloseModal}>
            <div
              className="ai-detail-modal"
              onClick={(e) => e.stopPropagation()}
            >
              <div className="ai-detail-header">
                <h2>{t('aiInteractions.detailTitle')}</h2>
                <button
                  className="ai-detail-close"
                  onClick={handleCloseModal}
                  aria-label="Close"
                >
                  <XIcon size={20} />
                </button>
              </div>

              {detailLoading ? (
                <div className="ai-detail-loading">{t('common.loading')}</div>
              ) : selectedDetail ? (
                <div className="ai-detail-body">
                  {/* Metadata */}
                  <div className="ai-detail-meta">
                    <div className="ai-detail-meta-row">
                      <span className="ai-detail-label">{t('aiInteractions.date')}:</span>
                      <span>{new Date(selectedDetail.created_at).toLocaleString()}</span>
                    </div>
                    <div className="ai-detail-meta-row">
                      <span className="ai-detail-label">{t('aiInteractions.provider')}:</span>
                      <span>
                        {getProviderLabel(selectedDetail.provider, t)} /{' '}
                        {selectedDetail.model_name}
                      </span>
                    </div>
                    <div className="ai-detail-meta-row">
                      <span className="ai-detail-label">{t('aiInteractions.trigger')}:</span>
                      <span>
                        {getTriggerLabel(selectedDetail.trigger, t)}
                        {selectedDetail.trigger_target &&
                        getTriggerTargetPath(selectedDetail.trigger_target) ? (
                          <>
                            {' · '}
                            <Link
                              className="ai-trigger-link"
                              to={getTriggerTargetPath(selectedDetail.trigger_target)}
                              onClick={handleCloseModal}
                            >
                              {selectedDetail.trigger_target.label}
                            </Link>
                          </>
                        ) : selectedDetail.trigger_ref ? (
                          ` (${selectedDetail.trigger_ref})`
                        ) : (
                          ''
                        )}
                      </span>
                    </div>
                    <div className="ai-detail-meta-row">
                      <span className="ai-detail-label">{t('aiInteractions.tokensIn')}:</span>
                      <span>{selectedDetail.input_tokens}</span>
                    </div>
                    <div className="ai-detail-meta-row">
                      <span className="ai-detail-label">{t('aiInteractions.tokensOut')}:</span>
                      <span>{selectedDetail.output_tokens}</span>
                    </div>
                    <div className="ai-detail-meta-row">
                      <span className="ai-detail-label">{t('aiInteractions.cost')}:</span>
                      <span>${parseFloat(selectedDetail.cost_usd).toFixed(6)}</span>
                    </div>
                    <div className="ai-detail-meta-row">
                      <span className="ai-detail-label">{t('aiInteractions.status')}:</span>
                      <span className={`ai-status-badge ${selectedDetail.status.toLowerCase()}`}>
                        {selectedDetail.status}
                      </span>
                    </div>
                  </div>

                  {/* Prompt (input) — collapsible */}
                  {selectedDetail.input_preview && (
                    <div className="ai-detail-section">
                      <button
                        className="ai-detail-section-toggle"
                        onClick={() => setInputExpanded(!inputExpanded)}
                      >
                        <span className="ai-detail-toggle-arrow">
                          {inputExpanded ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
                        </span>
                        {t('aiInteractions.inputPrompt')}
                        <span className="ai-detail-toggle-hint">
                          ({selectedDetail.input_preview.length.toLocaleString()} chars)
                        </span>
                      </button>
                      {inputExpanded && (
                        <pre className="ai-detail-content">
                          {selectedDetail.input_preview}
                        </pre>
                      )}
                    </div>
                  )}

                  {/* Response (output) — collapsible */}
                  {selectedDetail.output_text && (
                    <div className="ai-detail-section">
                      <button
                        className="ai-detail-section-toggle"
                        onClick={() => setOutputExpanded(!outputExpanded)}
                      >
                        <span className="ai-detail-toggle-arrow">
                          {outputExpanded ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
                        </span>
                        {t('aiInteractions.outputResponse')}
                        <span className="ai-detail-toggle-hint">
                          ({selectedDetail.output_text.length.toLocaleString()} chars)
                        </span>
                      </button>
                      {outputExpanded && (
                        <pre className="ai-detail-content">
                          {selectedDetail.output_text}
                        </pre>
                      )}
                    </div>
                  )}

                  {/* Error message if failed */}
                  {selectedDetail.error_message && (
                    <div className="ai-detail-section ai-detail-error">
                      <h3 className="ai-detail-section-title">
                        {t('aiInteractions.errorMessage')}
                      </h3>
                      <pre className="ai-detail-content ai-detail-error-content">
                        {selectedDetail.error_message}
                      </pre>
                    </div>
                  )}

                  {/* No content available */}
                  {!selectedDetail.input_preview && !selectedDetail.output_text && !selectedDetail.error_message && (
                    <div className="ai-detail-empty">
                      {t('aiInteractions.noContent')}
                    </div>
                  )}
                </div>
              ) : (
                <div className="ai-detail-empty">
                  {t('aiInteractions.loadError')}
                </div>
              )}
            </div>
          </div>
        )}

        {/* Pagination */}
        {totalPages > 1 && (
          <div className="ai-interactions-pagination">
            <button
              disabled={page <= 1}
              onClick={() => setPage(page - 1)}
            >
              {t('aiInteractions.prev')}
            </button>
            <span>
              {t('aiInteractions.pageOf', { page, total: totalPages })}
            </span>
            <button
              disabled={page >= totalPages}
              onClick={() => setPage(page + 1)}
            >
              {t('aiInteractions.next')}
            </button>
          </div>
        )}
      </div>
    </div>
  );
};

export default AIInteractionsPage;
