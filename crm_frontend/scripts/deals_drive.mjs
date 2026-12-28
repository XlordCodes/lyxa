/*
  Drive the deals screen's close dialog as a person would.

  Closing a deal is one choice away from an irreversible state: a closed deal
  cannot be edited, and reopening it is its own action with its own trail row.
  jsdom can prove the dialog opens on the right deal and that backing out sends
  nothing; only a browser can show that the sentence names the customer and the
  value, that the buttons are where a person expects, and that the row is still
  in its stage after the dialog is dismissed.

  Nothing is closed here. The driver opens the dialog and backs out, so the board
  it looks at next run is the same board.
*/
import fs from 'node:fs';
import puppeteer from 'puppeteer-core';

const WEB = process.env.WEB_BASE || 'http://127.0.0.1:4180';
const EMAIL = process.env.ADMIN_EMAIL || 'admin@example.com';
const PASSWORD = process.env.ADMIN_PASSWORD || 'harness_local_password_1';
const SHOTS = process.env.SHOT_DIR || '/tmp/deal-shots';
const WIDTH = Number(process.env.VIEWPORT_WIDTH || 1440);
fs.mkdirSync(SHOTS, { recursive: true });

const problems = [];
const shot = async (page, name) => {
  await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: false });
  console.log(`shot ${name}`);
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** The centre of the first element matching a selector that also matches text. */
const boxOf = (page, selector, source) =>
  page.evaluate(
    ({ selector, source }) => {
      const wanted = source ? new RegExp(source) : null;
      const hit = [...document.querySelectorAll(selector)].find(
        (node) => !wanted || wanted.test((node.innerText || node.getAttribute('aria-label') || '').trim()),
      );
      if (!hit) return null;
      const rect = hit.getBoundingClientRect();
      return { x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 };
    },
    { selector, source: source ? source.source : null },
  );

const press = async (page, selector, source) => {
  const box = await boxOf(page, selector, source);
  if (!box) return false;
  await page.mouse.click(box.x, box.y);
  return true;
};

const browser = await puppeteer.launch({
  executablePath: process.env.CHROME_PATH || '/usr/bin/google-chrome',
  headless: 'new',
  args: ['--no-sandbox', '--disable-dev-shm-usage'],
});
const page = await browser.newPage();
await page.setViewport({ width: WIDTH, height: 1000 });

await page.goto(`${WEB}/login`, { waitUntil: 'networkidle2' });
await page.type('#email', EMAIL);
await page.type('#password', PASSWORD);
await page.click('button[type="submit"]');
await sleep(3000);

await page.goto(`${WEB}/deals`, { waitUntil: 'networkidle2' });
await sleep(2000);
await shot(page, '01-deals-board');

const board = await page.evaluate(() => document.body.innerText);
if (/Lead #null/.test(board)) problems.push('a card still titles its deal "Lead #null"');
if (!/Harness Deal Meera/.test(board)) problems.push('the seeded deals are not on the board');

// The list view, where the stage is a control rather than a drag target.
if (!(await press(page, 'button', /^List$/))) {
  problems.push('the deals screen has no List view to drive');
} else {
  await sleep(1500);
  await shot(page, '02-deals-list');

  // A row whose value column cannot show a number is a row a person on a phone
  // cannot read. The column is checked by its text, not by its width: the width
  // is how the bug happened, and the unreadable cell is what the bug is.
  const values = await page.evaluate(() =>
    [...document.querySelectorAll('tbody tr')].map((row) => {
      const cells = [...row.querySelectorAll('td')].map((cell) => cell.innerText.trim());
      return cells[4] || '';
    }),
  );
  const unreadable = values.filter((value) => !/₹[\d,]+\.\d\d/.test(value));
  if (unreadable.length) {
    problems.push(`the value column does not show an amount in ${unreadable.length} row(s): ${JSON.stringify(unreadable)}`);
  }

  // And the amount has to be on the screen, not merely in the DOM: a cell that
  // holds "₹95,000.00" two scrolls to the right is the same unreadable row.
  const offScreen = await page.evaluate(() =>
    [...document.querySelectorAll('tbody tr')].filter((row) => {
      const cell = row.querySelectorAll('td')[4];
      if (!cell) return true;
      const box = cell.getBoundingClientRect();
      return box.width === 0 || box.right > window.innerWidth + 1;
    }).length,
  );
  if (offScreen) problems.push(`${offScreen} row(s) keep their value off the screen at ${WIDTH}px`);

  const before = await page.evaluate(() => document.body.innerText);
  const rowStage = (before.match(/NEW/g) || []).length;

  // Which deal the first row is: the list is newest-first, so the name is read
  // off the row rather than assumed. A driver that named the customer itself
  // would pass on the day the order changed and fail on the day it did not.
  const firstRow = await page.evaluate(() => {
    const trigger = document.querySelector('button[role="combobox"]');
    const row = trigger ? trigger.closest('tr') : null;
    const cells = row ? [...row.querySelectorAll('td')].map((cell) => cell.innerText.trim()) : [];
    return { name: cells[1] || '', stage: cells[3] || '' };
  });

  // Open the stage control on the first row and pick the closed "won" stage.
  const opened = await press(page, 'button[role="combobox"]');
  if (!opened) problems.push('no stage control on the first deal row');
  else {
    await sleep(800);
    if (!(await press(page, '[role="option"]', /^won$/i))) {
      problems.push('the stage control offers no "won" option');
    } else {
      await sleep(900);
      await shot(page, '03-close-dialog');
      const dialog = await page.evaluate(() => {
        const node = document.querySelector('[role="dialog"]');
        return node ? node.innerText : '';
      });
      if (!dialog) problems.push('choosing a closed stage opened no dialog');
      else {
        if (!/Mark this deal won\?/.test(dialog)) problems.push(`the dialog asks the wrong question: ${dialog}`);
        if (!firstRow.name || !dialog.includes(firstRow.name)) {
          problems.push(
            `the dialog does not name the customer whose deal it is closing: row ${JSON.stringify(firstRow.name)}, dialog ${dialog}`,
          );
        }
        if (!/closes at ₹/.test(dialog)) problems.push('the dialog does not name the value');
        if (!/cannot be edited/i.test(dialog)) problems.push('the dialog does not say a closed deal cannot be edited');
      }

      // Backing out has to leave the deal where it was. A closed deal is not a
      // state the driver may create: every later run needs this board.
      if (!(await press(page, 'button', /^Keep it open$/))) {
        problems.push('the close dialog has no way to back out');
      } else {
        await sleep(900);
        await shot(page, '04-kept-open');
        const after = await page.evaluate(() => ({
          dialog: Boolean(document.querySelector('[role="dialog"]')),
          text: document.body.innerText,
        }));
        if (after.dialog) problems.push('the close dialog stayed open after "Keep it open"');
        const nowStage = (after.text.match(/NEW/g) || []).length;
        if (nowStage !== rowStage) {
          problems.push(`backing out changed a deal's stage: ${rowStage} new rows became ${nowStage}`);
        }
        if (/Lead #null/.test(after.text)) problems.push('the list row titles its deal "Lead #null"');
      }
    }
  }
}

await browser.close();
if (problems.length) {
  console.error('\nPROBLEMS');
  for (const problem of problems) console.error('  -', problem);
  process.exit(1);
}
console.log(`\ndrove the deals close dialog at ${WIDTH}px`);
