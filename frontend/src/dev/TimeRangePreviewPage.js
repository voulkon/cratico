import React, { useState } from 'react';
import TimeRangeSection from '../components/TimeRangeSection';
import { useTranslation } from '../contexts/TranslationContext';
import PreviewShell, { PreviewOptions } from './PreviewShell';
import {
  PREVIEW_ACTIVITY_CHART,
  PREVIEW_DATE_RANGE,
  PREVIEW_SHORT_DATE_RANGE,
  PREVIEW_SHORT_ACTIVITY_CHART,
  PREVIEW_MULTI_YEAR_DATE_RANGE,
  PREVIEW_MULTI_YEAR_ACTIVITY_CHART,
  PREVIEW_PAYMENTS_CHART,
  PREVIEW_SHORT_PAYMENTS_CHART,
  PREVIEW_MULTI_YEAR_PAYMENTS_CHART,
} from './previewData';

const SCENARIOS = [
  { id: 'full', label: 'Full (11 months)' },
  { id: 'short', label: 'Short range (6 days)' },
  { id: 'single-day', label: 'Single day' },
  { id: 'multi-year', label: 'Multi-year (10 years)' },
  { id: 'no-activity', label: 'No activity chart' },
  { id: 'no-date-range', label: 'No date range metadata' },
];

const SCENARIO_CONFIG = {
  full: {
    dateRange: PREVIEW_DATE_RANGE,
    activityData: PREVIEW_ACTIVITY_CHART,
    paymentsData: PREVIEW_PAYMENTS_CHART,
    startDate: '2026-08-01',
    endDate: '2026-11-30',
    showDateSpanInfo: true,
    useSummaryPrefix: true,
  },
  short: {
    dateRange: PREVIEW_SHORT_DATE_RANGE,
    activityData: PREVIEW_SHORT_ACTIVITY_CHART,
    paymentsData: PREVIEW_SHORT_PAYMENTS_CHART,
    startDate: '2026-12-24',
    endDate: '2026-12-30',
    showDateSpanInfo: true,
    useSummaryPrefix: true,
  },
  'single-day': {
    dateRange: PREVIEW_SHORT_DATE_RANGE,
    activityData: PREVIEW_SHORT_ACTIVITY_CHART,
    paymentsData: PREVIEW_SHORT_PAYMENTS_CHART,
    startDate: '2026-12-28',
    endDate: '2026-12-28',
    showDateSpanInfo: true,
    useSummaryPrefix: true,
  },
  'multi-year': {
    dateRange: PREVIEW_MULTI_YEAR_DATE_RANGE,
    activityData: PREVIEW_MULTI_YEAR_ACTIVITY_CHART,
    paymentsData: PREVIEW_MULTI_YEAR_PAYMENTS_CHART,
    startDate: '2024-01-01',
    endDate: '2026-11-30',
    showDateSpanInfo: true,
    useSummaryPrefix: true,
  },
  'no-activity': {
    dateRange: PREVIEW_DATE_RANGE,
    activityData: null,
    startDate: '2026-08-01',
    endDate: '2026-11-30',
    showDateSpanInfo: true,
    useSummaryPrefix: true,
  },
  'no-date-range': {
    dateRange: undefined,
    activityData: PREVIEW_ACTIVITY_CHART,
    startDate: '2026-08-01',
    endDate: '2026-11-30',
    showDateSpanInfo: true,
    useSummaryPrefix: false,
  },
};

const TimeRangePreviewPage = () => {
  const { t } = useTranslation();
  const [scenario, setScenario] = useState(SCENARIOS[0].id);
  const [width, setWidth] = useState('wide');
  const initial = SCENARIO_CONFIG[SCENARIOS[0].id];
  const [timeRange, setTimeRange] = useState({
    startDate: initial.startDate,
    endDate: initial.endDate,
  });

  const config = SCENARIO_CONFIG[scenario];

  const handleScenarioChange = (nextScenario) => {
    const nextConfig = SCENARIO_CONFIG[nextScenario];
    setScenario(nextScenario);
    if (nextConfig) {
      setTimeRange({ startDate: nextConfig.startDate, endDate: nextConfig.endDate });
    }
  };

  return (
    <PreviewShell
      title="Time range section"
      description="TimeRangeSection inside the shared card shell across data variants."
      width={width}
      onWidthChange={setWidth}
      controls={
        <PreviewOptions
          legend="Scenario"
          options={SCENARIOS}
          value={scenario}
          onChange={handleScenarioChange}
        />
      }
    >
      <TimeRangeSection
        dateRange={config.dateRange}
        activityData={config.activityData}
        paymentsData={config.paymentsData}
        startDate={timeRange.startDate}
        endDate={timeRange.endDate}
        onChange={(startDate, endDate) => setTimeRange({ startDate, endDate })}
        summaryPrefix={
          config.useSummaryPrefix ? t('exploration.entityData') : null
        }
        showDateSpanInfo={config.showDateSpanInfo}
      />
    </PreviewShell>
  );
};

export default TimeRangePreviewPage;
