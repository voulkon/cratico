import DOMPurify from 'dompurify';

const ALLOWED_HIGHLIGHT_TAGS = ['em', 'mark', 'strong', 'b'];
const SAFE_MARKDOWN_PROTOCOLS = new Set(['http:', 'https:', 'mailto:']);

export const sanitizeHighlightHtml = (html) => {
  if (!html) return '';
  return DOMPurify.sanitize(String(html), {
    ALLOWED_TAGS: ALLOWED_HIGHLIGHT_TAGS,
    ALLOWED_ATTR: [],
  });
};

export const safeExternalUrl = (url, { allowMailto = false } = {}) => {
  if (!url) return null;
  const value = String(url).trim();
  if (!value) return null;
  try {
    const parsed = new URL(value, window.location.origin);
    if (parsed.protocol === 'http:' || parsed.protocol === 'https:') {
      return parsed.href;
    }
    if (allowMailto && parsed.protocol === 'mailto:') {
      return parsed.href;
    }
  } catch (error) {
    return null;
  }
  return null;
};

export const safeMarkdownUrlTransform = (url) => {
  if (!url) return '';
  const value = String(url).trim();
  if (!value) return '';
  if (value.startsWith('#')) return value;
  if (value.startsWith('//')) return '';
  if (value.startsWith('/')) return value;
  if (value.startsWith('./') || value.startsWith('../')) return value;
  try {
    const parsed = new URL(value, window.location.origin);
    return SAFE_MARKDOWN_PROTOCOLS.has(parsed.protocol) ? value : '';
  } catch (error) {
    return '';
  }
};
