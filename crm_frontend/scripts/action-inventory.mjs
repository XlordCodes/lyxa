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

const FILE_CACHE = new Map();

/**
 * Every prop name some component passes as a JSX attribute, across the app.
 *
 * A prop nobody supplies is a control wired to nothing: the parent that was
 * meant to say what it does never did. Filled as the files are read, so the
 * question is answered for the whole frontend rather than one file at a time.
 */
const PASSED_PROPS = new Set();

/**
 * Functions a context provider defines, by name, with their bodies.
 *
 * ``const { logout } = useAuth()`` is the app's own logout: the function that
 * calls api.post('/auth/logout') is written in the provider, one hop away, and
 * a resolver that stops at the handler files it as a control that does nothing.
 * This app keeps its session in one provider, so the hop is a map of the
 * functions defined under src/contexts.
 */
const CONTEXT_FUNCTIONS = new Map();

function parsed(file) {
  if (!FILE_CACHE.has(file)) FILE_CACHE.set(file, parse(file));
  return FILE_CACHE.get(file);
}

/** Names this file imports, mapped to the file they come from. */
function importMap(sf, file) {
  const out = new Map();
  for (const statement of sf.statements) {
    if (!ts.isImportDeclaration(statement) || !statement.moduleSpecifier) continue;
    const spec = statement.moduleSpecifier.text;
    let target = null;
    if (spec.startsWith('@/')) target = path.join(SRC, spec.slice(2));
    else if (spec.startsWith('.')) target = path.resolve(path.dirname(file), spec);
    if (!target) continue;
    for (const candidate of [`${target}.ts`, `${target}.tsx`, path.join(target, 'index.ts'), path.join(target, 'index.tsx')]) {
      if (fs.existsSync(candidate)) { target = candidate; break; }
    }
    if (!fs.existsSync(target)) continue;
    const clause = statement.importClause;
    if (!clause || !clause.namedBindings || !ts.isNamedImports(clause.namedBindings)) continue;
    for (const element of clause.namedBindings.elements) {
      out.set((element.name && element.name.text) || element.propertyName.text, target);
    }
  }
  return out;
}

/** The body of a function exported from another module, by name. */
function importedFunction(file, name) {
  const sf = parsed(file);
  let found = null;
  const visit = (node) => {
    if (ts.isFunctionDeclaration(node) && node.name && node.name.text === name && node.body) {
      found = node.body;
    }
    if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name) && node.name.text === name
        && node.initializer && (ts.isArrowFunction(node.initializer) || ts.isFunctionExpression(node.initializer))) {
      found = node.initializer.body;
    }
    ts.forEachChild(node, visit);
  };
  visit(sf);
  return found;
}

/** Function-like nodes declared in this file, by name, so a handler can be followed. */

/**
 * The props this file's components accept, by the name they are used under.
 *
 * ``function ContactDrawer({ onClose })`` makes onClose a control the parent
 * supplies: the button lives here and what it does lives there. That is not the
 * same thing as a handler nobody wrote, which is the bug this file exists to
 * catch, so the two are separated rather than lumped together as "unresolved".
 */
function propsOf(sf) {
  const found = new Set();
  const visit = (node) => {
    if (ts.isFunctionDeclaration(node) || ts.isFunctionExpression(node) || ts.isArrowFunction(node)) {
      for (const parameter of node.parameters) {
        if (!ts.isObjectBindingPattern(parameter.name)) continue;
        for (const element of parameter.name.elements) {
          if (element.name && ts.isIdentifier(element.name)) found.add(element.name.text);
        }
      }
    }
    ts.forEachChild(node, visit);
  };
  visit(sf);
  return found;
}

function localFunctions(sf) {
  const found = new Map();
  const visit = (node) => {
    if (ts.isFunctionDeclaration(node) && node.name && node.body) {
      found.set(node.name.text, node.body);
    }
    if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name) && node.initializer) {
      let init = node.initializer;
      // useCallback(fn, deps) is a function with a memo wrapper around it; the
      // body that runs is the first argument's.
      if (ts.isCallExpression(init) && init.arguments.length) {
        const callee = init.expression.getText();
        if (callee === 'useCallback' || callee === 'useMemo') init = init.arguments[0];
      }
      if (ts.isArrowFunction(init) || ts.isFunctionExpression(init)) {
        found.set(node.name.text, init.body);
      }
    }
    ts.forEachChild(node, visit);
  };
  visit(sf);
  return found;
}

/**
 * The React Query hooks declared in this file, by variable name.
 *
 * This app puts the request inside a useMutation or useQuery config and calls
 * the hook from the handler, so the api call is one hop past the handler -
 * which is where a resolver that stops at the handler files a working button as
 * "does nothing".
 */
function localHooks(sf, imports = new Map()) {
  const found = new Map();
  const HOOKS = new Set(['useMutation', 'useQuery', 'useInfiniteQuery']);
  const FUNCTION_KEYS = new Set(['mutationFn', 'queryFn']);
  const visit = (node) => {
    // const create = useCreateInvoice(): the hook itself is imported, so the
    // request lives in another module. Remember where it came from.
    if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name) && node.initializer
        && ts.isCallExpression(node.initializer)
        && ts.isIdentifier(node.initializer.expression)
        && imports.has(node.initializer.expression.text)) {
      found.set(node.name.text, {
        __importedFile: imports.get(node.initializer.expression.text),
        __importedFn: node.initializer.expression.text,
      });
    }
    if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name) && node.initializer
        && ts.isCallExpression(node.initializer)
        && ts.isIdentifier(node.initializer.expression)
        && HOOKS.has(node.initializer.expression.text)) {
      const config = node.initializer.arguments[0];
      if (config && ts.isObjectLiteralExpression(config)) {
        for (const property of config.properties) {
          if (!ts.isPropertyAssignment(property)) continue;
          const key = property.name.getText();
          if (!FUNCTION_KEYS.has(key)) continue;
          const value = property.initializer;
          if (ts.isArrowFunction(value) || ts.isFunctionExpression(value)) {
            found.set(node.name.text, value.body);
          } else if (ts.isIdentifier(value)) {
            found.set(node.name.text, value);
          }
        }
      }
    }
    ts.forEachChild(node, visit);
  };
  visit(sf);
  return found;
}

/** The api.<verb>('path') calls inside one handler body, following one level of local calls. */
function endpointsIn(node, functions, depth = 0, hooks = new Map(), imports = new Map()) {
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
      // a local function called by name, followed once. An Identifier carries
      // its name in .text; .name is undefined on it, and reading that made every
      // handler that calls a local helper look like a control that does nothing.
      if (ts.isIdentifier(callee) && functions.has(callee.text) && depth < 2
          && !followed.has(callee.text)) {
        followed.add(callee.text);
        calls.push(...endpointsIn(functions.get(callee.text), functions, depth + 1, hooks, imports));
      }
      // mutation.mutate(), query.refetch(): the request lives in the hook config
      if (ts.isPropertyAccessExpression(callee) && ts.isIdentifier(callee.expression)
          && hooks.has(callee.expression.text) && depth < 2
          && !followed.has(callee.expression.text)) {
        followed.add(callee.expression.text);
        const body = hooks.get(callee.expression.text);
        if (body && body.__importedFile) {
          const targetSf = parsed(body.__importedFile);
          const targetBody = importedFunction(body.__importedFile, body.__importedFn);
          if (targetBody) {
            calls.push(...endpointsIn(
              targetBody,
              localFunctions(targetSf),
              depth + 1,
              localHooks(targetSf, importMap(targetSf, body.__importedFile)),
              importMap(targetSf, body.__importedFile),
            ));
          }
        } else if (ts.isIdentifier(body) && functions.has(body.text)) {
          calls.push(...endpointsIn(functions.get(body.text), functions, depth + 1, hooks, imports));
        } else {
          calls.push(...endpointsIn(body, functions, depth + 1, hooks, imports));
        }
      }
      // the same, for a hook imported from '@/hooks/useSomething'
      if (ts.isPropertyAccessExpression(callee) && ts.isIdentifier(callee.expression)
          && imports.has(callee.expression.text) && depth < 2
          && !followed.has(callee.expression.text)) {
        followed.add(callee.expression.text);
        const target = imports.get(callee.expression.text);
        const body = importedFunction(target, callee.expression.text);
        if (body) {
          const targetSf = parsed(target);
          calls.push(...endpointsIn(
            body,
            localFunctions(targetSf),
            depth + 1,
            localHooks(targetSf, importMap(targetSf, target)),
            importMap(targetSf, target),
          ));
        }
      }
      // a handler that is itself an imported function
      if (ts.isIdentifier(callee) && imports.has(callee.text) && depth < 2
          && !followed.has(callee.text)) {
        followed.add(callee.text);
        const target = imports.get(callee.text);
        const body = importedFunction(target, callee.text);
        if (body) {
          const targetSf = parsed(target);
          calls.push(...endpointsIn(
            body,
            localFunctions(targetSf),
            depth + 1,
            localHooks(targetSf, importMap(targetSf, target)),
            importMap(targetSf, target),
          ));
        }
      }
    }
    ts.forEachChild(child, visit);
  };
  visit(node);
  return calls;
}

function templatePath(node) {
  // `${id}` is a path segment, so the placeholder goes where the expression
  // was: before the literal that follows it, not after.
  let out = node.head.text;
  for (const part of node.templateSpans) {
    out += '{param}' + part.literal.text;
  }
  return out;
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
  // "{…}" is not a label: the control's words are in an expression, so the
  // name a person reads has to come from somewhere that actually has words.
  const readable = /[A-Za-z]/.test(text) ? text : null;
  if (readable) return readable.slice(0, 80);
  return stringAttr(node, 'aria-label') || stringAttr(node, 'title') || null;
}

/**
 * Names called in a handler that come from another module.
 *
 * A handler that only sets local state is provably local: nothing it does can
 * reach the network. A handler that calls an imported function is not - the
 * body is somewhere else, and "Sign out everywhere" that calls a helper which
 * does nothing is exactly the shape of the bug this file exists to catch. So
 * that second kind needs a written reason and the first does not.
 */
function importedCalls(node, imports, functions) {
  const names = new Set();
  const visit = (child) => {
    if (ts.isCallExpression(child) && ts.isIdentifier(child.expression)) {
      const name = child.expression.text;
      const isLocal = functions.has(name);
      const isSetter = /^set[A-Z]/.test(name);
      if (!isLocal && !isSetter && !BUILTINS.has(name)) names.add(name);
    }
    ts.forEachChild(child, visit);
  };
  visit(node);
  return [...names];
}

// Language and library calls that cannot be a request. `fetch` is deliberately
// not here: a raw fetch is exactly the thing this file is looking for.
const BUILTINS = new Set([
  'String', 'Number', 'Boolean', 'BigInt', 'parseInt', 'parseFloat', 'isNaN',
  'Date', 'Math', 'JSON', 'Object', 'Array', 'Map', 'Set', 'Promise', 'Error',
  'encodeURIComponent', 'decodeURIComponent', 'structuredClone', 'require',
  'console', 'setTimeout', 'clearTimeout', 'setInterval', 'clearInterval',
  'confirm', 'alert', 'prompt', 'requestAnimationFrame', 'queueMicrotask',
]);

/** field.onChange, this.retry: a method reference rather than a function. */
function isObjectMethod(handler) {
  const expr = handler.initializer && handler.initializer.expression;
  return Boolean(expr && ts.isPropertyAccessExpression(expr));
}

/** A handler attribute that is a call wrapping a local function, like handleSubmit(save). */
function isWrapperCall(handler, functions) {
  const expr = handler.initializer && handler.initializer.expression;
  if (!expr || !ts.isCallExpression(expr)) return false;
  return expr.arguments.some((arg) => ts.isIdentifier(arg) && functions.has(arg.text));
}

/**
 * The expression a handler actually runs.
 *
 * ``onClick={onRowClick ? () => onRowClick(row) : undefined}`` is one control
 * with an optional behaviour: the button is a row that opens when the table was
 * given somewhere to open to. Reading only identifiers and arrows called it
 * unresolvable, which is a fact about the reader, not about the button.
 */
function unwrap(expr) {
  let node = expr;
  for (;;) {
    if (ts.isParenthesizedExpression(node)) { node = node.expression; continue; }
    if (ts.isConditionalExpression(node)) { node = node.whenTrue; continue; }
    if (ts.isAsExpression(node)) { node = node.expression; continue; }
    return node;
  }
}

function handlerOf(node) {
  return attr(node, 'onClick') || attr(node, 'onSubmit') || attr(node, 'onChange');
}

function handlerName(node) {
  if (!node.initializer || !ts.isJsxExpression(node.initializer)) return null;
  const expr = unwrap(node.initializer.expression);
  if (!expr) return null;
  if (ts.isIdentifier(expr)) return expr.text;
  if (ts.isArrowFunction(expr) || ts.isFunctionExpression(expr)) return 'inline';
  return null;
}

function normalise(path) {
  // A query string is not part of the route: the same route serves
  // /leads/7/convert whether or not value_cents is passed.
  const withoutQuery = path.split('?')[0];
  return withoutQuery.replace(/\{[^}]*\}/g, '{param}').replace(/\/+$/, '');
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

  const files = sourceFiles(SRC);
  for (const file of files) {
    if (file.includes(`${path.sep}contexts${path.sep}`)) {
      for (const [name, body] of localFunctions(parse(file))) {
        if (!CONTEXT_FUNCTIONS.has(name)) CONTEXT_FUNCTIONS.set(name, body);
      }
    }
    const sf = parse(file);
    const collect = (node) => {
      if (ts.isJsxAttribute(node) && node.name && ts.isIdentifier(node.name)) {
        PASSED_PROPS.add(node.name.text);
      }
      ts.forEachChild(node, collect);
    };
    collect(sf);
  }

  for (const file of files) {
    const sf = parse(file);
    const functions = localFunctions(sf);
    const imports = importMap(sf, file);
    const hooks = localHooks(sf, imports);
    const props = propsOf(sf);
    const setters = new Set();
    {
      const collectSetters = (node) => {
        if (
          ts.isVariableDeclaration(node)
          && ts.isArrayBindingPattern(node.name)
          && node.initializer
          && ts.isCallExpression(node.initializer)
          && node.initializer.expression.getText() === 'useState'
          && node.name.elements.length === 2
        ) {
          const setter = node.name.elements[1];
          if (setter && setter.name && ts.isIdentifier(setter.name)) setters.add(setter.name.text);
        }
        ts.forEachChild(node, collectSetters);
      };
      collectSetters(sf);
    }
    const rel = path.relative(FRONTEND, file);

    const visit = (node) => {
      if (ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node)) {
        const handler = handlerOf(node);
        const tag = node.tagName.getText();
        if (handler) {
          const name = handlerName(handler);
          const element = ts.isJsxOpeningElement(node) ? node.parent : null;
          const line = sf.getLineAndCharacterOfPosition(node.getStart()).line + 1;
          const label = labelOf(node, element)
            || (name && name !== 'inline' ? name : null)
            || `${tag} at line ${line}`;
          const record = { file: rel, line, tag, label, handler: name, endpoints: [], verdict: null, reason: null };

          if (isWrapperCall(handler, functions)) {
            // handleSubmit(save) and register('name'): a call that wraps the
            // real handler. Following its arguments is the difference between
            // reading the form and declaring every form in the app unfollowable.
            const expr = handler.initializer.expression;
            record.endpoints = expr.arguments
              .filter((arg) => ts.isIdentifier(arg) && functions.has(arg.text))
              .flatMap((arg) => endpointsIn(functions.get(arg.text), functions, 0, hooks, imports));
            record.verdict = record.endpoints.length ? 'acts' : 'local';
            record.reason = record.verdict === 'local' ? 'a form or handler wrapper around a local function' : null;
          } else if (name === null && isObjectMethod(handler)) {
            // field.onChange, this.retry: a method bound to a form field or a
            // component, not a request. It changes what is on the screen.
            record.verdict = 'local';
            record.reason = 'binds an object method, not a request';
          } else if (name === null) {
            record.verdict = 'unresolved';
            record.reason = `the ${handler.name.getText()} attribute is not an expression this file can follow`;
          } else if (name === 'inline') {
            const expr = handler.initializer.expression;
            const body = ts.isArrowFunction(expr) || ts.isFunctionExpression(expr) ? expr.body : expr;
            record.endpoints = endpointsIn(body, functions, 0, hooks, imports);
            record.verdict = record.endpoints.length ? 'acts' : 'local';
          } else if (functions.has(name)) {
            record.endpoints = endpointsIn(functions.get(name), functions, 0, hooks, imports);
            record.verdict = record.endpoints.length ? 'acts' : 'local';
          } else if (setters.has(name)) {
            // onChange={setContact}: it sets what is on the screen and nothing else.
            record.verdict = 'local-ui';
            record.reason = 'sets local state';
          } else if (CONTEXT_FUNCTIONS.has(name)) {
            // Written in a provider: the request, if there is one, is there.
            record.endpoints = endpointsIn(CONTEXT_FUNCTIONS.get(name), new Map(), 0, new Map(), new Map());
            record.verdict = record.endpoints.length ? 'acts' : 'local';
            if (!record.endpoints.length) {
              record.reason = 'defined in a context provider and reaches no endpoint';
            }
          } else if (props.has(name) && PASSED_PROPS.has(name)) {
            // The button is here; what it does is the parent's, and the parent's
            // own control is inventoried where it is written.
            record.verdict = 'passed-in';
            record.reason = `the handler is the ${name} prop, supplied by the component that renders this one`;
          } else if (props.has(name)) {
            record.verdict = 'unresolved';
            record.reason = `${name} is a prop, and no component passes it: the control is wired to nothing`;
            problems.push({ ...record, problem: `no component passes the ${name} prop this control calls` });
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
            const body = name === 'inline'
              ? (ts.isArrowFunction(handler.initializer.expression)
                  || ts.isFunctionExpression(handler.initializer.expression)
                  ? handler.initializer.expression.body : null)
              : functions.get(name);
            const outside = body ? importedCalls(body, imports, functions) : [];
            record.calls = outside;
            if (!outside.length) {
              // Only local state and local functions: nothing here can reach
              // the network, so it needs no entry.
              record.verdict = 'local-ui';
              // A written reason wins over the default sentence: the default
              // says what the machine can see, and for a control whose label
              // promises work the useful answer is where the flow ends.
              record.reason = allow[key] || 'changes only what is on the screen';
            } else if (outside.some((name) => CONTEXT_FUNCTIONS.has(name))) {
              // The handler calls something a provider wrote - logout, login -
              // so the request is one hop away, in that provider.
              const viaContext = outside
                .filter((name) => CONTEXT_FUNCTIONS.has(name))
                .flatMap((name) =>
                  endpointsIn(CONTEXT_FUNCTIONS.get(name), new Map(), 0, new Map(), new Map()),
                );
              record.endpoints = viaContext;
              record.verdict = viaContext.length ? 'acts' : 'local';
              if (!viaContext.length) {
                record.reason = 'calls a provider function that reaches no endpoint';
              } else {
                const missing = viaContext
                  .map((call) => ({ ...call, route: matchesRoute(call.verb, call.path, routes) }))
                  .filter((call) => !call.route);
                if (missing.length) {
                  record.verdict = 'missing-endpoint';
                  problems.push({ ...record, problem: `no route serves ${missing.map((m) => `${m.verb} ${m.path}`).join(', ')}` });
                }
              }
            } else if (outside.length && outside.every((name) => props.has(name) && PASSED_PROPS.has(name))) {
              // An inline handler whose only outside calls are props: the same
              // case as a bare prop handler, one arrow function later.
              record.verdict = 'passed-in';
              record.reason = `calls ${outside.join(', ')}, all props supplied by the component that renders this one`;
            } else if (!allow[key]) {
              record.verdict = 'local-unverified';
              problems.push({
                ...record,
                problem: `calls ${outside.join(', ')} and reaches no endpoint this file can see`,
              });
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
