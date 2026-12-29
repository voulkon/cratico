import React, { useEffect, useId, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useDashboardGridSection } from './DashboardGridContext';
import Card from './Card';
import Chevron from './Chevron';
import './CollapsibleCard.css';

/**
 * CollapsibleCard — a single, canonical collapsible <details> card.
 *
 * Centralizes the collapsible summary row and chevron for every collapsible
 * section in the app. The card shell and body padding come from the shared
 * Card component. Consumers only provide title/subtitle/badge/content.
 *
 * Visual spec (enforced here, not duplicated across consumers):
 *   • Shared Card shell with hover lift for collapsible cards
 *   • Centered framed title in --text-color (not --palette-primary)
 *   • Chevron pinned absolute-right; optional badge sits left of it
 *   • Content divider (border-top) only visible when the card is open
 *
 * Props:
 *   title         – ReactNode for the main title
 *   subtitle      – ReactNode rendered after the title (counts, target names, …)
 *   badge         – ReactNode rendered right-side, before the chevron
 *   open          – controlled open state (omit for uncontrolled)
 *   onToggle      – (open: boolean) => void — controlled toggle handler
 *   defaultOpen   – initial open state when uncontrolled (default: true)
 *   accentBorder  – show 4px left accent border (default: false)
 *   className     – forwarded to the root element
 *   children      – collapsible body content
 *   tag           – "details" (default, native <details>) or "div"
 *                   Use "div" when the card sits inside a flex/grid
 *                   container that needs to constrain the card's height
 *                   (<details> doesn't reliably constrain its children).
 */
const CollapsibleCard = ({
  title,
  subtitle,
  badge,
  open: controlledOpen,
  onToggle,
  defaultOpen = true,
  accentBorder = false,
  className = '',
  children,
  tag = 'details',
}) => {
  const [uncontrolledOpen, setUncontrolledOpen] = useState(defaultOpen);
  const titleRef = useRef(null);
  const [titleTooltip, setTitleTooltip] = useState(null);
  const cardId = useId();

  const isControlled = controlledOpen !== undefined;
  const isOpen = isControlled ? controlledOpen : uncontrolledOpen;

  const showTitleTooltip = () => {
    const el = titleRef.current;
    if (!el || el.scrollWidth <= el.clientWidth) return;
    const text = el.textContent?.trim();
    if (!text) return;
    const rect = el.getBoundingClientRect();
    setTitleTooltip({
      text,
      top: rect.bottom + 6,
      left: rect.left + rect.width / 2,
    });
  };

  const hideTitleTooltip = () => setTitleTooltip(null);

  useEffect(() => {
    if (!titleTooltip) return undefined;
    const hide = () => setTitleTooltip(null);
    window.addEventListener('scroll', hide, true);
    window.addEventListener('resize', hide);
    return () => {
      window.removeEventListener('scroll', hide, true);
      window.removeEventListener('resize', hide);
    };
  }, [titleTooltip]);

  const setOpenState = (next) => {
    if (isControlled) {
      onToggle?.(next);
    } else {
      setUncontrolledOpen(next);
    }
  };

  useDashboardGridSection({ id: cardId, isOpen, setOpen: setOpenState });

  const handleDivClick = (e) => {
    if (e.target.closest?.('button, a, input, select, textarea, label')) {
      return;
    }
    hideTitleTooltip();
    setOpenState(!isOpen);
  };

  const handleDivKeyDown = (e) => {
    if (e.target !== e.currentTarget) return;
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      hideTitleTooltip();
      setOpenState(!isOpen);
    }
  };

  const handleDetailsToggle = (e) => {
    // Ignore toggle events that bubble up from nested <details> elements.
    if (e.target !== e.currentTarget) return;
    hideTitleTooltip();
    setOpenState(e.target.open);
  };

  const rootClass = ['collapsible-card', className].filter(Boolean).join(' ');

  const summaryContent = (
    <>
      <span className="collapsible-card__title-group">
        <span
          ref={titleRef}
          className="collapsible-card__title"
          onMouseEnter={showTitleTooltip}
          onMouseLeave={hideTitleTooltip}
        >
          {title}
        </span>
        {subtitle && (
          <span className="collapsible-card__subtitle">{subtitle}</span>
        )}
      </span>

      <span className="collapsible-card__right">
        {badge}
        <Chevron open={isOpen} className="collapsible-card__chevron" />
      </span>
    </>
  );

  const tooltipNode = titleTooltip
    ? createPortal(
        <span
          className="collapsible-card__tooltip"
          role="tooltip"
          style={{ top: titleTooltip.top, left: titleTooltip.left }}
        >
          {titleTooltip.text}
        </span>,
        document.body
      )
    : null;

  if (tag === 'div') {
    return (
      <>
        <Card className={rootClass} accentBorder={accentBorder} interactive>
          <div
            className="collapsible-card__summary"
            onClick={handleDivClick}
            role="button"
            tabIndex={0}
            aria-expanded={isOpen}
            onFocus={showTitleTooltip}
            onBlur={hideTitleTooltip}
            onKeyDown={handleDivKeyDown}
          >
            {summaryContent}
          </div>
          <div
            className="card__body collapsible-card__content"
            hidden={!isOpen}
          >
            {children}
          </div>
        </Card>
        {tooltipNode}
      </>
    );
  }

  return (
    <>
      <Card
        tag="details"
        className={rootClass}
        accentBorder={accentBorder}
        interactive
        open={isOpen}
        onToggle={handleDetailsToggle}
      >
        <summary
          className="collapsible-card__summary"
          onFocus={showTitleTooltip}
          onBlur={hideTitleTooltip}
        >
          {summaryContent}
        </summary>

        <div className="card__body collapsible-card__content">{children}</div>
      </Card>
      {tooltipNode}
    </>
  );
};

export default CollapsibleCard;
