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
 * A string with a value spliced into it is measured at its rendered width, not
 * its source width. `To {to}: ...` is nine characters of source and a hundred on
 * a phone, and measuring the literal alone is how a 98-character line passed a
 * 90-character limit. Each interpolation counts as INTERPOLATION_CHARS - a phone
 * number in international form is 13, so 16 leaves room for a customer or
 * business name - and a string with two values in it pays the allowance twice.
 * In a report an interpolated value shows as `{…}`, which is also how an
 * allowlist entry for such a string is written.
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

/**
 * The width an interpolation is measured at.
 *
 * 16 characters: a phone number in international form (+919876543210) is 13, so
 * this leaves room for a customer or business name without letting a real value
 * slip under the limit. The number is a stand-in for what renders, not a guess
 * about any one screen - if a screen interpolates something longer than a name,
 * it needs a shorter literal.
 */
export const INTERPOLATION_CHARS = 16;
const VALUE = 'x'.repeat(INTERPOLATION_CHARS);
const VALUE_IN_REPORT = '{…}';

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

/**
 * Words that are the code's name for a state, and only wrong when they are the
 * whole string.
 *
 * "Create Invoice" is a verb and a person reads it fine; a table cell that says
 * "create" is the database talking. A flat word list cannot tell those apart, so
 * these are checked only when the string is exactly the word.
 *
 * Worth knowing what this cannot do: the import table's Outcome column was
 * `{row.action}`, a value from the API, so no reading of the source would have
 * caught it - the check only sees literals. The label map and the screen test
 * are what hold that screen.
 */
export const STATUS_WORDS = ['create', 'duplicate', 'invalid'];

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

/**
 * What an expression renders, with a value standing in for anything computed.
 *
 * The value's width is INTERPOLATION_CHARS, so a sentence that is short in
 * source and long on a phone is measured as the person sees it.
 */
function renderedExpression(expr) {
  if (!expr) return null;
  if (ts.isStringLiteral(expr) || ts.isNoSubstitutionTemplateLiteral(expr)) {
    return { display: expr.text, measured: expr.text, interpolated: false };
  }
  if (ts.isNumericLiteral(expr)) {
    return { display: expr.text, measured: expr.text, interpolated: false };
  }
  if (ts.isTemplateExpression(expr)) {
    let display = expr.head.text;
    let measured = expr.head.text;
    for (const span of expr.templateSpans) {
      display += VALUE_IN_REPORT + span.literal.text;
      measured += VALUE + span.literal.text;
    }
    return { display, measured, interpolated: true };
  }
  if (ts.isBinaryExpression(expr) && expr.operatorToken.kind === ts.SyntaxKind.PlusToken) {
    const left = renderedExpression(expr.left);
    const right = renderedExpression(expr.right);
    if (!left || !right) {
      return { display: VALUE_IN_REPORT, measured: VALUE, interpolated: true };
    }
    return {
      display: left.display + right.display,
      measured: left.measured + right.measured,
      interpolated: left.interpolated || right.interpolated,
    };
  }
  // A name, a call, a member: something renders, and we cannot see how wide it is.
  return { display: VALUE_IN_REPORT, measured: VALUE, interpolated: true };
}

/**
 * The runs of text an element renders, values counted at their width.
 *
 * A run is text and values until an element interrupts it: `<p>Sent to {name}
 * <b>today</b></p>` is two runs, and a page full of controls is many. Measuring
 * an element's whole subtree instead would score a whole screen as one label,
 * which is how the first version of this fix produced a 555-character "string"
 * made of a page's buttons.
 */
function textRuns(node) {
  const runs = [];
  let current = null;
  const flush = () => {
    if (current) runs.push(current);
    current = null;
  };
  for (const kid of node.children ?? []) {
    if (ts.isJsxText(kid)) {
      current = current ?? { display: '', measured: '', interpolated: false, nodes: [] };
      current.display += kid.text;
      current.measured += kid.text;
      current.nodes.push(kid);
      continue;
    }
    if (ts.isJsxExpression(kid)) {
      const part = renderedExpression(kid.expression);
      if (!part) continue;
      current = current ?? { display: '', measured: '', interpolated: false, nodes: [] };
      current.display += part.display;
      current.measured += part.measured;
      current.interpolated = current.interpolated || part.interpolated;
      continue;
    }
    flush();
  }
  flush();
  return runs;
}

/**
 * The strings a person can read in one file, with where they came from.
 *
 * `length` is what the person sees, so a sentence with a value spliced into it
 * is measured with the value at INTERPOLATION_CHARS rather than as the short
 * literal the source shows.
 */
export function stringsInSource(sourceText, rel, fileName = 'source.tsx') {
  const source = ts.createSourceFile(
    fileName,
    sourceText,
    ts.ScriptTarget.Latest,
    true,
    fileName.endsWith('.tsx') ? ts.ScriptKind.TSX : ts.ScriptKind.TS,
  );
  const found = [];
  const counted = new Set();

  const add = (display, measured, node, isLiteral = false, raw = null) => {
    const value = String(display).replace(/\s+/g, ' ').trim();
    if (value.length < 3) return;
    const width = String(measured).replace(/\s+/g, ' ').trim().length;
    const { line } = source.getLineAndCharacterOfPosition(node.getStart(source));
    // A quoted string that begins with spaces carries the line's indentation
    // inside itself. It renders correctly because HTML collapses whitespace,
    // which is why eight of them shipped before anyone saw one in the source.
    // One leading space is deliberate in JSX (a separator between words);
    // two or more is indentation that ended up inside the string.
    const padded = isLiteral && /^ {2,}/.test(raw ?? display);
    found.push({ file: rel, line: line + 1, text: value, length: width, padded });
  };

  const addRendered = (part, node) => {
    if (!part) return;
    if (!part.interpolated) {
      add(part.display, part.measured, node);
      return;
    }
    add(part.display, part.measured, node);
  };

  const visit = (node) => {
    // An element with a value spliced into its text is measured as a whole: the
    // literal pieces alone are how a long line passed.
    if (ts.isJsxElement(node) || ts.isJsxFragment(node)) {
      for (const run of textRuns(node)) {
        if (!run.interpolated) continue;
        // A run of values with no words is a row of cells, not a sentence.
        if (!/[a-z]/i.test(run.display.split(VALUE_IN_REPORT).join(''))) continue;
        add(run.display, run.measured, node);
        for (const text of run.nodes) counted.add(text);
      }
    }
    // Text sitting between tags.
    if (ts.isJsxText(node) && !counted.has(node)) {
      add(node.text, node.text, node);
    }
    // A string in an attribute a person reads.
    if (ts.isJsxAttribute(node) && node.initializer) {
      const name = node.name.getText(source);
      if (VISIBLE_ATTRS.has(name)) {
        if (ts.isStringLiteral(node.initializer)) add(node.initializer.text, node.initializer.text, node, true);
        else if (ts.isJsxExpression(node.initializer) && node.initializer.expression) {
          const part = renderedExpression(node.initializer.expression);
          if (part) addRendered(part, node);
        }
      }
    }
    // toast.success("...") and friends.
    if (ts.isCallExpression(node)) {
      const callee = node.expression.getText(source);
      if (/^(toast|notify|showToast)(\.|$)/.test(callee)) {
        for (const arg of node.arguments) {
          const part = renderedExpression(arg);
          if (part) addRendered(part, arg);
        }
      }
    }
    ts.forEachChild(node, visit);
  };
  visit(source);
  return found;
}

/** The strings a person can read, with where they came from. */
export function visibleStrings() {
  const found = [];
  for (const file of filesUnder(SRC)) {
    const rel = path.relative(ROOT, file);
    found.push(...stringsInSource(fs.readFileSync(file, 'utf8'), rel, file));
  }
  return found;
}

function sentences(text) {
  // A sentence ends at . ! or ? followed by a space and a capital, or at the end.
  const parts = text.split(/(?<=[.!?])\s+(?=[A-Z0-9"'“(])/).filter((p) => p.trim());
  return parts.length;
}

/**
 * The status word a string is, or null.
 *
 * Only a whole string counts: "Create Invoice" is a verb, "create" is a value
 * that escaped from the database onto a screen.
 */
export function statusWordIn(text) {
  const whole = String(text).trim().toLowerCase();
  return STATUS_WORDS.find((word) => whole === word) ?? null;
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
    if (item.length > MAX_CHARS) {
      reasons.push(`${item.length} characters (limit ${MAX_CHARS})`);
    }
    const count = sentences(item.text);
    if (count > 1) reasons.push(`${count} sentences`);
    const jargon = jargonIn(item.text);
    if (jargon.length) reasons.push(`jargon: ${jargon.join(', ')}`);
    const status = statusWordIn(item.text);
    if (status) reasons.push(`the code's word for a state, shown as a label: ${status}`);

    if (!reasons.length) continue;
    if (allowed.has(item.text)) continue;
    problems.push({ ...item, reasons });
  }

  if (listOnly) {
    for (const item of visibleStrings()) {
      console.log(`${item.file}:${item.line} ${item.length} ${item.text}`);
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
