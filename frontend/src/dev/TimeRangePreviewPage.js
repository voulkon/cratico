import React, { useState } from 'react';
import TimeRangeSection from '../components/TimeRangeSection';
import { useTranslation } from '../contexts/TranslationContext';
import { createDynamicDateRangeUtils } from '../utils/dateUtils';
import PreviewShell, { PreviewOptions } from './PreviewShell';
import {
  PREVIEW_ACTIVITY_CHART,
  PREVIEW_DATE_RANGE,
} from './previewData';

const DATE_RANGE_PAYLOAD = {
  has_data: true,
  date_range: PREVIEW_DATE_RANGE,
  activity_chart: PREVIEW_ACTIVITY_CHART,
};

const dynamicDateUtils = createDynamicDateRangeUtils(DATE_RANGE_PAYLOAD);

const SCENARIOS = [
  { id: 'full', label: 'Full' },
  { id: 'no-span-info', label: 'No date span info' },
  { id: 'no-activity', label: 'No activity chart' },
  { id: 'no-date-range', label: 'No date range' },
];

const STATE_OPTIONS = [
  { id: 'expanded', label: 'Expanded' },
  { id: 'collapsed', label: 'Collapsed' },
];

const SCENARIO_CONFIG = {
  full: {
    dateRange: PREVIEW_DATE_RANGE,
    activityData: PREVIEW_ACTIVITY_CHART,
    showDateSpanInfo: true,
    useSummaryPrefix: true,
  },
  'no-span-info': {
    dateRange: PREVIEW_DATE_RANGE,
    activityData: PREVIEW_ACTIVITY_CHART,
    showDateSpanInfo: false,
    useSummaryPrefix: true,
  },
  'no-activity': {
    dateRange: PREVIEW_DATE_RANGE,
    activityData: null,
    showDateSpanInfo: true,
    useSummaryPrefix: true,
  },
  'no-date-range': {
    dateRange: undefined,
    activityData: PREVIEW_ACTIVITY_CHART,
    showDateSpanInfo: true,
    useSummaryPrefix: false,
  },
};

const TimeRangePreviewPage = () => {
  const { t } = useTranslation();
  const [scenario, setScenario] = useState(SCENARIOS[0].id);
  const [open, setOpen] = useState(true);
  const [width, setWidth] = useState('wide');
  const [monthRange, setMonthRange] = useState(() =>
    dynamicDateUtils.getDefaultRange()
  );

  const config = SCENARIO_CONFIG[scenario];

  return (
    <PreviewShell
      title="Time range section"
      description="TimeRangeSection with its collapsible-card time-range-container shell across expanded, collapsed, and data variants."
      width={width}
      onWidthChange={setWidth}
      controls={
        <>
          <PreviewOptions
            legend="Scenario"
            options={SCENARIOS}
            value={scenario}
            onChange={setScenario}
          />
          <PreviewOptions
            legend="State"
            options={STATE_OPTIONS}
            value={open ? 'expanded' : 'collapsed'}
            onChange={(next) => setOpen(next === 'expanded')}
          />
        </>
      }
    >
      <TimeRangeSection
        dynamicDateUtils={dynamicDateUtils}
        monthRange={monthRange}
        onMonthRangeChange={(startIndex, endIndex) =>
          setMonthRange({ startIndex, endIndex })
        }
        dateRange={config.dateRange}
        activityData={config.activityData}
        summaryPrefix={
          config.useSummaryPrefix ? t('exploration.entityData') : null
        }
        showDateSpanInfo={config.showDateSpanInfo}
        open={open}
        onToggle={setOpen}
      />
    </PreviewShell>
  );
};

export default TimeRangePreviewPage;
