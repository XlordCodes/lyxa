/**
 * Every user-facing action in the frontend, found in the code rather than typed
 * into a list, so a button added next month appears without anyone remembering.
 *
 * An action is a JSX element a person can act on: the shared Button, a plain
 * button, a menu item, a form submit, or a row that is clickable. For each one
 * this records where it lives, its label, and the endpoint its handler reaches -
 * following the handler into the function it names, and that function's hook if
 * the call lives in one.
 */
import ts from 'typescript';
import fs from 'fs';
import path from 'path';

import { fileURLToPath } from 'url';

const SRC = fileURLToPath(new URL('../src', import.meta.url));
const ACTIONS = new Set(['Button', 'button', 'DropdownMenuItem', 'Menuitem', 'MenuItem', 'CommandItem']);
const API_RE = /api\.(get|post|put|patch|delete)\(\s*[`'"]([^`'"]+)/g;

const files = [];
const walk = (dir) => {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) { if (!/node_modules|__tests__/.test(p)) walk(p); }
    else if (/\.tsx?$/.test(e.name) && !/\.test\.tsx?$/.test(e.name)) files.push(p);
  }
};
walk(SRC);

const sources = new Map();
for (const f of files) sources.set(f, ts.createSourceFile(f, fs.readFileSync(f, 'utf8'), ts.ScriptTarget.Latest, true, f.endsWith('.tsx') ? ts.ScriptKind.TSX : ts.ScriptKind.TS));

const textOf = (node) => (node ? node.getText(sources.get(node.getSourceFile().fileName)) : '');

/** The visible words of a JSX element, ignoring tags and expressions. */
function labelOf(el) {
  const attrs = el.attributes?.properties || [];
  for (const a of attrs) {
    if (ts.isJsxAttribute(a) && ['aria-label', 'title', 'placeholder'].includes(a.name.getText())) {
      const init = a.initializer;
      if (init && ts.isStringLiteral(init)) return init.text;
    }
  }
  let out = '';
  const walkChildren = (node) => {
    node.forEachChild((c) => {
      if (ts.isJsxText(c)) out += c.text + ' ';
      else if (ts.isJsxExpression(c)) {
        // A literal in braces still reads as its words; anything else is a value.
        const expr = c.expression;
        if (expr && (ts.isStringLiteral(expr) || ts.isNoSubstitutionTemplateLiteral(expr))) out += expr.text + ' ';
        else out += " ";
      } else if (ts.isJsxElement(c) || ts.isJsxSelfClosingElement(c)) {
        // nested markup: take its children's text
        if (ts.isJsxElement(c)) walkChildren(c);
      }
    });
  };
  walkChildren(el);
  return out.replace(/\s+/g, ' ').trim();
}

/** Every api call in a subtree. */
function apiCallsIn(node) {
  const found = [];
  const visit = (n) => {
    const t = n.getText(sources.get(n.getSourceFile().fileName));
    let m;
    API_RE.lastIndex = 0;
    while ((m = API_RE.exec(t))) found.push(`${m[1].toUpperCase()} ${m[2]}`);
    n.forEachChild(visit);
  };
  visit(node);
  return [...new Set(found)];
}

/** The hooks a handler calls, and the api calls inside each hook's file. */
function hooksIn(node) {
  const hooks = new Set();
  const visit = (n) => {
    if (ts.isCallExpression(n) && ts.isIdentifier(n.expression) && /^use[A-Z]/.test(n.expression.text)) hooks.add(n.expression.text);
    n.forEachChild(visit);
  };
  visit(node);
  return [...hooks];
}

/**
 * Every imported name that looks like a hook, and the file it comes from.
 *
 * Resolving the import rather than guessing from the file name matters: the
 * follow-up queue's hooks live in useFollowupQueue.ts and are called
 * useDismissFollowup and useFollowupQueue, so a name-to-filename guess misses
 * half of them.
 */
const hookFiles = new Map();
for (const [f, sf] of sources) {
  const base = path.basename(f).replace(/\.tsx?$/, '');
  if (/^use[A-Z]/.test(base)) hookFiles.set(base, f);
}
const importedFrom = new Map();
for (const [f, sf] of sources) {
  sf.forEachChild((n) => {
    if (!ts.isImportDeclaration(n) || !n.moduleSpecifier || !ts.isStringLiteral(n.moduleSpecifier)) return;
    const spec = n.moduleSpecifier.text;
    let resolved = null;
    if (spec.startsWith('@/')) resolved = path.join(SRC, spec.slice(2));
    else if (spec.startsWith('.')) resolved = path.resolve(path.dirname(f), spec);
    if (!resolved) return;
    const candidates = [`${resolved}.ts`, `${resolved}.tsx`, path.join(resolved, 'index.ts'), path.join(resolved, 'index.tsx')];
    const target = candidates.find((c) => sources.has(c));
    if (!target) return;
    for (const el of n.importClause?.namedBindings?.elements || []) {
      importedFrom.set(el.name.text, target);
    }
  });
}
/** The file that defines this hook, by import first and file name second. */
function hookFileFor(name) {
  if (importedFrom.has(name)) return importedFrom.get(name);
  return hookFiles.get(name) || null;
}

/** identifier -> endpoints, for one file: `const x = useThing()` and functions that call the api. */
function endpointMapFor(sf, file) {
  const map = new Map();
  const visit = (n) => {
    if (ts.isVariableDeclaration(n) && n.name && ts.isIdentifier(n.name) && n.initializer) {
      const name = n.name.text;
      const init = n.initializer;
      let eps = apiCallsIn(init);
      if (ts.isCallExpression(init) && ts.isIdentifier(init.expression) && /^use[A-Z]/.test(init.expression.text)) {
        const hf = hookFileFor(init.expression.text);
        if (hf) eps = [...eps, ...apiCallsIn(sources.get(hf)).map((c) => `${c} (via ${init.expression.text})`)];
      }
      if (eps.length) map.set(name, [...new Set(eps)]);
    }
    if (ts.isFunctionDeclaration(n) && n.name) {
      const eps = apiCallsIn(n);
      if (eps.length) map.set(n.name.text, [...new Set(eps)]);
    }
    // const { logout } = useLogout(): the destructured name is what a handler
    // calls, so it needs its own entry. This is the shape a logout takes, and
    // without it the tool reported a button that reaches nothing and a person
    // had to read the hook by hand to prove it does.
    if (ts.isVariableDeclaration(n) && n.name && ts.isObjectBindingPattern(n.name) && n.initializer) {
      const init = n.initializer;
      if (ts.isCallExpression(init) && ts.isIdentifier(init.expression) && /^use[A-Z]/.test(init.expression.text)) {
        const hf = hookFileFor(init.expression.text);
        if (hf) {
          const eps = apiCallsIn(sources.get(hf)).map((c) => `${c} (via ${init.expression.text})`);
          if (eps.length) {
            for (const el of n.name.elements) {
              const bound = el.name && ts.isIdentifier(el.name) ? el.name.text : null;
              if (bound) map.set(bound, [...new Set([...(map.get(bound) || []), ...eps])]);
            }
          }
        }
      }
    }
    n.forEachChild(visit);
  };
  visit(sf);

  // A handler usually calls a mutation rather than the api: handleUpdateProfile
  // calls updateProfile.mutate(...), and updateProfile is the hook result. One
  // expansion pass links the two, which is most of the difference between
  // resolving fifteen actions and resolving the ones that matter.
  for (let pass = 0; pass < 3; pass += 1) {
    let changed = false;
    for (const [name, eps] of [...map]) {
      const before = eps.length;
      const ids = [...new Set((eps.join(' ').match(/[A-Za-z_$][\w$]*/g) || []))];
      for (const id of ids) {
        const other = map.get(id);
        if (other && id !== name) eps.push(...other);
      }
      const merged = [...new Set(eps)];
      if (merged.length !== before) { map.set(name, merged); changed = true; }
    }
    if (!changed) break;
  }

  // And the function bodies themselves: a named handler that only calls other
  // mapped names.
  const expandBodies = (n) => {
    if ((ts.isFunctionDeclaration(n) || ts.isVariableDeclaration(n)) && n.name?.getText()) {
      const name = n.name.getText();
      const body = n.getText();
      const ids = [...new Set((body.match(/[A-Za-z_$][\w$]*/g) || []))];
      const eps = [...new Set(ids.flatMap((id) => (id === name ? [] : map.get(id) || [])))];
      if (eps.length) map.set(name, [...new Set([...(map.get(name) || []), ...eps])]);
    }
    n.forEachChild(expandBodies);
  };
  expandBodies(sf);
  return map;
}

/**
 * A button inside a trigger opens a sheet, a dialog or a menu. That is a local
 * action however much its label promises: "Create Invoice" is the way in to the
 * form, and the form is what creates the invoice.
 */
function triggerRanges(sf) {
  const ranges = [];
  const visit = (n) => {
    if (ts.isJsxElement(n)) {
      const tag = n.openingElement.tagName.getText();
      if (/(Sheet|Dialog|AlertDialog|DropdownMenu|Popover)Trigger$/.test(tag)) {
        ranges.push([n.getStart(), n.getEnd()]);
      }
    }
    n.forEachChild(visit);
  };
  visit(sf);
  return ranges;
}

const rows = [];
for (const [file, sf] of sources) {
  if (!file.endsWith('.tsx')) continue;
  const endpointMap = endpointMapFor(sf, file);
  const triggers = triggerRanges(sf);
  // A button inside a form is the form's submit; the endpoint lives on the
  // form's onSubmit, not on the button. Keep the enclosing forms in a stack so
  // "Save Changes" and "Invite Employee" resolve to what they actually call.
  const formStack = [];
  const endpointsOfExpression = (expr) => {
    if (!expr) return [];
    const ids = [...new Set((expr.getText().match(/[A-Za-z_$][\w$]*/g) || []))];
    return [...new Set([...apiCallsIn(expr), ...ids.flatMap((id) => endpointMap.get(id) || [])])];
  };
  const visit = (node) => {
    if (ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node)) {
      const tag = node.tagName.getText();
      const attrs = node.attributes.properties;
      const onClick = attrs.find((a) => ts.isJsxAttribute(a) && a.name.getText() === 'onClick');
      const isSubmit = tag === 'form' && attrs.some((a) => ts.isJsxAttribute(a) && a.name.getText() === 'onSubmit');
      const clickableRow = /Row$/.test(tag) && !!onClick;
      if (tag === 'form') {
        const onSubmit = attrs.find((a) => ts.isJsxAttribute(a) && a.name.getText() === 'onSubmit');
        formStack.push(endpointsOfExpression(onSubmit?.initializer));
      }
      if (ACTIONS.has(tag) || isSubmit || clickableRow) {
        const el = ts.isJsxOpeningElement(node) ? node.parent : node;
        const label = labelOf(el) || (isSubmit ? '(form submit)' : '(unlabelled)');
        const handler = onClick?.initializer?.getText() || '';
        let endpoints = [];
        let hooks = [];
        // follow a named handler in the same file
        const nameMatch = handler.match(/^\{\s*([A-Za-z_$][\w$]*)\s*\}$/);
        if (nameMatch) {
          const fnName = nameMatch[1];
          const findFn = (n) => {
            if ((ts.isFunctionDeclaration(n) || ts.isVariableDeclaration(n)) && n.name?.getText() === fnName) return n;
            let r = null;
            n.forEachChild((c) => { if (!r) r = findFn(c); });
            return r;
          };
          const fn = findFn(sf);
          if (fn) { endpoints = apiCallsIn(fn); hooks = hooksIn(fn); }
        }
        if (!endpoints.length && handler) {
          // inline arrow or a call expression: scan the attribute itself
          const expr = onClick?.initializer;
          if (expr) { endpoints = apiCallsIn(expr); hooks = hooksIn(expr); }
        }
        // Anything the handler names - a mutation object, a submit function, a
        // hook result - resolved through the map for this file.
        const identifiers = [...new Set((handler.match(/[A-Za-z_$][\w$]*/g) || []))];
        const viaIdentifiers = identifiers.flatMap((id) => endpointMap.get(id) || []);
        endpoints = [...new Set([...endpoints, ...viaIdentifiers])];
        if (!endpoints.length && !onClick && formStack.length) {
          // Submit button: what the enclosing form does is what this does.
          endpoints = formStack[formStack.length - 1];
        }

        const fromHooks = hooks.flatMap((h) => {
          const hf = hookFileFor(h);
          if (!hf) return [];
          return apiCallsIn(sources.get(hf)).map((c) => `${c} (via ${h})`);
        });
        rows.push({
          opens_a_dialog: triggers.some(([a, b]) => node.getStart() >= a && node.getEnd() <= b),
          file: path.relative(SRC, file),
          tag,
          label: label.slice(0, 80),
          handler: handler.replace(/\s+/g, ' ').slice(0, 90),
          endpoints: [...new Set([...endpoints, ...fromHooks])],
        });
      }
    }
    node.forEachChild(visit);
    if (ts.isJsxElement(node) && node.openingElement.tagName.getText() === 'form') formStack.pop();
  };
  visit(sf);
}

// A label that promises the server something. When one of these has no
// endpoint behind it, that is the class this inventory exists for: a button
// whose label says the world changed and whose handler says it did not.
const PROMISES_SERVER = /\b(save|delete|remove|send|invite|revoke|disconnect|issue|void|export|import|log ?out|sign ?out|archive|dismiss|assign|create|add|update|change|reset|pay|record|upload|generate|confirm|cancel subscription|opt|subscribe|mark)\b/i;
// A handler that only sets component state opens a form or clears a selection.
// It is not pretending to reach the server, so it belongs with the local rows.
const ONLY_SETSTATE = /^\{?\s*(?:async\s*)?\(?[^)]*\)?\s*=>?\s*\{?[\s\S]*?\bset[A-Z][A-Za-z0-9]*\(/;
for (const r of rows) {
  r.opens_a_form = ONLY_SETSTATE.test(r.handler) && !r.endpoints.length;
  r.promises_server = PROMISES_SERVER.test(r.label);
  r.verdict = r.endpoints.length
    ? 'has endpoint'
    : r.opens_a_dialog || r.opens_a_form
      ? 'opens a dialog'
      : r.promises_server
        ? 'NO ENDPOINT'
        : 'local';
}
fs.writeFileSync(fileURLToPath(new URL('./actions.json', import.meta.url)), JSON.stringify(rows, null, 1));
const counts = {};
for (const r of rows) counts[r.verdict] = (counts[r.verdict] || 0) + 1;
console.log('verdicts:', JSON.stringify(counts));
console.log('NO ENDPOINT rows:');
for (const r of rows.filter((r) => r.verdict === 'NO ENDPOINT')) console.log('  ', r.file, '|', r.label, '|', r.handler.slice(0, 50));
console.log('rows:', rows.length);
const withEndpoint = rows.filter((r) => r.endpoints.length);
console.log('with an endpoint:', withEndpoint.length);
console.log('without:', rows.length - withEndpoint.length);
const labels = {};
for (const r of rows) labels[r.label] = (labels[r.label] || 0) + 1;
console.log('sample:', rows.slice(0, 12).map((r) => `${r.label} -> ${r.endpoints.join(', ') || 'none'}`).join(' | '));
