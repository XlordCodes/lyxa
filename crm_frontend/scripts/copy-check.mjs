#!/usr/bin/env node
/**
 * The words a person reads, held to plain and short.
 *
 * A shop owner scanning a screen does not read a paragraph, and a word that
 * describes the system ("workspace", "canonical", "held") is not an answer to
 * "what happened to my message". This reads the frontend's own source with the
 * TypeScript parser and checks every string a person can see:
 *
 *   1. longer than MAX_CHARS on one line - a label is not a paragraph;
 *   2. more than one sentence - one idea per line;
 *   3. a word from JARGON, unless it is in the allowlist with a reason.
 *
 * The limits come from the strings that already exist rather than from taste:
 * the longest label that reads well on a phone at 390px is around 90 characters
 * in this design system (a 13px label wraps to three lines past that), and the
 * screens that read best - the lead list, the invoice register - have no string
 * over 90. Anything longer needs a reason in docs/copy-allow.json, and the
 * reason has to say why the length is doing work.
 *
 *   node scripts/copy-check.mjs          # report and fail on a problem
 *   node scripts/copy-check.mjs --list   # report every string, fail on nothing
 */

import fs from 'node:fs';
import path from 'node:path';
import ts from 'typescript';

const ROOT = path.resolve(process.cwd());
const SRC = path.join(ROOT, 'src');
const ALLOW = path.join(ROOT, 'docs', 'copy-allow.json');

export const MAX_CHARS = 90;

/** Words that describe the system, not what happened to the person's customer. */
export const JARGON = [
  'workspace',
  'tenant',
  'canonical',
  'payload',
  'endpoint',
  'webhook',
  'RLS',
  'null',
  'undefined',
  'env',
  'API',
  'schema',
  'migration',
  // These three are the product's own words for its machinery, not a shop
  // owner's words for what happens. Whether a screen may use one is a
  // vocabulary decision, and the decision is written in the allowlist with a
  // reason - not left off the list because it feels normal to the people who
  // built it.
  'trigger',
  'action',
  'consent',
  // Words a developer reads and a shop owner does not. Added after the Capture
  // screen passed the check while still saying "token", "revoke", "rotate",
  // "JSON" and "ingest" - a check whose word list is too short reports a number
  // that means less than it looks like it means.
  'token',
  'revoke',
  'rotate',
  'JSON',
  'ingest',
  'script',
];

/** Attributes whose value a person reads. */
const VISIBLE_ATTRS = new Set([
  'label',
  'title',
  'description',
  'placeholder',
  'alt',
  'helper',
  'hint',
  'empty',
  'message',
  'confirmText',
  'aria-label',
  'ariaLabel',
  'heading',
  'caption',
]);

function filesUnder(dir) {
  const out = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      if (entry.name === 'node_modules') continue;
      out.push(...filesUnder(full));
    } else if (/\.tsx?$/.test(entry.name)) {
      out.push(full);
    }
  }
  return out;
}

/** The strings a person can read, with where they came from. */
export function visibleStrings() {
  const found = [];
  for (const file of filesUnder(SRC)) {
    const source = ts.createSourceFile(
      file,
      fs.readFileSync(file, 'utf8'),
      ts.ScriptTarget.Latest,
      true,
      file.endsWith('.tsx') ? ts.ScriptKind.TSX : ts.ScriptKind.TS,
    );
    const rel = path.relative(ROOT, file);

    const add = (text, node, isLiteral = false) => {
      const raw = String(text);
      const value = raw.replace(/\s+/g, ' ').trim();
      if (value.length < 3) return;
      const { line } = source.getLineAndCharacterOfPosition(node.getStart(source));
      // A quoted string that begins with spaces carries the line's indentation
      // inside itself. It renders correctly because HTML collapses whitespace,
      // which is why eight of them shipped before anyone saw one in the source.
      // One leading space is deliberate in JSX (a separator between words);
      // two or more is indentation that ended up inside the string.
      const padded = isLiteral && /^ {2,}/.test(raw);
      found.push({ file: rel, line: line + 1, text: value, padded });
    };

    const visit = (node) => {
      // Text sitting between tags.
      if (ts.isJsxText(node)) {
        add(node.text, node);
      }
      // A string in an attribute a person reads.
      if (ts.isJsxAttribute(node) && node.initializer) {
        const name = node.name.getText(source);
        if (VISIBLE_ATTRS.has(name)) {
          if (ts.isStringLiteral(node.initializer)) add(node.initializer.text, node, true);
          else if (ts.isJsxExpression(node.initializer) && node.initializer.expression) {
            const expr = node.initializer.expression;
            if (ts.isStringLiteral(expr) || ts.isNoSubstitutionTemplateLiteral(expr)) {
              add(expr.text, node, true);
            }
          }
        }
      }
      // toast.success("...") and friends.
      if (ts.isCallExpression(node)) {
        const callee = node.expression.getText(source);
        if (/^(toast|notify|showToast)(\.|$)/.test(callee)) {
          for (const arg of node.arguments) {
            if (ts.isStringLiteral(arg) || ts.isNoSubstitutionTemplateLiteral(arg)) add(arg.text, arg, true);
          }
        }
      }
      ts.forEachChild(node, visit);
    };
    visit(source);
  }
  return found;
}

function sentences(text) {
  // A sentence ends at . ! or ? followed by a space and a capital, or at the end.
  const parts = text.split(/(?<=[.!?])\s+(?=[A-Z0-9"'“(])/).filter((p) => p.trim());
  return parts.length;
}

function jargonIn(text) {
  const hits = [];
  for (const word of JARGON) {
    const pattern = new RegExp(`\\b${word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\b`, word === word.toUpperCase() ? '' : 'i');
    if (pattern.test(text)) hits.push(word);
  }
  return hits;
}

function main() {
  const listOnly = process.argv.includes('--list');
  const allow = fs.existsSync(ALLOW)
    ? JSON.parse(fs.readFileSync(ALLOW, 'utf8'))
    : { entries: [] };
  const allowed = new Map(allow.entries.map((entry) => [entry.text, entry.reason]));

  const problems = [];
  for (const item of visibleStrings()) {
    const reasons = [];
    if (item.padded) reasons.push('the string itself starts with spaces');
    if (item.text.length > MAX_CHARS) {
      reasons.push(`${item.text.length} characters (limit ${MAX_CHARS})`);
    }
    const count = sentences(item.text);
    if (count > 1) reasons.push(`${count} sentences`);
    const jargon = jargonIn(item.text);
    if (jargon.length) reasons.push(`jargon: ${jargon.join(', ')}`);

    if (!reasons.length) continue;
    if (allowed.has(item.text)) continue;
    problems.push({ ...item, reasons });
  }

  if (listOnly) {
    for (const item of visibleStrings()) {
      console.log(`${item.file}:${item.line} ${item.text.length} ${item.text}`);
    }
    return 0;
  }

  if (problems.length) {
    console.error(`copy: ${problems.length} string(s) a person reads are not plain enough\n`);
    for (const problem of problems) {
      console.error(`${problem.file}:${problem.line}: ${problem.reasons.join('; ')}`);
      console.error(`  ${problem.text}\n`);
    }
    console.error(
      'Rewrite it short and plain, or add it to docs/copy-allow.json with the reason the length or word is doing work.',
    );
    return 1;
  }
  console.log('copy: every string a person reads is plain and short');
  return 0;
}

if (import.meta.url === `file://${process.argv[1]}`) {
  process.exit(main());
}
