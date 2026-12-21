import React from 'react';
import { Route, Routes, useLocation, useNavigate } from 'react-router-dom';

const NavigationNotice = () => {
  const location = useLocation();
  const navigate = useNavigate();

  return (
    <div className="dev-preview__navigation">
      <p className="dev-preview__navigation-text">
        Preview intercepted navigation to{' '}
        <code>
          {location.pathname}
          {location.search}
        </code>
      </p>
      <button
        type="button"
        className="dev-preview__navigation-back"
        onClick={() => navigate(-1)}
      >
        Back to preview
      </button>
    </div>
  );
};

/**
 * Matches a fixture-driven preview page route inside the preview's
 * MemoryRouter. Any navigation outside that route shows the intercepted
 * target instead of leaving the preview.
 */
const PreviewRoute = ({ path, element }) => (
  <Routes>
    <Route path={path} element={element} />
    <Route path="*" element={<NavigationNotice />} />
  </Routes>
);

export default PreviewRoute;
