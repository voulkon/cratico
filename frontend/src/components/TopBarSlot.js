import { useLayoutEffect, useState } from 'react';
import { createPortal } from 'react-dom';

/**
 * TopBarSlot — renders children into the fixed top-bar area (to the right
 * of the logo) via a React Portal.
 *
 * Usage from any page:
 *   <TopBarSlot>
 *     <span>My page header</span>
 *   </TopBarSlot>
 *
 * Returns null when the portal target (#top-bar-slot) hasn't mounted yet.
 * Pass fallbackInline to render the children in place when no slot exists
 * (for example in standalone preview pages).
 */
const TopBarSlot = ({ children, fallbackInline = false }) => {
  const [target, setTarget] = useState(() =>
    typeof document !== 'undefined' ? document.getElementById('top-bar-slot') : null
  );

  useLayoutEffect(() => {
    if (target) return;
    const found = document.getElementById('top-bar-slot');
    if (found) setTarget(found);
  }, [target]);

  if (!target) {
    return fallbackInline ? children : null;
  }
  return createPortal(children, target);
};

export default TopBarSlot;
