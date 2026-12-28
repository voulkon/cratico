/**
 * Collapse runs of whitespace and trim. Keeps card labels and titles from
 * growing tall because of stray line breaks in source data.
 */
export const normalizeText = (value) =>
  String(value ?? '').replace(/\s+/g, ' ').trim();
