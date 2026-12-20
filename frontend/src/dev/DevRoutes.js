import React from 'react';
import { Navigate, Route, Routes } from 'react-router-dom';
import DevIndexPage from './DevIndexPage';
import DrillLoaderPreviewPage from './DrillLoaderPreviewPage';
import DecisionCardPreviewPage from './DecisionCardPreviewPage';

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
];

const DevRoutes = () => (
  <Routes>
    <Route index element={<DevIndexPage routes={DEV_ROUTES} />} />
    {DEV_ROUTES.map((route) => (
      <Route key={route.path} path={route.path} element={route.element} />
    ))}
    <Route path="*" element={<Navigate to="/dev" replace />} />
  </Routes>
);

export default DevRoutes;
