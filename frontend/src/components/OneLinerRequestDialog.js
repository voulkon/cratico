import React, { useEffect, useRef, useState } from 'react';
import PropTypes from 'prop-types';
import { useTranslation } from '../contexts/TranslationContext';
import { formatCostUsd } from '../utils/format';
import {
  getAIModels,
  getModelPreference,
  getOneLinerEstimate,
  getOneLinerEstimates,
} from '../api/aiApi';
import AppDialog from './AppDialog';
import ModelDropdown from './ModelDropdown';
import './DecisionAICards.css';

const OneLinerRequestDialog = ({
  open,
  decisionRefs = [],
  existingCount = 0,
  existingIds = null,
  onClose,
  onConfirm,
}) => {
  const { t } = useTranslation();
  const [estimate, setEstimate] = useState(null);
  const [estimateLoading, setEstimateLoading] = useState(false);
  const [models, setModels] = useState([]);
  const [defaultModel, setDefaultModel] = useState(null);
  const [selectedModel, setSelectedModel] = useState(null);
  const [forceRegenerate, setForceRegenerate] = useState(false);
  const estimateRequestRef = useRef(0);
  const initialModelAppliedRef = useRef(false);

  const refs = Array.isArray(decisionRefs) ? decisionRefs : [];
  const isBulk = refs.length > 1;
  const decisionCount = refs.length;
  const existingIdSet = new Set(Array.isArray(existingIds) ? existingIds : []);
  const resolvedExistingCount = Array.isArray(existingIds)
    ? existingIds.length
    : existingCount;
  const targetIds = isBulk && !forceRegenerate
    ? refs.filter((id) => !existingIdSet.has(id))
    : refs;

  useEffect(() => {
    if (!open) return undefined;
    estimateRequestRef.current += 1;
    initialModelAppliedRef.current = false;
    setEstimate(null);
    setEstimateLoading(false);
    setModels([]);
    setDefaultModel(null);
    setSelectedModel(null);
    setForceRegenerate(false);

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
    return undefined;
  }, [open]);

  const fetchEstimate = (model) => {
    if (targetIds.length === 0) {
      setEstimate(null);
      setEstimateLoading(false);
      return;
    }
    const requestId = ++estimateRequestRef.current;
    setEstimate(null);
    setEstimateLoading(true);
    const request = isBulk
      ? getOneLinerEstimates(targetIds, model || null)
      : getOneLinerEstimate(targetIds[0], model || null);
    request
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

  const handleModelChange = (modelId) => {
    initialModelAppliedRef.current = true;
    estimateRequestRef.current += 1;
    setSelectedModel(modelId || '');
    setEstimate(null);
    setEstimateLoading(false);
  };

  const handleConfirm = () => {
    onConfirm?.({
      model: selectedModel || null,
      force: isBulk ? forceRegenerate : true,
    });
  };

  return (
    <AppDialog
      open={open}
      title={
        isBulk
          ? t('decisionDetail.bulkOneLinerTitle', { count: decisionCount })
          : t('decisionDetail.regenerateConfirmTitle', 'One-liner already exists')
      }
      className="ai-regenerate-dialog"
      onClose={onClose}
      actions={
        <>
          <button
            type="button"
            className="app-dialog-btn app-dialog-btn-outline"
            onClick={onClose}
          >
            {t('common.cancel', 'Cancel')}
          </button>
          <button
            type="button"
            className="app-dialog-btn app-dialog-btn-primary"
            onClick={handleConfirm}
            disabled={isBulk && targetIds.length === 0}
          >
            {isBulk
              ? forceRegenerate
                ? t('decisionDetail.regenerateConfirmAction', 'Regenerate anyway')
                : t('decisionDetail.bulkCreateAction', {
                    count: decisionCount,
                  })
              : t('decisionDetail.regenerateConfirmAction', 'Regenerate anyway')}
          </button>
        </>
      }
    >
      {isBulk ? (
        <>
          <p className="app-dialog-message">
            {t('decisionDetail.bulkOneLinerMessage', { count: decisionCount })}
          </p>
          {resolvedExistingCount > 0 && (
            <p className="app-dialog-message">
              {t('decisionDetail.bulkOneLinerExisting', {
                existing: resolvedExistingCount,
                count: decisionCount,
              })}
            </p>
          )}
        </>
      ) : (
        <p className="app-dialog-message">
          {t(
            'decisionDetail.regenerateConfirmMessage',
            'This decision already has a shared one-liner summary. Pick a different model for a different result, or regenerate with the current model.'
          )}
        </p>
      )}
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
      {isBulk && resolvedExistingCount > 0 && (
        <label className="ai-one-liner-force-toggle">
          <input
            type="checkbox"
            checked={forceRegenerate}
            onChange={(event) => setForceRegenerate(event.target.checked)}
          />
          <span>
            {t('decisionDetail.bulkRegenerateExisting', {
              count: resolvedExistingCount,
            })}
          </span>
        </label>
      )}
      <div className="ai-one-liner-estimate-row">
        <button
          type="button"
          className="ai-one-liner-estimate-btn"
          onClick={() => fetchEstimate(selectedModel)}
          disabled={
            estimateLoading || targetIds.length === 0 || selectedModel === null
          }
        >
          {estimateLoading
            ? t('decisionDetail.regenerateCostCalculating', 'Calculating estimated cost…')
            : t('decisionDetail.estimateCost', 'Estimate cost')}
        </button>
      </div>
      {estimate?.pricing_available && estimate.estimated_cost_usd != null && (
        <div className="ai-one-liner-cost">
          <button type="button" className="ai-one-liner-cost-trigger">
            {isBulk
              ? t('decisionDetail.regenerateCostEstimateBulk', {
                  cost: formatCostUsd(estimate.estimated_cost_usd),
                  count: estimate.decision_count ?? decisionCount,
                  model: estimate.model,
                })
              : t('decisionDetail.regenerateCostEstimate', {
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
      {!estimateLoading && isBulk && estimate?.subject_basis_count > 0 && (
        <p className="ai-one-liner-cost">
          {t('decisionDetail.regenerateCostSubjectBasisBulk', {
            count: estimate.subject_basis_count,
          })}
        </p>
      )}
    </AppDialog>
  );
};

OneLinerRequestDialog.propTypes = {
  open: PropTypes.bool,
  decisionRefs: PropTypes.arrayOf(
    PropTypes.oneOfType([PropTypes.string, PropTypes.number])
  ),
  existingCount: PropTypes.number,
  existingIds: PropTypes.arrayOf(
    PropTypes.oneOfType([PropTypes.string, PropTypes.number])
  ),
  onClose: PropTypes.func,
  onConfirm: PropTypes.func,
};

OneLinerRequestDialog.defaultProps = {
  open: false,
  decisionRefs: [],
  existingCount: 0,
  existingIds: null,
  onClose: () => {},
  onConfirm: () => {},
};

export default OneLinerRequestDialog;
