/*
  Drive the Import screen as a person would: choose a real file, read the
  preview, press Import, and read what the table says afterwards.

  Why this lives here and not in the jsdom tests: the screen reads the chosen
  file with File.text() and only then enables Preview. jsdom would not populate
  the input the way the page reads it, and making the page testable would mean
  changing a page nobody ships. A real browser has a real file input.

  What it holds: the Outcome column says the same words as the counts line above
  it - to add / already here / refused before the import, Added / Already here /
  Not usable after it - and no cell is the code's bare word for a decision.
*/
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import puppeteer from 'puppeteer-core';

const WEB = process.env.WEB_BASE || 'http://127.0.0.1:4180';
const EMAIL = process.env.ADMIN_EMAIL || 'admin@example.com';
const PASSWORD = process.env.ADMIN_PASSWORD || 'harness_local_password_1';
const SHOTS = process.env.SHOT_DIR || '/tmp/import-shots';
fs.mkdirSync(SHOTS, { recursive: true });

const CODE_WORDS = ['create', 'duplicate', 'invalid'];
const problems = [];
const shot = async (page, name) => {
  await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: false });
  console.log(`shot ${name}`);
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const stamp = Date.now();
const csv = [
  'name,email,phone',
  `Asha Rao,asha.${stamp}@example.com,919000000001`,
  `Bala,asha.${stamp}@example.com,919000000001`,
  'Chetan,,',
  'Divya,not-an-email,919000000004',
].join('\n');
const file = path.join(os.tmpdir(), `harness-import-${stamp}.csv`);
fs.writeFileSync(file, csv);

const browser = await puppeteer.launch({
  executablePath: process.env.CHROME_PATH || '/usr/bin/google-chrome',
  headless: 'new',
  args: ['--no-sandbox', '--disable-dev-shm-usage'],
});
const page = await browser.newPage();
await page.setViewport({ width: 1440, height: 1000 });

const clickText = async (text) =>
  page.evaluate((wanted) => {
    const nodes = [...document.querySelectorAll('button, a, [role="button"]')];
    const hit = nodes.find((n) => n.innerText.trim().toLowerCase() === wanted.toLowerCase());
    if (!hit) return false;
    hit.click();
    return true;
  }, text);

const tableCells = () =>
  page.evaluate(() =>
    [...document.querySelectorAll('table tbody tr')].map((row) =>
      [...row.querySelectorAll('td')].map((cell) => cell.innerText.trim()),
    ),
  );

const bodyText = () => page.evaluate(() => (document.querySelector('main#main') || document.body).innerText);

try {
  await page.goto(`${WEB}/login`, { waitUntil: 'networkidle2' });
  await page.type('#email', EMAIL);
  await page.type('#password', PASSWORD);
  await page.click('button[type="submit"]');
  await sleep(3000);

  await page.goto(`${WEB}/import`, { waitUntil: 'networkidle2' });
  await sleep(1500);

  const input = await page.$('input[type="file"]');
  if (!input) problems.push('the import screen has no file input');
  else await input.uploadFile(file);
  await sleep(1500);

  if (!(await clickText('Preview'))) problems.push('no Preview button');
  await sleep(2500);
  await shot(page, '01-preview-1440');

  const previewText = (await bodyText()).toLowerCase();
  for (const word of ['to add', 'already here', 'refused']) {
    if (!previewText.includes(word)) problems.push(`the preview counts do not say "${word}"`);
  }

  const before = await tableCells();
  if (before.length !== 4) problems.push(`the preview table has ${before.length} rows, expected 4`);
  const outcomes = before.map((cells) => (cells[2] || '').toLowerCase());
  for (const outcome of outcomes) {
    if (CODE_WORDS.includes(outcome)) problems.push(`a preview cell says "${outcome}", which is the code's word`);
  }
  for (const wanted of ['to add', 'already here', 'refused']) {
    if (!outcomes.includes(wanted)) problems.push(`no preview cell says "${wanted}" (saw ${outcomes.join(', ')})`);
  }

  const importButton = await page.evaluate(() => {
    const button = [...document.querySelectorAll('button')].find((b) => /^import\s+\d/i.test(b.innerText.trim()));
    if (!button) return false;
    button.click();
    return true;
  });
  if (!importButton) problems.push('no Import button after the preview');
  await sleep(3000);
  await shot(page, '02-after-import-1440');

  const afterText = (await bodyText()).toLowerCase();
  for (const word of ['added', 'already here', 'not usable']) {
    if (!afterText.includes(word)) problems.push(`the result does not say "${word}"`);
  }
  const after = await tableCells();
  const afterOutcomes = after.map((cells) => (cells[2] || '').toLowerCase());
  for (const outcome of afterOutcomes) {
    if (CODE_WORDS.includes(outcome)) problems.push(`a result cell says "${outcome}", which is the code's word`);
  }
  for (const wanted of ['added', 'already here', 'not usable']) {
    if (!afterOutcomes.includes(wanted)) problems.push(`no result cell says "${wanted}" (saw ${afterOutcomes.join(', ')})`);
  }

  await page.setViewport({ width: 640, height: 1000 });
  await sleep(1200);
  await shot(page, '03-after-import-640');
} finally {
  await browser.close();
  fs.rmSync(file, { force: true });
}

if (problems.length) {
  for (const problem of problems) console.error(`import: ${problem}`);
  process.exit(1);
}
console.log('import: the table says what the counts say, and no cell is a code word');
