import { createContext, useContext, useEffect, useRef } from 'react';

const DashboardGridContext = createContext(null);

export default DashboardGridContext;

export const useDashboardGrid = () => useContext(DashboardGridContext);

/**
 * Registers a collapsible card with the surrounding DashboardGrid so the
 * grid's "Expand all" / "Collapse all" control can open and close it, and so
 * the control can reflect whether any card is currently open.
 */
export const useDashboardGridSection = ({ id, isOpen, setOpen }) => {
  const control = useDashboardGrid();
  const setOpenRef = useRef(setOpen);
  setOpenRef.current = setOpen;

  useEffect(() => {
    if (!control) return undefined;
    return control.register(id, (open) => setOpenRef.current?.(open));
  }, [control, id]);

  useEffect(() => {
    if (!control) return undefined;
    control.reportOpen(id, isOpen);
    return undefined;
  }, [control, id, isOpen]);
};
