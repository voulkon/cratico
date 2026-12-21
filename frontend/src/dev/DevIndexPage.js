import React from 'react';
import { Link } from 'react-router-dom';
import './DevIndexPage.css';

const DevIndexPage = ({ routes }) => (
  <div className="dev-index">
    <h1 className="dev-index__title">Development previews</h1>
    <p className="dev-index__intro">
      Fixture-driven preview pages for inspecting components in isolation and in context.
    </p>

    <ul className="dev-index__list">
      {routes.map((route) => (
        <li key={route.path}>
          <Link className="dev-index__card" to={`/dev/${route.path}`}>
            <span className="dev-index__name">{route.label}</span>
            <span className="dev-index__path">/dev/{route.path}</span>
            <span className="dev-index__description">{route.description}</span>
          </Link>
        </li>
      ))}
    </ul>
  </div>
);

export default DevIndexPage;
