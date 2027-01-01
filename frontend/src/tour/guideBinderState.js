const BINDER_DISMISSED_KEY = 'crat.tour.binder.v1.dismissed';
export const GUIDE_BINDER_RESTORE_EVENT = 'crat:guide-binder-restore';

export const readBinderDismissed = () => {
  try {
    return localStorage.getItem(BINDER_DISMISSED_KEY) === '1';
  } catch (error) {
    return false;
  }
};

export const markBinderDismissed = () => {
  try {
    localStorage.setItem(BINDER_DISMISSED_KEY, '1');
  } catch (error) {
    // Storage can be blocked by the browser. The click still hides the binder.
  }
};

export const restoreBinder = () => {
  try {
    localStorage.removeItem(BINDER_DISMISSED_KEY);
  } catch (error) {
    // Storage can be blocked by the browser. The event still restores the binder.
  }
  window.dispatchEvent(new Event(GUIDE_BINDER_RESTORE_EVENT));
};
