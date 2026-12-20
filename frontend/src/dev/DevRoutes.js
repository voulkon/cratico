import React from 'react';
import { Navigate, Route, Routes } from 'react-router-dom';
import DrillLoaderPreviewPage from './DrillLoaderPreviewPage';
import DecisionCardPreviewPage from './DecisionCardPreviewPage';

const DevRoutes = () => (
  <Routes>
    <Route path="drill-loader" element={<DrillLoaderPreviewPage />} />
    <Route path="decision-card" element={<DecisionCardPreviewPage />} />
    <Route path="*" element={<Navigate to="/organizations" replace />} />
  </Routes>
);

export default DevRoutes;
