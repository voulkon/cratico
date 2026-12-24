#!/usr/bin/env node
/**
 * check-font-families.js
 *
 * Fails when a stylesheet under src/ declares a font family inline instead of
 * using the central --font-sans / --font-serif / --font-mono tokens.
 */

const fs = require('fs');
const path = require('path');

const SRC_DIR = path.resolve(__dirname, '..', 'src');
const ALLOWED_VALUES = new Set(['inherit']);

function walk(dir) {
  const results = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      results.push(...walk(full));
    } else if (entry.isFile() && entry.name.endsWith('.css')) {
      results.push(full);
    }
  }
  return results;
}

const cssFiles = walk(SRC_DIR);
const violations = [];

const isAllowed = (value) => {
  const normalized = value.replace(/\s+/g, ' ').trim();
  if (ALLOWED_VALUES.has(normalized)) return true;
  return /^var\(--font-(sans|serif|mono)\)$/.test(normalized);
};

for (const file of cssFiles) {
  const content = fs.readFileSync(file, 'utf8');
  const withoutComments = content.replace(/\/\*[\s\S]*?\*\//g, (match) =>
    match.replace(/[^\n]/g, ' ')
  );
  const pattern = /\b(font-family|font)\s*:\s*([^;}]+)/g;
  let match;
  while ((match = pattern.exec(withoutComments)) !== null) {
    const value = match[2].trim();
    if (isAllowed(value)) continue;
    const line = withoutComments.slice(0, match.index).split('\n').length;
    violations.push({
      file: path.relative(SRC_DIR, file),
      line,
      property: match[1],
      value,
    });
  }
}

if (violations.length === 0) {
  console.log(`[OK] All font declarations in ${cssFiles.length} CSS files use --font-* tokens`);
  process.exit(0);
}

console.error(
  `[ERROR] Found ${violations.length} hard-coded font declaration(s); use var(--font-sans|serif|mono):\n`
);
for (const violation of violations) {
  console.error(
    `  ${violation.file}:${violation.line} ${violation.property}: ${violation.value};`
  );
}
process.exit(1);
