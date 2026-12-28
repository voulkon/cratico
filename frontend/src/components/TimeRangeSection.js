import React, { useCallback } from 'react';
import DualRangeSlider from './DualRangeSlider';
import Card from './Card';
import { useTranslation } from '../contexts/TranslationContext';
import './TimeRangeSection.css';

/**
 * TimeRangeSection — a time-range slider with activity chart.
 *
 * Used across EntityDetailPage, AFMEntityDetailPage, and RelationshipDetailPage
 * to eliminate duplicated card/slider boilerplate. The static card shell is the
 * same shared shell used by CollapsibleCard.
 *
 * Props:
 *   dynamicDateUtils     – from createDynamicDateRangeUtils(dateRangeResponse)
 *   monthRange           – { startIndex, endIndex }
 *   onMonthRangeChange   – (startIndex, endIndex) => void
 *   dateRange            – { earliest, latest, span_days }  (optional; if omitted
 *                           the metadata line is hidden)
 *   activityData         – activity_chart from the date-range API
 *   summaryPrefix        – optional prefix before the metadata line
 *                           e.g. t('exploration.entityData')
 *   showDateSpanInfo     – whether to show "available: X to Y (N days)";
 *                           otherwise the line shows the short day count
 */
const TimeRangeSection = ({
  dynamicDateUtils,
  monthRange,
  onMonthRangeChange,
  dateRange,
  activityData,
  summaryPrefix = null,
  showDateSpanInfo = false,
}) => {
  const { t } = useTranslation();

  const formatSliderValue = useCallback(
    (value) => {
      if (!dynamicDateUtils) return '';
      return dynamicDateUtils.formatMonth(value);
    },
    [dynamicDateUtils],
  );

  const hasDateRange = dateRange && dateRange.span_days != null;
  const metadataText = !hasDateRange
    ? null
    : showDateSpanInfo
      ? t('exploration.availableData', {
          start: dateRange.earliest,
          end: dateRange.latest,
          days: dateRange.span_days,
        })
      : t('exploration.availableDataShort', {
          days: dateRange.span_days,
        });

  return (
    <Card
      tag="section"
      aria-label={t('exploration.timeRange')}
      className="time-range-container"
    >
      <div className="card__body">
        <DualRangeSlider
          min={0}
          max={dynamicDateUtils.totalMonths - 1}
          startValue={monthRange.startIndex}
          endValue={monthRange.endIndex}
          onChange={onMonthRangeChange}
          label={t('entityDetail.selectTimePeriod')}
          formatValue={formatSliderValue}
          activityData={activityData}
        />

        {metadataText && (
          <p className="time-range-meta">
            {summaryPrefix && (
              <>
                <span className="time-range-meta__prefix">{summaryPrefix}</span>
                <span aria-hidden="true"> · </span>
              </>
            )}
            <span>{metadataText}</span>
          </p>
        )}
      </div>
    </Card>
  );
};

export default TimeRangeSection;
