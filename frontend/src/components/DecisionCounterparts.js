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
}) => {
  const { t } = useTranslation();
  const [showAll, setShowAll] = useState(false);

  const counterpartEntities = entities || [];
  const hasCounterpartList = counterpartEntities.length > 0;

  if (!hasCounterpartList && counterpartAmount == null) {
    if (!mainRecipient) return null;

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

  const visibleCounterparts = showAll
    ? counterpartEntities
    : counterpartEntities.slice(0, PREVIEW_COUNT);

  return (
    <div className="counterpart-amount-display">
      {hasCounterpartList ? (
        <>
          {visibleCounterparts.map((ent, idx) => (
            <button
              key={`${ent.entity.afm}-${idx}`}
              className="counterpart-entity-item"
              onClick={() => onEntityClick(ent.entity.afm)}
              title={t('decisionCard.viewEntityDetails')}
            >
              <span className="counterpart-entity-name">
                {ent.entity.name || `AFM: ${ent.entity.afm}`}
                {ent.occurrences > 1 && (
                  <span className="counterpart-occurrences"> ×{ent.occurrences}</span>
                )}
              </span>
              {ent.total_amount > 0 && (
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
          {formatAmount(counterpartAmount)}
          {viewedCounterpart?.entity?.name && (
            <>
              <span className="recipient-arrow">→</span>
              <button
                className="recipient-name"
                onClick={() => onEntityClick(viewedCounterpart.entity.afm)}
                title={t('decisionCard.viewEntityDetails')}
              >
                {viewedCounterpart.entity.name}
              </button>
            </>
          )}
        </div>
      )}
    </div>
  );
};

export default DecisionCounterparts;
