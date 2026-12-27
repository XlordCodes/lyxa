#!/usr/bin/env node
/**
 * Every request body the frontend builds, and the shape it has.
 *
 * The gap this fills: the route inventory proves a control reaches an endpoint
 * that exists, but nothing compares the body it sends with what the endpoint
 * accepts. Both suites are happy with a mock on their own side, so renaming a
 * field keeps them green and 422s in production.
 *
 * The backend's OpenAPI schema is the source of truth for what a route accepts.
 * This script's job is the other half: read the frontend's own source with the
 * TypeScript parser and write down, for every api.<verb>() call, the method, the
 * path and the keys of the object literal it sends.
 *
 * Three kinds of body, and the difference matters:
 *   literal     an object literal: its keys can be checked against the schema;
 *   incomplete  a literal with a spread: the keys it names can be checked, but
 *               there may be more, so it is counted rather than trusted;
 *   non-literal a variable or a call: nothing can be checked, and that is the
 *               number that decides whether generated types are worth building.
 *
 *   node scripts/api-payloads.mjs           # write docs/api-payloads.json
 *   node scripts/api-payloads.mjs --check   # fail if the file is out of date
 */

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const FRONTEND = path.resolve(HERE, '..');
const SRC = path.join(FRONTEND, 'src');
const OUT = path.join(FRONTEND, 'docs', 'api-payloads.json');

const API_VERBS = new Set(['get', 'post', 'patch', 'put', 'delete']);
const WITH_BODY = new Set(['post', 'patch', 'put']);

function sourceFiles(dir) {
  const out = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      if (entry.name === 'node_modules' || entry.name === '__snapshots__') continue;
      out.push(...sourceFiles(full));
      continue;
    }
    if (!/\.(ts|tsx)$/.test(entry.name)) continue;
    if (/\.test\.(ts|tsx)$/.test(entry.name)) continue;
    out.push(full);
  }
  return out.sort();
}

/** The path a call sends, with each interpolation written as {name}. */
function pathOf(node) {
  if (!node) return null;
  if (ts.isStringLiteralLike(node)) return node.text;
  if (ts.isTemplateExpression(node)) {
    let out = node.head.text;
    for (const span of node.templateSpans) {
      out += `{${span.expression.getText().replace(/[^A-Za-z0-9_]/g, '')}}` + span.literal.text;
    }
    return out;
  }
  return null;
}

/** The keys of an object literal, and whether a spread means there may be more. */
function keysOf(node) {
  if (!node || !ts.isObjectLiteralExpression(node)) return null;
  const keys = [];
  let incomplete = false;
  for (const prop of node.properties) {
    if (ts.isPropertyAssignment(prop) || ts.isShorthandPropertyAssignment(prop)) {
      const name = prop.name;
      if (name && (ts.isIdentifier(name) || ts.isStringLiteralLike(name))) keys.push(name.text);
      else incomplete = true;
    } else if (ts.isSpreadAssignment(prop)) {
      incomplete = true;
    } else if (ts.isMethodDeclaration(prop) && prop.name && ts.isIdentifier(prop.name)) {
      keys.push(prop.name.text);
    } else {
      incomplete = true;
    }
  }
  return { keys, incomplete };
}

const calls = [];
for (const file of sourceFiles(SRC)) {
  const text = fs.readFileSync(file, 'utf8');
  const sf = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const visit = (node) => {
    if (ts.isCallExpression(node)) {
      const callee = node.expression;
      if (ts.isPropertyAccessExpression(callee) && ts.isIdentifier(callee.expression)
          && callee.expression.text === 'api' && API_VERBS.has(callee.name.text)) {
        const verb = callee.name.text;
        const callPath = pathOf(node.arguments[0]);
        if (callPath !== null) {
          const bodyNode = WITH_BODY.has(verb) ? node.arguments[1] : null;
          const shape = keysOf(bodyNode);
          const line = sf.getLineAndCharacterOfPosition(node.getStart()).line + 1;
          calls.push({
            file: path.relative(FRONTEND, file),
            line,
            method: verb.toUpperCase(),
            path: callPath,
            kind: shape === null ? (bodyNode ? 'non-literal' : 'none') : (shape.incomplete ? 'incomplete' : 'literal'),
            keys: shape ? shape.keys : [],
          });
        }
      }
    }
    ts.forEachChild(node, visit);
  };
  visit(sf);
}

const summary = {
  calls: calls.length,
  literal: calls.filter((c) => c.kind === 'literal').length,
  incomplete: calls.filter((c) => c.kind === 'incomplete').length,
  non_literal: calls.filter((c) => c.kind === 'non-literal').length,
  with_body: calls.filter((c) => c.kind !== 'none').length,
};

const payload = { summary, calls };
const rendered = JSON.stringify(payload, null, 2) + '\n';

if (process.argv.includes('--check')) {
  const current = fs.existsSync(OUT) ? fs.readFileSync(OUT, 'utf8') : '';
  if (current !== rendered) {
    console.error('docs/api-payloads.json is stale: run node scripts/api-payloads.mjs');
    process.exit(1);
  }
  console.log(`api payloads: ${summary.calls} calls, ${summary.literal} literal bodies, ${summary.non_literal} not literal`);
} else {
  fs.writeFileSync(OUT, rendered);
  console.log(`api payloads: ${summary.calls} calls, ${summary.with_body} with a body - ${summary.literal} literal, ${summary.incomplete} with a spread, ${summary.non_literal} not literal`);
}
