import React from 'react';
import './LoadingState.css';

const LoadingState = ({ message, className = '' }) => {
  const classes = ['loading-state', className].filter(Boolean).join(' ');

  return (
    <div className={classes} role="status" aria-live="polite">
      <div className="loading-spinner" aria-hidden="true" />
      {message && <p>{message}</p>}
    </div>
  );
};

export default LoadingState;
