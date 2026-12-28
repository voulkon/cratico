import React from 'react';
import { normalizeText } from '../utils/text';

/**
 * Centered, three-layer item card shared by all dashboard sections.
 *
 * Layer order:
 *   1. top     — organization (or primary entity) with icon
 *   2. title   — optional main line (decision subject)
 *   3. amount  — rank on the left, amount in the center, meta on the right
 *   4. bottom  — optional counterpart with icon and identifier
 */
const DashboardItemCard = ({
  rank,
  top,
  title,
  amount,
  meta,
  bottom,
  onClick,
}) => {
  const topText = normalizeText(top?.text);
  const titleText = normalizeText(title);
  const metaText = normalizeText(meta);
  const bottomText = normalizeText(bottom?.text);
  const bottomMetaText = normalizeText(bottom?.meta);
  const TopIcon = top?.icon;
  const BottomIcon = bottom?.icon;

  return (
    <button type="button" className="dashboard-item-card" onClick={onClick}>
      {topText && (
        <div className="dashboard-item-entity">
          <span className="dashboard-item-label">
            {TopIcon && <TopIcon size={16} className="dashboard-item-icon" aria-hidden="true" />}
            <span className="dashboard-item-label-text" title={topText}>{topText}</span>
          </span>
        </div>
      )}

      {titleText && (
        <div className="dashboard-item-title" title={titleText}>
          {titleText}
        </div>
      )}

      <div className="dashboard-item-amount-row">
        <span className="dashboard-rank">#{rank}</span>
        <span className="dashboard-item-amount">{amount}</span>
        <span className="dashboard-item-meta-right">{metaText}</span>
      </div>

      {bottomText && (
        <div className="dashboard-item-entity">
          <span className="dashboard-item-label">
            {BottomIcon && <BottomIcon size={16} className="dashboard-item-icon" aria-hidden="true" />}
            <span className="dashboard-item-label-text" title={bottomText}>{bottomText}</span>
          </span>
          {bottomMetaText && (
            <div className="dashboard-item-details">
              <span className="dashboard-item-id">{bottomMetaText}</span>
            </div>
          )}
        </div>
      )}
    </button>
  );
};

export default DashboardItemCard;
