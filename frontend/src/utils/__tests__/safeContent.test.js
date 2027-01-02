import {
  safeExternalUrl,
  safeMarkdownUrlTransform,
  sanitizeHighlightHtml,
} from '../safeContent';

describe('sanitizeHighlightHtml', () => {
  it('keeps highlight tags and strips scripts, images, events, and links', () => {
    const dirty = '<em>match</em><mark>term</mark><img src=x onerror=alert(1)><script>alert(1)</script><a href="javascript:alert(1)">link</a>';
    const clean = sanitizeHighlightHtml(dirty);

    expect(clean).toContain('<em>match</em>');
    expect(clean).toContain('<mark>term</mark>');
    expect(clean).not.toContain('<img');
    expect(clean).not.toContain('onerror');
    expect(clean).not.toContain('<script');
    expect(clean).not.toContain('javascript:');
    expect(clean).not.toContain('<a ');
  });

  it('returns an empty string for empty input', () => {
    expect(sanitizeHighlightHtml('')).toBe('');
    expect(sanitizeHighlightHtml(null)).toBe('');
  });
});

describe('safeExternalUrl', () => {
  it('allows http and https URLs', () => {
    expect(safeExternalUrl('https://diavgeia.gov.gr/doc/123')).toBe(
      'https://diavgeia.gov.gr/doc/123'
    );
    expect(safeExternalUrl('http://example.com/a')).toBe('http://example.com/a');
  });

  it('blocks javascript and data URLs', () => {
    expect(safeExternalUrl('javascript:alert(1)')).toBeNull();
    expect(safeExternalUrl('data:text/html,<script>alert(1)</script>')).toBeNull();
  });

  it('allows mailto only when requested', () => {
    expect(safeExternalUrl('mailto:info@example.com')).toBeNull();
    expect(
      safeExternalUrl('mailto:info@example.com', { allowMailto: true })
    ).toBe('mailto:info@example.com');
  });
});

describe('safeMarkdownUrlTransform', () => {
  it('allows https, mailto, anchors, and relative paths', () => {
    expect(safeMarkdownUrlTransform('https://example.com/x')).toBe(
      'https://example.com/x'
    );
    expect(safeMarkdownUrlTransform('mailto:info@example.com')).toBe(
      'mailto:info@example.com'
    );
    expect(safeMarkdownUrlTransform('#section')).toBe('#section');
    expect(safeMarkdownUrlTransform('/decision/abc')).toBe('/decision/abc');
  });

  it('blocks javascript, data, and protocol-relative URLs', () => {
    expect(safeMarkdownUrlTransform('javascript:alert(1)')).toBe('');
    expect(safeMarkdownUrlTransform('data:text/html,<script>alert(1)</script>')).toBe('');
    expect(safeMarkdownUrlTransform('//evil.example/payload')).toBe('');
  });
});
