import React, { useState } from 'react';
import { useTranslation } from '../contexts/TranslationContext';
import './DecisionCounterparts.css';

const PREVIEW_COUNT = 5;

const DecisionCounterparts = ({
  entities,
  counterpartAmount,
  viewedCounterpart,
  mainRecipient,
  onEntityClick,
  formatAmount,
  totalAmount = null,
  hideAmounts = false,
}) => {
  const { t } = useTranslation();
  const [showAll, setShowAll] = useState(false);

  const counterpartEntities = entities || [];
  const hasCounterpartList = counterpartEntities.length > 0;
  const summaryName = viewedCounterpart?.entity?.name;

  if (
    !hasCounterpartList &&
    (counterpartAmount == null || (hideAmounts && !summaryName))
  ) {
    if (mainRecipient) {
      return (
        <div className="recipient-display">
          <span className="recipient-arrow">→</span>
          <button
            className="recipient-name"
            onClick={() => onEntityClick(mainRecipient.entity.afm)}
            title={t('decisionCard.viewEntityDetails')}
          >
            {mainRecipient.entity.name}
          </button>
        </div>
      );
    }
    if (!summaryName) return null;
  }

  const visibleCounterparts = showAll
    ? counterpartEntities
    : counterpartEntities.slice(0, PREVIEW_COUNT);

  return (
    <div className="counterpart-amount-display">
      {hasCounterpartList ? (
        <>
          {totalAmount != null && formatAmount(totalAmount) && (
            <div className="counterpart-total-row">
              <span
                className="counterpart-total-amount"
                aria-label={`${t('decisionCard.decisionTotal')}: ${formatAmount(totalAmount)}`}
              >
                {formatAmount(totalAmount)}
              </span>
            </div>
          )}
          {visibleCounterparts.map((ent, idx) => (
            <button
              key={`${ent.entity.afm}-${idx}`}
              className={`counterpart-entity-item${
                counterpartEntities.length === 1 ? ' counterpart-entity-item--single' : ''
              }`}
              onClick={() => onEntityClick(ent.entity.afm)}
              title={t('decisionCard.viewEntityDetails')}
            >
              <span className="counterpart-entity-name">
                {ent.entity.name || `AFM: ${ent.entity.afm}`}
                {ent.occurrences > 1 && (
                  <span className="counterpart-occurrences"> ×{ent.occurrences}</span>
                )}
              </span>
              {!hideAmounts && ent.total_amount > 0 && (
                <span className="counterpart-entity-amount">
                  {formatAmount(ent.total_amount)}
                </span>
              )}
            </button>
          ))}
          {counterpartEntities.length > PREVIEW_COUNT && (
            <button
              className="counterpart-entities-toggle"
              onClick={() => setShowAll((value) => !value)}
            >
              {showAll
                ? t('decisionCard.showFewerCounterparts')
                : t('decisionCard.showAllCounterparts', { count: counterpartEntities.length })}
            </button>
          )}
        </>
      ) : (
        <div className="counterpart-summary">
          {!hideAmounts && formatAmount(counterpartAmount)}
          {summaryName && (
            <>
              <span className="recipient-arrow">→</span>
              <button
                className="recipient-name"
                onClick={() => onEntityClick(viewedCounterpart.entity.afm)}
                title={t('decisionCard.viewEntityDetails')}
              >
                {summaryName}
              </button>
            </>
          )}
        </div>
      )}
    </div>
  );
};

export default DecisionCounterparts;
