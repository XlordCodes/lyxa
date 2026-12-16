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

//: The screens a person lands on, and what has to be on each one. The marker is
//: the heading or label that only renders when the screen's data arrived.
const SCREENS = [
  { path: '/', name: 'Dashboard', marker: /pipeline|revenue|dashboard/i },
  { path: '/contacts', name: 'Contacts', marker: /contact/i },
  { path: '/companies', name: 'Companies', marker: /compan/i },
  { path: '/deals', name: 'Pipeline', marker: /deal|stage|pipeline/i },
  { path: '/leads', name: 'Leads', marker: /lead/i },
  { path: '/tasks', name: 'Tasks', marker: /task/i },
  { path: '/inbox', name: 'Inbox', marker: /inbox|conversation|message/i },
  { path: '/finance', name: 'Finance', marker: /invoice|receivable|finance/i },
  { path: '/quotes', name: 'Quotes', marker: /quote/i },
  { path: '/inventory', name: 'Inventory', marker: /product|inventory|stock/i },
  { path: '/campaigns', name: 'Campaigns', marker: /campaign/i },
  { path: '/reports', name: 'Reports', marker: /report|sales|invoiced/i },
  { path: '/settings', name: 'Settings', marker: /settings|profile/i },
];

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
await page.setViewport({ width: 1440, height: 1000, deviceScaleFactor: 1 });

let currentScreen = 'sign-in';
page.on('console', (message) => {
  if (message.type() !== 'error') return;
  const text = message.text();
  // React's dev warnings and the favicon are not screen failures.
  if (/Download the React DevTools|favicon|ResizeObserver loop/i.test(text)) return;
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

for (const screen of SCREENS) {
  currentScreen = screen.name;
  const before = failures.length;
  await page.goto(`${WEB}${screen.path}`, { waitUntil: 'networkidle2' });
  await new Promise((resolve) => setTimeout(resolve, 1800));

  const text = await page.evaluate(() => document.body.innerText);
  if (!screen.marker.test(text)) {
    failures.push(`${screen.name}: nothing that belongs to this screen rendered (${text.slice(0, 160).replace(/\s+/g, ' ')})`);
  }
  if (ERROR_COPY.test(text)) {
    failures.push(`${screen.name}: the screen is showing a load failure`);
  }
  if (SHOTS) {
    fs.mkdirSync(SHOTS, { recursive: true });
    await page.screenshot({ path: `${SHOTS}/${screen.name.toLowerCase()}.png`, fullPage: false });
  }
  console.log(`${failures.length === before ? 'ok  ' : 'FAIL'} ${screen.name}`);
}

await browser.close();

if (failures.length) {
  console.error(`\nFAILED (${failures.length})`);
  for (const failure of failures) console.error('  -', failure);
  process.exit(1);
}
console.log(`\nall ${SCREENS.length} screens rendered`);
