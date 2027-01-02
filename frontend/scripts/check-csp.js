#!/usr/bin/env node
/**
 * Guards the production CSP contract:
 * - public/index.html must not contain inline executable script blocks
 *   (script-src has no 'unsafe-inline'). Non-executable data blocks such as
 *   application/ld+json are allowed.
 * - When the repo nginx snippet is available, its script-src must stay free of
 *   'unsafe-inline'.
 */

const fs = require('fs');
const path = require('path');

const ROOT = path.resolve(__dirname, '..');
const INDEX_HTML = path.join(ROOT, 'public', 'index.html');
const CSP_FILE = path.resolve(ROOT, '..', 'nginx', 'snippets', 'frontend-csp.conf');

const failures = [];

const html = fs.readFileSync(INDEX_HTML, 'utf8');
const scriptTags = [...html.matchAll(/<script\b([^>]*)>/gi)].map((match) => match[1]);
for (const attrs of scriptTags) {
  if (/\btype\s*=\s*["']application\/ld\+json["']/i.test(attrs)) {
    continue;
  }
  if (!/\bsrc\s*=/i.test(attrs)) {
    failures.push('inline <script> found in public/index.html; move it to a file');
  }
}

if (fs.existsSync(CSP_FILE)) {
  const conf = fs.readFileSync(CSP_FILE, 'utf8');
  const policyMatch = conf.match(/Content-Security-Policy\s+"([^"]+)"/i);
  if (!policyMatch) {
    failures.push('no Content-Security-Policy header found in frontend-csp.conf');
  } else {
    const directives = {};
    for (const part of policyMatch[1].split(';')) {
      const trimmed = part.trim();
      if (!trimmed) continue;
      const [name, ...values] = trimmed.split(/\s+/);
      directives[name] = values;
    }
    const scriptSrc = directives['script-src'];
    if (!scriptSrc) {
      failures.push('CSP is missing script-src');
    } else if (scriptSrc.includes("'unsafe-inline'")) {
      failures.push("CSP script-src must not allow 'unsafe-inline'");
    } else if (!scriptSrc.includes("'self'")) {
      failures.push("CSP script-src must allow 'self'");
    }
    for (const directive of ['object-src', 'base-uri', 'frame-ancestors']) {
      if (!directives[directive] || directives[directive].length === 0) {
        failures.push(`CSP is missing ${directive}`);
      }
    }
  }
}

if (failures.length) {
  for (const failure of failures) {
    console.error(`check-csp: ${failure}`);
  }
  process.exit(1);
}

console.log('CSP checks OK');
