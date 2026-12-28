import React from 'react';
import './Card.css';

/**
 * Card — shared static card shell.
 *
 * Owns the neobrutalist border, radius, hard-offset shadow, and body padding
 * used by both CollapsibleCard and non-collapsible cards like TimeRangeSection.
 */
const Card = ({
  tag: Tag = 'div',
  className = '',
  accentBorder = false,
  interactive = false,
  children,
  ...rest
}) => {
  const rootClass = [
    'card',
    interactive ? 'card--interactive' : '',
    accentBorder ? 'card--accent' : '',
    className,
  ]
    .filter(Boolean)
    .join(' ');

  return (
    <Tag className={rootClass} {...rest}>
      {children}
    </Tag>
  );
};

export default Card;
