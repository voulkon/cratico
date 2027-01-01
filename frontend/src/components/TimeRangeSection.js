import React, { useMemo } from 'react';
import DualRangeSlider from './DualRangeSlider';
import Card from './Card';
import { useTranslation } from '../contexts/TranslationContext';
import { getActivityBounds } from '../utils/timeAxis';
import './TimeRangeSection.css';

const TimeRangeSection = ({
  dateRange,
  activityData,
  paymentsData = null,
  startDate,
  endDate,
  onChange,
  summaryPrefix = null,
  showDateSpanInfo = false,
}) => {
  const { t } = useTranslation();
  const activityBounds = useMemo(() => getActivityBounds(activityData), [activityData]);

  const bounds = dateRange?.earliest && dateRange?.latest
    ? dateRange
    : activityBounds;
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
        {bounds && startDate && endDate && (
          <DualRangeSlider
            minDate={bounds.earliest}
            maxDate={bounds.latest}
            startDate={startDate}
            endDate={endDate}
            onChange={onChange}
            label={t('entityDetail.selectTimePeriod')}
            activityData={activityData}
            paymentsData={paymentsData}
          />
        )}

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
