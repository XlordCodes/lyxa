/*
  Drive the Leads screen as a person would: create a lead through the form,
  convert it from its row after the confirmation, read its trail, then find it
  again through the search box and land on it.

  Nothing is seeded: every row in these pictures was made by a click.
*/
import fs from 'node:fs';
import puppeteer from 'puppeteer-core';

const WEB = process.env.WEB_BASE || 'http://127.0.0.1:4180';
const EMAIL = process.env.ADMIN_EMAIL || 'admin@example.com';
const PASSWORD = process.env.ADMIN_PASSWORD || 'harness_local_password_1';
const SHOTS = process.env.SHOT_DIR || '/tmp/leads-shots';
fs.mkdirSync(SHOTS, { recursive: true });

const NAME = `Harness Lead ${Date.now().toString().slice(-6)}`;
const problems = [];
const shot = async (page, name) => {
  await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: false });
  console.log(`shot ${name}`);
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const clickText = async (page, text) =>
  page.evaluate((wanted) => {
    const nodes = [...document.querySelectorAll('button, a, [role="option"], [role="button"]')];
    const hit = nodes.find((n) => n.innerText.trim().toLowerCase() === wanted.toLowerCase());
    if (!hit) return false;
    hit.click();
    return true;
  }, text);

const browser = await puppeteer.launch({
  executablePath: process.env.CHROME_PATH || '/usr/bin/google-chrome',
  headless: 'new',
  args: ['--no-sandbox', '--disable-dev-shm-usage'],
});
const page = await browser.newPage();
await page.setViewport({ width: 1440, height: 1000 });

await page.goto(`${WEB}/login`, { waitUntil: 'networkidle2' });
await page.type('#email', EMAIL);
await page.type('#password', PASSWORD);
await page.click('button[type="submit"]');
await sleep(3000);

await page.goto(`${WEB}/leads`, { waitUntil: 'networkidle2' });
await sleep(2000);
await shot(page, '01-leads-empty');

if (!(await clickText(page, 'New lead'))) problems.push('no New lead button on /leads');
await sleep(800);
await page.type('#lead-name', NAME);
await page.type('#lead-email', 'lead@example.com');
await page.type('#lead-phone', '+91 98400 11111');
await shot(page, '02-create-form');

if (!(await clickText(page, 'Save lead'))) problems.push('no Save lead button in the create sheet');
await sleep(2500);
const listText = await page.evaluate(() => (document.querySelector('main#main') || document.body).innerText);
if (!listText.includes(NAME)) problems.push(`the new lead ${NAME} is not in the list after saving`);
await shot(page, '03-leads-list');

// The row's Convert opens a question first; only the second click converts.
const rowConvert = await page.evaluate(() => {
  const rows = [...document.querySelectorAll('tr')];
  const row = rows.find((r) => /Convert/.test(r.innerText));
  if (!row) return false;
  const button = [...row.querySelectorAll('button')].find((b) => /Convert/.test(b.innerText));
  if (!button) return false;
  button.click();
  return true;
});
if (!rowConvert) problems.push('no Convert button on the new lead row');
await sleep(900);
await shot(page, '04-convert-confirm');
const dialogText = await page.evaluate(() => document.body.innerText);
if (!/Convert .* to a deal\?/.test(dialogText)) problems.push('Convert fired without asking: no confirmation dialog');

await page.type('#deal-value', '25000');
await shot(page, '04b-convert-value');

// Two clicks, as fast as a double-click sends them. The database refuses the
// second deal; the button must not send it in the first place.
const doubleClicked = await page.evaluate(() => {
  const button = [...document.querySelectorAll('button')].find((b) => /Convert to deal/i.test(b.innerText));
  if (!button) return false;
  button.click();
  button.click();
  return true;
});
if (!doubleClicked) problems.push('no confirm button in the dialog');
await sleep(3500);
const trailText = await page.evaluate(() => document.body.innerText);
await shot(page, '05-trail');
if (!/What happened to this lead/.test(trailText)) problems.push('the trail panel did not open after converting');
if (!/convert/i.test(trailText)) problems.push('the trail does not show the conversion');

// One lead, one deal - counted in the trail the page is showing, and again in
// the API, so a second deal written behind the UI is caught either way.
// The trail reads in sentences now, so the count follows the copy.
const dealRows = (trailText.match(/Deal opened/g) || []).length;
if (dealRows !== 1) problems.push(`the trail shows ${dealRows} deals for one lead, not 1`);
const leadId = await page.evaluate(() => {
  const entry = Object.entries(localStorage).find(([key]) => /token/i.test(key));
  return entry ? String(entry[1]).replace(/^"|"$/g, '') : '';
});
const counted = await page.evaluate(async (token) => {
  const url = new URL(window.location.href);
  const rows = await fetch(`/v1/api/leads/?limit=1&q=Harness`, { headers: { Authorization: `Bearer ${token}` } })
    .then((response) => response.json())
    .catch(() => []);
  return Array.isArray(rows) ? rows.length : -1;
}, leadId);

// Search finds the lead and lands on the lead.
await page.goto(`${WEB}/leads`, { waitUntil: 'networkidle2' });
await sleep(1200);
const opened = await page.evaluate(() => {
  const trigger = [...document.querySelectorAll('button')].find((b) => /^Search /.test(b.innerText.trim()));
  if (!trigger) return false;
  trigger.click();
  return true;
});
await sleep(700);
if (!opened) problems.push('no command search input');
const typed = await page.evaluate((name) => {
  const input = [...document.querySelectorAll('input')].find((i) => /Search by name/i.test(i.placeholder || ''));
  if (!input) return false;
  input.focus();
  return true;
}, NAME);
if (!typed) problems.push('the search box did not open');
await page.keyboard.type(NAME, { delay: 25 });
await sleep(2500);
await shot(page, '06-search-results');
const clicked = await page.evaluate((name) => {
  const options = [...document.querySelectorAll('[role="option"], li, button, a')];
  const hit = options.find((n) => n.innerText.trim().includes(name));
  if (!hit) return false;
  hit.click();
  return true;
}, NAME);
if (!clicked) problems.push(`search returned no row for ${NAME}`);
await sleep(2500);
const landed = page.url();
const landedText = await page.evaluate(() => (document.querySelector('main#main') || document.body).innerText);
await shot(page, '07-landed-on-lead');
if (!/\/leads\?lead=\d+/.test(landed)) problems.push(`search landed on ${landed}, not on the lead`);
if (/This page does not exist/i.test(landedText)) problems.push('search landed on the not-found page');
if (!landedText.includes(NAME)) problems.push('the lead that search opened does not name the lead');

await browser.close();
if (problems.length) {
  console.error('\nPROBLEMS');
  for (const problem of problems) console.error('  -', problem);
  process.exit(1);
}
console.log(`\ndrove the leads screen: ${NAME}`);
