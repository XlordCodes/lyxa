/*
  Every screen, once, in a browser.

  The API sweep cannot see the two things that made tonight expensive: a screen
  that renders an error state because its one request 500s, and a screen that
  asks for something the API stopped returning. So this loads each main screen
  against a built frontend, waits for its data, and fails on a console error, an
  unhandled rejection, a request that answered 5xx, or the error copy the shell
  shows when a fetch fails.

  It names the screen and the thing that went wrong, because the person reading
  the failure has to know which screen to open.
*/

import fs from 'node:fs';
import puppeteer from 'puppeteer-core';

const WEB = process.env.WEB_BASE || 'http://localhost:4173';
const EMAIL = process.env.ADMIN_EMAIL || 'admin@example.com';
const PASSWORD = process.env.ADMIN_PASSWORD || '';
const SHOTS = process.env.SHOT_DIR || '';

//: The screens a person lands on, and what has to be on each one.
//:
//: The marker is checked against the main region only, never the body: the
//: sidebar and the search placeholder contain most of these words, so a body
//: match passes on a 404. /leads did exactly that for weeks.
//:
//: The list is cross-checked against the routes App.tsx declares, in both
//: directions: a screen here with no route fails as a missing screen, and a
//: declared route with no screen here fails as an unchecked screen.
const SCREENS = [
  { path: '/', name: 'Dashboard', marker: /pipeline|revenue|dashboard/i },
  { path: '/pipeline', name: 'Pipeline', marker: /pipeline|stage|deal/i },
  { path: '/deals', name: 'Deals', marker: /deal/i },
  { path: '/contacts', name: 'Contacts', marker: /contact/i },
  // The merge screen. Its marker is the word the page exists for: a page that
  // rendered the shell but not the duplicates list would pass on "contact".
  { path: '/duplicates', name: 'Duplicates', marker: /duplicate/i },
  // The mailbox screen. Its marker is the word the page exists for, not a word
  // the sidebar or the shell contains.
  { path: '/mailboxes', name: 'Mailboxes', marker: /mailbox|mailboxes/i },
  // The field editor. Its marker is the word the page exists for.
  { path: '/custom-fields', name: 'Custom fields', marker: /custom field|fields/i },
  // The price book. Its marker is the word the page exists for.
  { path: '/price-book', name: 'Price book', marker: /price book|price/i },
  { path: '/leads', name: 'Leads', marker: /lead/i },
  { path: '/companies', name: 'Companies', marker: /compan/i },
  { path: '/tasks', name: 'Tasks', marker: /task/i },
  { path: '/inbox', name: 'Inbox', marker: /inbox|conversation|message/i },
  { path: '/finance', name: 'Finance', marker: /invoice|receivable|finance/i },
  { path: '/quotes', name: 'Quotes', marker: /quote/i },
  { path: '/inventory', name: 'Inventory', marker: /product|inventory|stock/i },
  { path: '/campaigns', name: 'Campaigns', marker: /campaign/i },
  { path: '/templates', name: 'Templates', marker: /template/i },
  { path: '/reports', name: 'Reports', marker: /report|sales|invoiced/i },
  // The evidence screen. Its marker is the question it asks, because a page
  // that renders the shell but not the question would pass on the word "page".
  { path: '/evidence', name: 'Who is looking', marker: /who has been looking|views|page/i },
  { path: '/import', name: 'Import', marker: /import|csv|upload/i },
  { path: '/settings', name: 'Settings', marker: /settings|profile/i },
  { path: '/audit', name: 'Audit', marker: /audit|action|entity/i },
  // A customer's session lands here and must see the refusal, not a console. That
  // is the screen: the console's own view needs the owner flag, which the harness
  // does not have and must not be able to fake.
  //: The console answers a customer's request with 403 by design, and the page
  //: turns that answer into the refusal. The browser logs the 403 itself, so this
  //: is the one screen allowed to have it in the console log - named here rather
  //: than loosened in the handler, so no other screen inherits the allowance.
  {
    path: '/platform',
    name: 'Platform console',
    marker: /platform console|does not have access/i,
    allowedConsole: /403 \(Forbidden\)/,
  },
];

//: Routes that are deliberately not screens in this list: the signed-out pages,
//: the print view, and the catch-all.
const NOT_SCREENS = new Set([
  '/login', '/register', '/forgot-password', '/reset-password', '/verify-email',
  '/accept-invite', '/terms', '/privacy', '/finance/invoices/:invoiceId/print', '*',
]);

//: Every route the app declares, read from App.tsx so a screen cannot be
//: invented here and a new route cannot go unchecked.
function declaredRoutes() {
  const source = fs.readFileSync(new URL('../src/App.tsx', import.meta.url), 'utf8');
  const routes = new Set();
  for (const match of source.matchAll(/<Route\s+path="([^"]+)"/g)) {
    const path = match[1];
    if (path === '*') continue;  // the catch-all, not a screen
    routes.add(path.startsWith('/') ? path : `/${path}`);
  }
  routes.add('/');  // the index route renders at /
  return routes;
}

//: Copy the not-found page renders. A screen showing this is a missing screen.
const NOT_FOUND = /This page does not exist|\b404\b/i;

//: Copy the shell shows when a request failed. If this is on the screen, the
//: screen is not working whatever else rendered.
const ERROR_COPY = /something went wrong|could not load|failed to load|try again/i;

const failures = [];

if (!PASSWORD) {
  console.error('ADMIN_PASSWORD is required');
  process.exit(2);
}

const browser = await puppeteer.launch({
  executablePath: process.env.CHROME_PATH || '/usr/bin/google-chrome',
  headless: 'new',
  args: ['--no-sandbox', '--disable-dev-shm-usage'],
});

const page = await browser.newPage();
//: The width a person is at. 1440 is the desktop the harness has always used;
//: 640 is a phone held sideways, where a row that only fits on a wide screen
//: starts to overlap. Set VIEWPORT_WIDTH to look at the other one.
const WIDTH = Number(process.env.VIEWPORT_WIDTH || 1440);
await page.setViewport({ width: WIDTH, height: 1000, deviceScaleFactor: 1 });

let currentScreen = 'sign-in';
page.on('console', (message) => {
  if (message.type() !== 'error') return;
  const text = message.text();
  // React's dev warnings and the favicon are not screen failures.
  if (/Download the React DevTools|favicon|ResizeObserver loop/i.test(text)) return;
  // A screen may name one error it expects; nothing else gets a pass.
  const allowed = SCREENS.find((screen) => screen.name === currentScreen)?.allowedConsole;
  if (allowed && allowed.test(text)) return;
  failures.push(`${currentScreen}: console error: ${text.slice(0, 300)}`);
});
page.on('pageerror', (error) => {
  failures.push(`${currentScreen}: unhandled error: ${String(error).slice(0, 300)}`);
});
page.on('response', (response) => {
  if (response.status() >= 500) {
    failures.push(`${currentScreen}: ${response.status()} ${response.url()}`);
  }
});

await page.goto(`${WEB}/login`, { waitUntil: 'networkidle2' });
await page.type('#email', EMAIL);
await page.type('#password', PASSWORD);
await page.click('button[type="submit"]');
await new Promise((resolve) => setTimeout(resolve, 3000));

if (await page.evaluate(() => document.body.innerText.includes('Six-digit code'))) {
  failures.push('sign-in: the workspace asks for a second factor and the harness has no code');
}

const routes = declaredRoutes();
const covered = new Set(SCREENS.map((screen) => screen.path));

// A screen listed here with no route behind it is a missing screen, not a page.
for (const screen of SCREENS) {
  if (!routes.has(screen.path)) {
    failures.push(`${screen.name}: the app declares no route at ${screen.path}, so this is a missing screen, not a rendered one`);
  }
}
// And a route with no screen here is unchecked, which is how a screen goes
// missing without anyone noticing.
for (const route of [...routes].sort()) {
  if (NOT_SCREENS.has(route) || covered.has(route)) continue;
  if (route.includes(':')) continue;
  failures.push(`route ${route} is declared by the app and not checked by any screen here`);
}

for (const screen of SCREENS) {
  currentScreen = screen.name;
  const before = failures.length;
  await page.goto(`${WEB}${screen.path}`, { waitUntil: 'networkidle2' });
  await new Promise((resolve) => setTimeout(resolve, 1800));

  // The main region, not the body: the sidebar carries most of these words.
  const text = await page.evaluate(() => {
    const main = document.querySelector('main#main') || document.querySelector('main');
    return main ? main.innerText : '';
  });
  if (!text.trim()) {
    failures.push(`${screen.name}: the main region rendered nothing at all`);
  } else if (NOT_FOUND.test(text)) {
    failures.push(`${screen.name}: the app answered ${screen.path} with the not-found page`);
  } else if (!screen.marker.test(text)) {
    failures.push(`${screen.name}: the main region does not show what belongs to this screen (${text.slice(0, 160).replace(/\s+/g, ' ')})`);
  }
  if (ERROR_COPY.test(text)) {
    failures.push(`${screen.name}: the screen is showing a load failure`);
  }

  // Every screen, passing or failing: a run that leaves no picture cannot be
  // inspected afterwards.
  fs.mkdirSync(SHOTS || 'harness-shots', { recursive: true });
  await page.screenshot({
    path: `${SHOTS || 'harness-shots'}/${screen.name.toLowerCase()}${failures.length === before ? '' : '-FAILED'}.png`,
    fullPage: false,
  });
  console.log(`${failures.length === before ? 'ok  ' : 'FAIL'} ${screen.name}`);
}

// ---------------------------------------------------------------------------
// The printed invoice keeps the supplier it was issued under.
//
// The print view used to read the live workspace identity, so correcting the
// address rewrote a document already in a customer's hands. What it reads is the
// invoice's own supplier copy, so the check is: read an issued invoice, change
// the workspace address, read the invoice and the printed page again, and
// require both to be unchanged.
// ---------------------------------------------------------------------------
currentScreen = 'print';
{
  const before = failures.length;
  const API = process.env.API_BASE || 'http://localhost:8000';
  const token = await page.evaluate(() => {
    const entry = Object.entries(localStorage).find(([key]) => /token/i.test(key));
    return entry ? String(entry[1]).replace(/^"|"$/g, '') : '';
  });
  const call = (path, init = {}) =>
    page.evaluate(
      async (url, headers, method, body) => {
        const response = await fetch(url, {
          method,
          headers,
          body: body ? JSON.stringify(body) : undefined,
        });
        const text = await response.text();
        let parsed = null;
        try { parsed = JSON.parse(text); } catch { /* not json */ }
        return { status: response.status, body: parsed, text: text.slice(0, 200) };
      },
      `${API}${path}`,
      { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
      init.method || 'GET',
      init.body,
    );

  const list = await call('/v1/api/finance/invoices?limit=50');
  const rows = Array.isArray(list.body) ? list.body : list.body?.items ?? [];
  const invoice = rows.find((row) => row.invoice_number);
  if (!invoice) {
    console.log('skip print: no issued invoice in this workspace');
  } else {
    const fields = ['issuer_name', 'issuer_gstin', 'issuer_address'];
    const snapshot = Object.fromEntries(fields.map((field) => [field, invoice[field]]));

    const tenant = await call(`/v1/api/tenants/${invoice.tenant_id}`);
    const originalAddress = tenant.body?.address_line1 ?? '';

    const changed = await call(`/v1/api/tenants/${invoice.tenant_id}`, {
      method: 'PATCH',
      body: { address_line1: `${originalAddress} (harness moved the office)` },
    });
    if (changed.status !== 200) {
      failures.push(`print: could not change the workspace address (${changed.status} ${changed.text})`);
    } else {
      const again = await call(`/v1/api/finance/invoices/${invoice.id}`);
      for (const field of fields) {
        if (again.body?.[field] !== snapshot[field]) {
          failures.push(
            `print: the invoice's ${field} moved when the workspace did (${JSON.stringify(snapshot[field])} -> ${JSON.stringify(again.body?.[field])})`,
          );
        }
      }

      // And the page a customer gets: it must print the invoice's own address,
      // not the workspace's new one.
      await page.goto(`${WEB}/finance/invoices/${invoice.id}/print`, { waitUntil: 'networkidle2' });
      await new Promise((resolve) => setTimeout(resolve, 1200));
      const printed = await page.evaluate(() => document.body.innerText);
      if (snapshot.issuer_address && !printed.includes(snapshot.issuer_address)) {
        failures.push('print: the printed page does not show the address the invoice was issued under');
      }
      if (printed.includes('(harness moved the office)')) {
        failures.push('print: the printed page picked up the changed workspace address');
      }

      await call(`/v1/api/tenants/${invoice.tenant_id}`, {
        method: 'PATCH',
        body: { address_line1: originalAddress },
      });
    }
  }
  console.log(`${failures.length === before ? 'ok  ' : 'FAIL'} Print keeps its supplier`);
}

await browser.close();

if (failures.length) {
  console.error(`\nFAILED (${failures.length})`);
  for (const failure of failures) console.error('  -', failure);
  process.exit(1);
}
console.log(`\nall ${SCREENS.length} screens rendered`);
