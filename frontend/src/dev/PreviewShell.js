import React from 'react';
import { Link } from 'react-router-dom';
import './PreviewShell.css';

export const PreviewOptions = ({ legend, options, value, onChange }) => (
  <fieldset className="dev-preview__group">
    <legend className="dev-preview__legend">{legend}</legend>
    <div className="dev-preview__options">
      {options.map((option) => (
        <button
          key={option.id}
          type="button"
          className="dev-preview__option"
          aria-pressed={value === option.id}
          onClick={() => onChange(option.id)}
        >
          {option.label}
        </button>
      ))}
    </div>
  </fieldset>
);

const WIDTH_OPTIONS = [
  { id: 'wide', label: 'Desktop' },
  { id: 'mobile', label: 'Mobile' },
];

const PreviewShell = ({
  title,
  description,
  controls,
  width = 'wide',
  onWidthChange,
  children,
}) => (
  <div className="dev-preview">
    <div className="dev-preview__header">
      <Link className="dev-preview__back" to="/dev">
        ← All previews
      </Link>
      <h1 className="dev-preview__title">{title}</h1>
      {description && <p className="dev-preview__description">{description}</p>}
    </div>

    <div className="dev-preview__controls">
      {controls}
      {onWidthChange && (
        <PreviewOptions
          legend="Viewport"
          options={WIDTH_OPTIONS}
          value={width}
          onChange={onWidthChange}
        />
      )}
    </div>

    <div className={`dev-preview__stage dev-preview__stage--${width}`}>
      {children}
    </div>
  </div>
);

export default PreviewShell;
