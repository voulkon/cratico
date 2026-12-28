import React from 'react';
import './ToggleSwitch.css';

const ToggleSwitch = ({
  checked,
  onChange,
  label,
  ariaLabel,
  disabled = false,
  variant,
  className = '',
}) => {
  const classes = [
    'toggle-switch',
    checked ? 'is-checked' : '',
    variant ? `toggle-switch--${variant}` : '',
    disabled ? 'is-disabled' : '',
    className,
  ]
    .filter(Boolean)
    .join(' ');

  return (
    <label className={classes}>
      <input
        className="toggle-switch__input"
        type="checkbox"
        checked={checked}
        onChange={onChange}
        disabled={disabled}
        aria-label={ariaLabel || label}
      />
      <span className="toggle-slider" aria-hidden="true" />
      {label && <span className="toggle-label">{label}</span>}
    </label>
  );
};

export default ToggleSwitch;
