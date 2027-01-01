import React from 'react';
import { useTranslation } from '../contexts/TranslationContext';

const TOOLTIP_EDGE = 90;

const SliderTooltip = ({
  isVisible,
  position,
  dateLabel,
  activityHover,
  formatAmount,
}) => {
  const { t } = useTranslation();
  if (!isVisible) return null;

  const viewportWidth = typeof window !== 'undefined' ? window.innerWidth : 0;
  const left = viewportWidth > 0
    ? Math.min(Math.max(position.x, TOOLTIP_EDGE), viewportWidth - TOOLTIP_EDGE)
    : position.x;

  const countLabel = activityHover && activityHover.count != null
    ? (activityHover.count === 1
      ? t('exploration.decisionCountOne')
      : t('exploration.decisionCountMany', { count: activityHover.count }))
    : null;

  return (
    <div
      className="slider-tooltip"
      style={{ left, top: position.y - 14 }}
      aria-hidden="true"
    >
      <div className="tooltip-time">{dateLabel}</div>
      {activityHover && (
        <div className="tooltip-activity">
          <div className="activity-period">{activityHover.label}</div>
          <div className={`activity-stats${countLabel ? '' : ' activity-stats--single'}`}>
            {countLabel && (
              <span className="activity-count">{countLabel}</span>
            )}
            <span className="activity-amount">{formatAmount(activityHover.amount)}</span>
          </div>
        </div>
      )}
    </div>
  );
};

export default SliderTooltip;
