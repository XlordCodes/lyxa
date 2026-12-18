#!/usr/bin/env node
/**
 * Every control a person can press, and the endpoint behind it.
 *
 * The question this answers is the one a missing logout asked: does the button
 * on the screen do anything? It reads the frontend's own source with the
 * TypeScript parser - not with string matching - and resolves each pressable
 * control to the api.<verb>() call its handler reaches, following a handler
 * named in the same file. Every request in this app goes through the client in
 * lib/api.ts, so a control that never reaches it either does something local or
 * does nothing, and the difference is the point.
 *
 * Three ways this fails the build, because each one is a control nobody can
 * vouch for:
 *
 *   1. a handler the parser could not follow - it is imported from another
 *      module, or the attribute is not an expression this file can resolve;
 *   2. an endpoint the backend does not serve - the frontend calls a URL that
 *      is not in ops/all_routes.txt;
 *   3. a control with no endpoint and no entry in docs/action-inventory-allow.json
 *      saying why it does not need one. Opening a dialog does not need an
 *      endpoint; "Sign out everywhere" that opens a dialog and stops is exactly
 *      the bug this file exists to catch, and nothing but a person can tell the
 *      two apart, so the reason is written down per control.
 *
 *   node scripts/action-inventory.mjs          # write the report, fail on a problem
 *   node scripts/action-inventory.mjs --check   # fail on a problem, write nothing
 */

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const FRONTEND = path.resolve(HERE, '..');
const SRC = path.join(FRONTEND, 'src');
const ROUTES_FILE = path.resolve(FRONTEND, '..', 'crm_backend', 'ops', 'all_routes.txt');
const ALLOW_FILE = path.join(FRONTEND, 'docs', 'action-inventory-allow.json');
const DOC_FILE = path.join(FRONTEND, 'docs', 'action-inventory.md');
const JSON_FILE = path.join(FRONTEND, 'docs', 'action-inventory.json');

const API_VERBS = new Set(['get', 'post', 'patch', 'put', 'delete']);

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

function parse(file) {
  const text = fs.readFileSync(file, 'utf8');
  return ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
}

/** Function-like nodes declared in this file, by name, so a handler can be followed. */
function localFunctions(sf) {
  const found = new Map();
  const visit = (node) => {
    if (ts.isFunctionDeclaration(node) && node.name && node.body) {
      found.set(node.name.text, node.body);
    }
    if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name) && node.initializer) {
      const init = node.initializer;
      if (ts.isArrowFunction(init) || ts.isFunctionExpression(init)) {
        found.set(node.name.text, init.body);
      }
    }
    ts.forEachChild(node, visit);
  };
  visit(sf);
  return found;
}

/** The api.<verb>('path') calls inside one handler body, following one level of local calls. */
function endpointsIn(node, functions, depth = 0) {
  const calls = [];
  const followed = new Set();
  const visit = (child) => {
    if (ts.isCallExpression(child)) {
      const callee = child.expression;
      // api.get(...), api.post(...) and the same through a destructured alias
      if (ts.isPropertyAccessExpression(callee) && ts.isIdentifier(callee.expression)
          && callee.expression.text === 'api' && API_VERBS.has(callee.name.text)) {
        const first = child.arguments[0];
        const raw = first && ts.isStringLiteralLike(first) ? first.text
          : first && ts.isTemplateExpression(first) ? templatePath(first) : null;
        if (raw !== null) calls.push({ verb: callee.name.text.toUpperCase(), path: raw });
      }
      // a local function called by name, followed once
      if (ts.isIdentifier(callee) && functions.has(callee.name) && depth < 2
          && !followed.has(callee.name)) {
        followed.add(callee.name);
        calls.push(...endpointsIn(functions.get(callee.name), functions, depth + 1));
      }
    }
    ts.forEachChild(child, visit);
  };
  visit(node);
  return calls;
}

function templatePath(node) {
  let out = '';
  for (const part of node.templateSpans) {
    out += part.literal.text + '{param}';
  }
  return node.head.text + out;
}

function attr(node, name) {
  for (const property of node.attributes.properties) {
    if (ts.isJsxAttribute(property) && property.name.getText() === name) return property;
  }
  return null;
}

function stringAttr(node, name) {
  const found = attr(node, name);
  if (!found || !found.initializer) return null;
  if (ts.isStringLiteral(found.initializer)) return found.initializer.text;
  if (ts.isJsxExpression(found.initializer) && found.initializer.expression
      && ts.isStringLiteralLike(found.initializer.expression)) {
    return found.initializer.expression.text;
  }
  return null;
}

/** The words on the control: its text, else its aria-label or title. */
function labelOf(node, element) {
  const parts = [];
  if (element && ts.isJsxElement(element)) {
    for (const child of element.children) {
      if (ts.isJsxText(child)) parts.push(child.text.trim());
      else if (ts.isJsxExpression(child)) parts.push('{…}');
    }
  }
  const text = parts.join(' ').replace(/\s+/g, ' ').trim();
  if (text) return text.slice(0, 80);
  return stringAttr(node, 'aria-label') || stringAttr(node, 'title') || null;
}

function handlerOf(node) {
  return attr(node, 'onClick') || attr(node, 'onSubmit') || attr(node, 'onChange');
}

function handlerName(node) {
  if (!node.initializer || !ts.isJsxExpression(node.initializer)) return null;
  const expr = node.initializer.expression;
  if (!expr) return null;
  if (ts.isIdentifier(expr)) return expr.text;
  if (ts.isArrowFunction(expr) || ts.isFunctionExpression(expr)) return 'inline';
  return null;
}

function normalise(path) {
  return path.replace(/\{[^}]*\}/g, '{param}').replace(/\/+$/, '');
}

function matchesRoute(verb, frontendPath, routes) {
  const wanted = normalise('/v1/api' + frontendPath);
  const segments = wanted.split('/');
  for (const line of routes) {
    const [method, routePath] = line.split(' ');
    if (method !== verb) continue;
    const have = normalise(routePath).split('/');
    if (have.length !== segments.length) continue;
    let ok = true;
    for (let i = 0; i < have.length; i += 1) {
      if (have[i] === '{param}' || segments[i] === '{param}') continue;
      if (have[i] !== segments[i]) { ok = false; break; }
    }
    if (ok) return routePath;
  }
  return null;
}

export function build() {
  const routes = fs.readFileSync(ROUTES_FILE, 'utf8')
    .split('\n').filter((line) => line && !line.startsWith('#'));
  const allow = fs.existsSync(ALLOW_FILE)
    ? JSON.parse(fs.readFileSync(ALLOW_FILE, 'utf8'))
    : {};

  const actions = [];
  const problems = [];

  for (const file of sourceFiles(SRC)) {
    const sf = parse(file);
    const functions = localFunctions(sf);
    const rel = path.relative(FRONTEND, file);

    const visit = (node) => {
      if (ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node)) {
        const handler = handlerOf(node);
        const tag = node.tagName.getText();
        if (handler) {
          const name = handlerName(handler);
          const element = ts.isJsxOpeningElement(node) ? node.parent : null;
          const label = labelOf(node, element) || name || tag;
          const record = { file: rel, tag, label, handler: name, endpoints: [], verdict: null, reason: null };

          if (name === null) {
            record.verdict = 'unresolved';
            record.reason = `the ${handler.name.getText()} attribute is not an expression this file can follow`;
          } else if (name === 'inline') {
            const expr = handler.initializer.expression;
            const body = ts.isArrowFunction(expr) || ts.isFunctionExpression(expr) ? expr.body : expr;
            record.endpoints = endpointsIn(body, functions);
            record.verdict = record.endpoints.length ? 'acts' : 'local';
          } else if (functions.has(name)) {
            record.endpoints = endpointsIn(functions.get(name), functions);
            record.verdict = record.endpoints.length ? 'acts' : 'local';
          } else {
            record.verdict = 'unresolved';
            record.reason = `${name} is not defined in this file`;
          }

          if (record.verdict === 'unresolved') {
            problems.push({ ...record, problem: 'unresolved handler' });
          } else if (record.verdict === 'acts') {
            const missing = record.endpoints
              .map((call) => ({ ...call, route: matchesRoute(call.verb, call.path, routes) }))
              .filter((call) => !call.route);
            record.endpoints = record.endpoints.map((call) => ({
              ...call, route: matchesRoute(call.verb, call.path, routes),
            }));
            if (missing.length) {
              record.verdict = 'missing-endpoint';
              problems.push({ ...record, problem: `no route serves ${missing.map((m) => `${m.verb} ${m.path}`).join(', ')}` });
            }
          } else {
            const key = `${rel}|${record.label}`;
            if (!allow[key]) {
              problems.push({ ...record, problem: 'no endpoint and no written reason' });
            } else {
              record.reason = allow[key];
            }
          }
          actions.push(record);
        }
      }
      ts.forEachChild(node, visit);
    };
    visit(sf);
  }

  return { actions, problems };
}

function render({ actions, problems }) {
  const counts = actions.reduce((acc, a) => {
    acc[a.verdict] = (acc[a.verdict] || 0) + 1;
    return acc;
  }, {});
  const lines = [
    '# Action inventory',
    '',
    'Generated by `node scripts/action-inventory.mjs` from the frontend source and',
    '`crm_backend/ops/all_routes.txt`. Do not edit by hand.',
    '',
    `${actions.length} controls: ${Object.entries(counts).map(([k, v]) => `${v} ${k}`).join(', ') || 'none'}.`,
    '',
    '`acts` reaches an endpoint the backend serves, `local` changes only what is on',
    'the screen and carries a written reason in `action-inventory-allow.json`,',
    '`missing-endpoint` calls a URL no route serves, `unresolved` is a handler this',
    'file could not follow.',
    '',
    '| File | Control | Handler | Endpoint | Verdict |',
    '| --- | --- | --- | --- | --- |',
  ];
  for (const action of actions) {
    const endpoint = action.endpoints.length
      ? action.endpoints.map((call) => `${call.verb} ${call.route || call.path}`).join('<br>')
      : '—';
    lines.push(`| ${action.file} | ${action.label.replace(/\|/g, '\\|')} | ${action.handler || '—'} | ${endpoint} | ${action.verdict} |`);
  }
  if (problems.length) {
    lines.push('', '## Problems', '');
    for (const problem of problems) {
      lines.push(`- ${problem.file}: "${problem.label}" - ${problem.problem}`);
    }
  }
  return lines.join('\n') + '\n';
}

const isMain = process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (isMain) {
  const checkOnly = process.argv.includes('--check');
  const result = build();
  if (!checkOnly) {
    fs.mkdirSync(path.dirname(DOC_FILE), { recursive: true });
    fs.writeFileSync(DOC_FILE, render(result));
    fs.writeFileSync(JSON_FILE, JSON.stringify(result, null, 2) + '\n');
  }
  const counts = result.actions.reduce((acc, a) => {
    acc[a.verdict] = (acc[a.verdict] || 0) + 1;
    return acc;
  }, {});
  console.log(`${result.actions.length} controls: ${JSON.stringify(counts)}`);
  for (const problem of result.problems.slice(0, 40)) {
    console.log(`  ${problem.file}: "${problem.label}" - ${problem.problem}`);
  }
  if (result.problems.length > 40) console.log(`  ... and ${result.problems.length - 40} more`);
  process.exit(result.problems.length ? 1 : 0);
}
