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

/** The first match that is actually rendered, for the same reason as above. */
const pressVisible = async (page, selector, source) => {
  const box = await page.evaluate(
    ({ selector, source }) => {
      const wanted = source ? new RegExp(source) : null;
      const hit = [...document.querySelectorAll(selector)].find(
        (node) =>
          node.getClientRects().length > 0 &&
          (!wanted || wanted.test((node.innerText || node.getAttribute('aria-label') || '').trim())),
      );
      if (!hit) return null;
      const rect = hit.getBoundingClientRect();
      return { x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 };
    },
    { selector, source: source ? source.source : null },
  );
  if (!box) return false;
  await page.mouse.click(box.x, box.y);
  return true;
};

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

  // A row whose value cannot be read is a row a person on a phone cannot use.
  // The value is checked where it lives: a table cell from md up, a stacked row
  // below it. Two things fail here - a cell whose text is clipped by its own
  // width, and a cell whose text sits off the screen. The first version of this
  // check only asked whether the cell was on the screen, and a cell showing
  // "\u20b995,00" under the sticky action column passed it.
  const values = await page.evaluate(() => {
    const rows = [...document.querySelectorAll('tbody tr')];
    const stacked = [...document.querySelectorAll('ul.md\\:hidden > li')];
    // Only the layout on screen counts: the other one is in the DOM and hidden,
    // and a hidden cell has no width. Flagging it would fail every run at every
    // width for a row nobody can see.
    const shown = (node) => node.getClientRects().length > 0;
    const read = (node) => {
      const box = node.getBoundingClientRect();
      return {
        text: (node.innerText || '').trim(),
        clipped: node.scrollWidth > node.clientWidth + 1,
        offScreen: box.right > window.innerWidth + 1,
      };
    };
    const fromTable = rows
      .map((row) => row.querySelectorAll('td')[4])
      .filter((cell) => cell && shown(cell))
      .map(read);
    const fromStacked = stacked
      .filter(shown)
      .map((item) => {
        const amount = [...item.querySelectorAll('span')].find((span) => /\u20b9/.test(span.innerText || ''));
        return amount ? read(amount) : { text: '', clipped: true, offScreen: true };
      });
    return { rows: [...fromTable, ...fromStacked], tableRows: rows.length, stackedRows: stacked.length };
  });

  if (!values.rows.length) problems.push('the list has no rows to read a value from');
  const unreadable = values.rows.filter(
    (value) => !/\u20b9[\d,]+\.\d\d/.test(value.text) || value.clipped || value.offScreen,
  );
  if (unreadable.length) {
    problems.push(
      `the value is not readable in ${unreadable.length} row(s) at ${WIDTH}px: ${JSON.stringify(unreadable)}`,
    );
  }

  const before = await page.evaluate(() => document.body.innerText);
  const rowStage = (before.match(/NEW/g) || []).length;

  // Which deal the first row is: the list is newest-first, so the name is read
  // off the row rather than assumed. A driver that named the customer itself
  // would pass on the day the order changed and fail on the day it did not.
  const firstRow = await page.evaluate(() => {
    const trigger = [...document.querySelectorAll('button[role="combobox"]')].find(
      (node) => node.getClientRects().length > 0,
    );
    const row = trigger ? trigger.closest('tr') : null;
    if (row) {
      const cells = [...row.querySelectorAll('td')].map((cell) => cell.innerText.trim());
      return { name: cells[1] || '', stage: cells[3] || '' };
    }
    // Below md the row is a stacked item: the name is its first line.
    const item = trigger ? trigger.closest('li') : null;
    const name = item ? (item.querySelector('.text-body') || {}).innerText || '' : '';
    return { name: name.trim(), stage: '' };
  });

  // Open the stage control on the first row and pick the closed "won" stage.
  const opened = await pressVisible(page, 'button[role="combobox"]');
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

// The stacked rows below md carry the same three controls as a table row, and
// they were the part nobody had pressed. Each opens a dialog; each is opened and
// backed out of here, so the board the next run looks at is unchanged.
const stacked = await page.evaluate(() =>
  [...document.querySelectorAll('ul.md\\:hidden > li')].filter(
    (item) => item.getClientRects().length > 0,
  ).length,
);
if (stacked > 0) {
  const opened = [];
  // The control's own aria-label is the name it goes by: "Notes and files for
  // deal 3", "Tasks for deal 3", "Delete deal 3". The dialog it opens is checked
  // separately, because the two are allowed to differ - the delete control says
  // "Delete deal", the dialog asks "Delete this deal?".
  for (const [control, label, expected] of [
    ['Notes and files', /^Notes and files for deal \d+$/, /Notes and files/],
    ['Tasks', /^Tasks for deal \d+$/, /Tasks/],
    ['Delete deal', /^Delete deal \d+$/, /Delete this deal\?/],
  ]) {
    const box = await page.evaluate((source) => {
      const wanted = new RegExp(source);
      const hit = [...document.querySelectorAll('ul.md\\:hidden > li button')].find(
        (button) => wanted.test(button.getAttribute('aria-label') || '') && button.getClientRects().length > 0,
      );
      if (!hit) return null;
      const rect = hit.getBoundingClientRect();
      return { x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 };
    }, label.source);
    if (!box) {
      problems.push(`a stacked row has no "${control}" control`);
      continue;
    }
    await page.mouse.click(box.x, box.y);
    await sleep(700);
    const dialog = await page.evaluate(() => {
      const node = document.querySelector('[role="dialog"]');
      return node ? node.innerText : '';
    });
    if (!expected.test(dialog)) {
      problems.push(`"${control}" on a stacked row opened the wrong dialog: ${dialog.slice(0, 120)}`);
    } else {
      opened.push(control);
      await shot(page, `05-stacked-${control.toLowerCase().replace(/ /g, '-')}`);
    }
    // Back out: the delete dialog would remove a deal every later run needs.
    await page.keyboard.press('Escape');
    await sleep(500);
  }
  if (opened.length !== 3) {
    problems.push(`only ${opened.length} of the stacked row's three controls opened their dialog`);
  }
}

await browser.close();
if (problems.length) {
  console.error('\nPROBLEMS');
  for (const problem of problems) console.error('  -', problem);
  process.exit(1);
}
console.log(`\ndrove the deals close dialog at ${WIDTH}px`);
