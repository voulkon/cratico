import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useLocation } from 'react-router-dom';
import './DevFontInspector.css';

const FONT_SCOPE_SELECTOR = '.dev-preview__stage, .dev-index';
const OVERRIDE_STYLE_ATTR = 'data-dev-font-overrides';
const STACK_ATTR = 'data-dev-font-stack';

const SYSTEM_FONT_OPTIONS = [
  { id: 'system-ui', label: 'System UI', css: 'system-ui' },
  { id: 'georgia', label: 'Georgia', css: 'Georgia' },
  { id: 'arial', label: 'Arial', css: 'Arial' },
  { id: 'helvetica', label: 'Helvetica', css: 'Helvetica' },
  { id: 'courier-new', label: 'Courier New', css: "'Courier New'" },
  { id: 'sans-serif', label: 'Sans-serif (generic)', css: 'sans-serif' },
  { id: 'serif', label: 'Serif (generic)', css: 'serif' },
  { id: 'monospace', label: 'Monospace (generic)', css: 'monospace' },
];

const GOOGLE_FONT_OPTIONS = [
  {
    id: 'dm-sans',
    label: 'DM Sans',
    css: "'DM Sans'",
    google: 'DM+Sans:opsz,wght@9..40,400;9..40,500;9..40,600;9..40,700',
  },
  {
    id: 'dm-serif-display',
    label: 'DM Serif Display',
    css: "'DM Serif Display'",
    google: 'DM+Serif+Display:ital@0;1',
  },
  {
    id: 'inter',
    label: 'Inter',
    css: "'Inter'",
    google: 'Inter:wght@400;500;600;700',
  },
  {
    id: 'playfair-display',
    label: 'Playfair Display',
    css: "'Playfair Display'",
    google: 'Playfair+Display:ital,wght@0,400;0,700;1,400',
  },
  {
    id: 'lora',
    label: 'Lora',
    css: "'Lora'",
    google: 'Lora:ital,wght@0,400;0,500;0,600;0,700;1,400',
  },
  {
    id: 'source-serif-4',
    label: 'Source Serif 4',
    css: "'Source Serif 4'",
    google: 'Source+Serif+4:ital,wght@0,400;0,600;0,700;1,400',
  },
  {
    id: 'ibm-plex-sans',
    label: 'IBM Plex Sans',
    css: "'IBM Plex Sans'",
    google: 'IBM+Plex+Sans:wght@400;500;600;700',
  },
  {
    id: 'ibm-plex-serif',
    label: 'IBM Plex Serif',
    css: "'IBM Plex Serif'",
    google: 'IBM+Plex+Serif:wght@400;500;600;700',
  },
  {
    id: 'roboto',
    label: 'Roboto',
    css: "'Roboto'",
    google: 'Roboto:wght@400;500;700',
  },
  {
    id: 'merriweather',
    label: 'Merriweather',
    css: "'Merriweather'",
    google: 'Merriweather:ital,wght@0,400;0,700;1,400',
  },
  {
    id: 'jetbrains-mono',
    label: 'JetBrains Mono',
    css: "'JetBrains Mono'",
    google: 'JetBrains+Mono:wght@400;500;700',
  },
  {
    id: 'space-grotesk',
    label: 'Space Grotesk',
    css: "'Space Grotesk'",
    google: 'Space+Grotesk:wght@400;500;600;700',
  },
];

const FONT_OPTIONS = [...SYSTEM_FONT_OPTIONS, ...GOOGLE_FONT_OPTIONS];

const GENERIC_FAMILIES = new Set([
  'serif',
  'sans-serif',
  'monospace',
  'cursive',
  'fantasy',
  'system-ui',
  'ui-serif',
  'ui-sans-serif',
  'ui-monospace',
  'ui-rounded',
  'emoji',
  'math',
  'fangsong',
]);

export const hashStack = (stack) => {
  let hash = 2166136261;
  for (let i = 0; i < stack.length; i += 1) {
    hash ^= stack.charCodeAt(i);
    hash = Math.imul(hash, 16777619);
  }
  return (hash >>> 0).toString(36);
};

export const primaryFamily = (stack) => {
  const first = stack.split(',')[0].trim();
  return first.replace(/^["']|["']$/g, '') || stack;
};

export const toCssFamilyValue = (raw) => {
  const trimmed = raw.trim();
  if (!trimmed) return '';
  if (trimmed.includes(',')) return trimmed;
  if (GENERIC_FAMILIES.has(trimmed.toLowerCase())) return trimmed.toLowerCase();
  return `"${trimmed.replace(/\\/g, '\\\\').replace(/"/g, '\\"')}"`;
};

const resolveOverrideFamily = (choice) => {
  if (!choice) return '';
  if (choice.optionId === 'custom') return toCssFamilyValue(choice.customFamily || '');
  const option = FONT_OPTIONS.find((item) => item.id === choice.optionId);
  return option ? option.css : '';
};

const isInsideInspector = (node) => {
  if (!(node instanceof Element)) {
    return Boolean(node.parentElement && node.parentElement.closest('[data-dev-font-inspector]'));
  }
  return Boolean(node.closest('[data-dev-font-inspector]'));
};

const DevFontInspector = () => {
  const location = useLocation();
  const [open, setOpen] = useState(false);
  const [fonts, setFonts] = useState([]);
  const [scanned, setScanned] = useState(false);
  const [overrides, setOverrides] = useState({});
  const styleRef = useRef(null);

  useEffect(() => {
    const style = document.createElement('style');
    style.setAttribute(OVERRIDE_STYLE_ATTR, '');
    document.head.appendChild(style);
    styleRef.current = style;
    return () => {
      styleRef.current = null;
      style.remove();
    };
  }, []);

  const scanFonts = useCallback(() => {
    const scope = document.querySelector(FONT_SCOPE_SELECTOR);
    if (!scope) {
      setFonts((previous) => (previous.length ? [] : previous));
      setScanned(true);
      return;
    }

    const style = styleRef.current;
    if (style) style.disabled = true;

    scope.querySelectorAll(`[${STACK_ATTR}]`).forEach((element) => {
      element.removeAttribute(STACK_ATTR);
    });
    scope.removeAttribute(STACK_ATTR);

    const counts = new Map();
    const ids = new Map();
    const stackId = (stack) => {
      if (!ids.has(stack)) ids.set(stack, hashStack(stack));
      return ids.get(stack);
    };

    const inspect = (element) => {
      const tag = element.tagName;
      if (['SCRIPT', 'STYLE', 'NOSCRIPT', 'LINK', 'META'].includes(tag)) return;
      if (isInsideInspector(element)) return;

      const computed = window.getComputedStyle(element);
      if (computed.display === 'none' || computed.visibility === 'hidden') return;

      const hasOwnText = Array.from(element.childNodes).some(
        (node) => node.nodeType === 3 && node.textContent.trim().length > 0
      );
      const isControl = ['INPUT', 'TEXTAREA', 'SELECT', 'BUTTON'].includes(tag);
      if (!hasOwnText && !isControl) return;

      const stack = computed.fontFamily.trim();
      if (!stack) return;

      counts.set(stack, (counts.get(stack) || 0) + 1);
      element.setAttribute(STACK_ATTR, stackId(stack));
    };

    inspect(scope);
    scope.querySelectorAll('*').forEach(inspect);

    if (style) style.disabled = false;

    const nextFonts = Array.from(counts, ([stack, count]) => ({
      stack,
      id: stackId(stack),
      family: primaryFamily(stack),
      count,
    })).sort(
      (a, b) =>
        b.count - a.count ||
        a.family.localeCompare(b.family) ||
        a.stack.localeCompare(b.stack)
    );

    setFonts(nextFonts);
    setScanned(true);
  }, []);

  useEffect(() => {
    let timer = null;
    let disposed = false;
    const schedule = (delay = 80) => {
      if (disposed || timer !== null) return;
      timer = window.setTimeout(() => {
        timer = null;
        if (!disposed) scanFonts();
      }, delay);
    };
    const handleResize = () => schedule();

    scanFonts();

    const observer = new MutationObserver((mutations) => {
      if (mutations.some((mutation) => !isInsideInspector(mutation.target))) {
        schedule();
      }
    });
    observer.observe(document.body, {
      childList: true,
      subtree: true,
      characterData: true,
      attributes: true,
      attributeFilter: ['class', 'style', 'hidden'],
    });

    if (document.fonts && document.fonts.ready && document.fonts.ready.then) {
      document.fonts.ready.then(() => schedule(0));
    }
    window.addEventListener('resize', handleResize);

    return () => {
      disposed = true;
      if (timer !== null) window.clearTimeout(timer);
      observer.disconnect();
      window.removeEventListener('resize', handleResize);
    };
  }, [location.pathname, scanFonts]);

  const overridesCss = useMemo(() => {
    const rules = [];
    fonts.forEach((font) => {
      const choice = overrides[font.stack];
      const family = resolveOverrideFamily(choice);
      if (!family) return;
      rules.push(
        `[${STACK_ATTR}="${font.id}"] { font-family: ${family}, ${font.stack} !important; }`
      );
    });
    return rules.join('\n');
  }, [fonts, overrides]);

  useEffect(() => {
    if (styleRef.current) styleRef.current.textContent = overridesCss;
  }, [overridesCss]);

  useEffect(() => {
    Object.values(overrides).forEach((choice) => {
      if (choice.optionId === 'custom') return;
      const option = FONT_OPTIONS.find((item) => item.id === choice.optionId);
      if (!option || !option.google) return;
      const linkId = `dev-font-link-${option.id}`;
      if (document.getElementById(linkId)) return;
      const link = document.createElement('link');
      link.id = linkId;
      link.rel = 'stylesheet';
      link.href = `https://fonts.googleapis.com/css2?family=${option.google}&display=swap`;
      link.setAttribute('data-dev-font-link', '');
      document.head.appendChild(link);
    });
  }, [overrides]);

  useEffect(
    () => () => {
      document.querySelectorAll('link[data-dev-font-link]').forEach((link) => {
        link.remove();
      });
    },
    []
  );

  const updateOverride = (stack, optionId) => {
    setOverrides((previous) => {
      if (!optionId) {
        const next = { ...previous };
        delete next[stack];
        return next;
      }
      const previousChoice = previous[stack];
      if (optionId === 'custom') {
        return {
          ...previous,
          [stack]: {
            optionId,
            customFamily:
              previousChoice && previousChoice.optionId === 'custom'
                ? previousChoice.customFamily
                : '',
          },
        };
      }
      return { ...previous, [stack]: { optionId } };
    });
  };

  const updateCustomFamily = (stack, customFamily) => {
    setOverrides((previous) => ({
      ...previous,
      [stack]: { optionId: 'custom', customFamily },
    }));
  };

  const resetOverrides = () => setOverrides({});
  const activeOverrideCount = Object.keys(overrides).length;

  return (
    <div className="dev-fonts" data-dev-font-inspector>
      <button
        type="button"
        className="dev-fonts__toggle"
        aria-expanded={open}
        aria-controls="dev-fonts-panel"
        onClick={() => setOpen((value) => !value)}
      >
        {open ? 'Close fonts' : `Fonts${fonts.length ? ` (${fonts.length})` : ''}`}
      </button>

      {open && (
        <section
          id="dev-fonts-panel"
          className="dev-fonts__panel"
          aria-label="Preview font inspector"
        >
          <header className="dev-fonts__header">
            <h2 className="dev-fonts__title">Fonts in this preview</h2>
            <p className="dev-fonts__hint">
              Detected from rendered text. Changes apply only to this preview stage.
            </p>
          </header>

          {fonts.length === 0 ? (
            <p className="dev-fonts__empty">
              {scanned
                ? 'No rendered text found in this preview.'
                : 'Scanning rendered text...'}
            </p>
          ) : (
            <ul className="dev-fonts__list">
              {fonts.map((font) => {
                const choice = overrides[font.stack];
                const selected = choice ? choice.optionId : '';
                const selectId = `dev-font-${font.id}`;
                const chosenOption = FONT_OPTIONS.find((item) => item.id === selected);
                const customValue = choice && choice.optionId === 'custom'
                  ? choice.customFamily
                  : '';

                return (
                  <li key={font.stack} className="dev-fonts__row">
                    <label className="dev-fonts__label" htmlFor={selectId}>
                      <span className="dev-fonts__label-top">
                        <span className="dev-fonts__family">{font.family}</span>
                        <span className="dev-fonts__count">
                          {font.count} {font.count === 1 ? 'element' : 'elements'}
                        </span>
                      </span>
                      <span className="dev-fonts__stack" title={font.stack}>
                        {font.stack}
                      </span>
                    </label>

                    <select
                      id={selectId}
                      className="dev-fonts__select"
                      value={selected}
                      onChange={(event) =>
                        updateOverride(font.stack, event.target.value)
                      }
                    >
                      <option value="">Keep original</option>
                      <optgroup label="System">
                        {SYSTEM_FONT_OPTIONS.map((option) => (
                          <option key={option.id} value={option.id}>
                            {option.label}
                          </option>
                        ))}
                      </optgroup>
                      <optgroup label="Google Fonts">
                        {GOOGLE_FONT_OPTIONS.map((option) => (
                          <option key={option.id} value={option.id}>
                            {option.label}
                          </option>
                        ))}
                      </optgroup>
                      <option value="custom">Custom family...</option>
                    </select>

                    {selected === 'custom' && (
                      <input
                        type="text"
                        className="dev-fonts__input"
                        aria-label={`Custom font family for ${font.family}`}
                        placeholder="Font family name"
                        value={customValue}
                        onChange={(event) =>
                          updateCustomFamily(font.stack, event.target.value)
                        }
                      />
                    )}

                    {selected && selected !== 'custom' && chosenOption && (
                      <p className="dev-fonts__status">
                        Now using {chosenOption.label}
                      </p>
                    )}
                    {selected === 'custom' && customValue.trim() && (
                      <p className="dev-fonts__status">
                        Now using {customValue.trim()}
                      </p>
                    )}
                  </li>
                );
              })}
            </ul>
          )}

          <div className="dev-fonts__footer">
            <button type="button" className="dev-fonts__action" onClick={scanFonts}>
              Rescan
            </button>
            <button
              type="button"
              className="dev-fonts__action"
              onClick={resetOverrides}
              disabled={activeOverrideCount === 0}
            >
              Reset all
            </button>
          </div>
        </section>
      )}
    </div>
  );
};

export default DevFontInspector;
