import en from '../locales/en.json';
import el from '../locales/el.json';

const translations = { en, el };

export const t = (key, params = {}) => {
  const saved = typeof localStorage !== 'undefined'
    ? localStorage.getItem('preferred-language')
    : null;
  const language = translations[saved] ? saved : 'el';
  const value = key.split('.').reduce(
    (acc, part) => (acc && typeof acc === 'object' ? acc[part] : undefined),
    translations[language]
  ) ?? key.split('.').reduce(
    (acc, part) => (acc && typeof acc === 'object' ? acc[part] : undefined),
    translations.en
  );

  if (typeof value !== 'string') return key;

  return value.replace(/\{(\w+)\}/g, (match, param) =>
    params[param] !== undefined ? params[param] : match
  );
};
