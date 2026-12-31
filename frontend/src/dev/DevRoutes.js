import React from 'react';
import { Navigate, Route, Routes } from 'react-router-dom';
import DevIndexPage from './DevIndexPage';
import DrillLoaderPreviewPage from './DrillLoaderPreviewPage';
import DecisionCardPreviewPage from './DecisionCardPreviewPage';
import DecisionCounterpartsPreviewPage from './DecisionCounterpartsPreviewPage';
import DecisionDetailPreviewPage from './DecisionDetailPreviewPage';
import TimeRangePreviewPage from './TimeRangePreviewPage';
import HomePagePreviewPage from './HomePagePreviewPage';
import CounterpartsPreviewPage from './CounterpartsPreviewPage';
import EntityDetailPreviewPage from './EntityDetailPreviewPage';
import AFMEntityDetailPreviewPage from './AFMEntityDetailPreviewPage';
import RelationshipDetailPreviewPage from './RelationshipDetailPreviewPage';
import GuideBinderPreviewPage from './GuideBinderPreviewPage';
import DevFontInspector from './DevFontInspector';

const DEV_ROUTES = [
  {
    path: 'drill-loader',
    label: 'Data drill loader',
    description: 'Loading states for the drill-down loader across variants, themes, and languages.',
    element: <DrillLoaderPreviewPage />,
  },
  {
    path: 'decision-card',
    label: 'Decision card',
    description: 'DecisionCard fixtures standalone, inside DecisionList, and inside DecisionsToolbar at desktop and mobile widths.',
    element: <DecisionCardPreviewPage />,
  },
  {
    path: 'decision-counterparts',
    label: 'Decision counterparts',
    description: 'DecisionCounterparts lists, occurrence counts, amount summaries, and the main-recipient fallback.',
    element: <DecisionCounterpartsPreviewPage />,
  },
  {
    path: 'decision-detail',
    label: 'Decision details',
    description: 'DecisionDetailPage fixtures plus standalone AnnotatedText, AIAnalysesCard, OneLinerAttemptsCard, and CollapsibleCard previews.',
    element: <DecisionDetailPreviewPage />,
  },
  {
    path: 'time-range',
    label: 'Time range section',
    description: 'TimeRangeSection inside the shared card shell across data variants.',
    element: <TimeRangePreviewPage />,
  },
  {
    path: 'homepage',
    label: 'Homepage',
    description: 'HomePage hero and DashboardGrid with all seven sections across populated, empty, error, and loading states.',
    element: <HomePagePreviewPage />,
  },
  {
    path: 'counterparts',
    label: 'Counterpart relations',
    description: 'TopRelationshipPairs and TopCounterparts standalone with filters, search, pagination, and empty states.',
    element: <CounterpartsPreviewPage />,
  },
  {
    path: 'entity-detail',
    label: 'Entity details',
    description: 'EntityDetailPage in organization, signer, and temporal exploration modes with empty, error, and loading states.',
    element: <EntityDetailPreviewPage />,
  },
  {
    path: 'afm-entity-detail',
    label: 'AFM entity details',
    description: 'AFMEntityDetailPage with the GEMI profile grid, fetch-request states, and empty/error/loading variants.',
    element: <AFMEntityDetailPreviewPage />,
  },
  {
    path: 'relationship-detail',
    label: 'Relationship details',
    description: 'RelationshipDetailPage at desktop and mobile widths, including the inline mobile header and sticky compact bar.',
    element: <RelationshipDetailPreviewPage />,
  },
  {
    path: 'guide-binder',
    label: 'Guide binder',
    description: 'Paperclip guide assistant with the large intro state, docking transition, and docked corner state.',
    element: <GuideBinderPreviewPage />,
  },
];

const DevRoutes = () => (
  <>
    <Routes>
      <Route index element={<DevIndexPage routes={DEV_ROUTES} />} />
      {DEV_ROUTES.map((route) => (
        <Route key={route.path} path={route.path} element={route.element} />
      ))}
      <Route path="*" element={<Navigate to="/dev" replace />} />
    </Routes>
    <DevFontInspector />
  </>
);

export default DevRoutes;
