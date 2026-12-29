import React, { useEffect } from 'react';
import './AppDialog.css';

const AppDialog = ({ open, title, children, actions, onClose, className = '' }) => {
  useEffect(() => {
    if (!open) return undefined;
    const handleKeyDown = (event) => {
      if (event.key === 'Escape') onClose?.();
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      className="app-dialog-overlay"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose?.();
      }}
    >
      <div
        className={`app-dialog${className ? ` ${className}` : ''}`}
        role="dialog"
        aria-modal="true"
        aria-label={title}
      >
        {title && <h3 className="app-dialog-title">{title}</h3>}
        <div className="app-dialog-body">{children}</div>
        {actions && <div className="app-dialog-actions">{actions}</div>}
      </div>
    </div>
  );
};

export default AppDialog;
