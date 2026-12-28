/*
  Drive the duplicates page's merge dialog as a person would.

  The page's two buttons sit side by side on records that differ only by a phone
  number's formatting, and the merge behind them has no undo. jsdom can prove the
  handler does not post until the dialog is confirmed; it cannot prove the dialog
  is readable at either width, that it names the right two records, or that
  closing it leaves the pair alone. This is a real browser with a real pair on
  the page, which is where that is actually visible.
*/
import fs from 'node:fs';
import puppeteer from 'puppeteer-core';

const WEB = process.env.WEB_BASE || 'http://127.0.0.1:4180';
const EMAIL = process.env.ADMIN_EMAIL || 'admin@example.com';
const PASSWORD = process.env.ADMIN_PASSWORD || 'harness_local_password_1';
const SHOTS = process.env.SHOT_DIR || '/tmp/duplicate-shots';
const WIDTH = Number(process.env.VIEWPORT_WIDTH || 1440);
fs.mkdirSync(SHOTS, { recursive: true });

const problems = [];
const shot = async (page, name) => {
  await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: false });
  console.log(`shot ${name}`);
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** Click the centre of the first button whose visible words match. */
const clickWords = async (page, pattern) => {
  const box = await page.evaluate((source) => {
    const wanted = new RegExp(source);
    const hit = [...document.querySelectorAll('button')].find((b) =>
      wanted.test((b.innerText || '').trim()),
    );
    if (!hit) return null;
    const rect = hit.getBoundingClientRect();
    return { x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 };
  }, pattern.source);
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

// The merge has no undo, so a run that clicked the wrong thing would leave the
// workspace without the pair every later run is meant to find. The driver only
// ever opens the dialog and closes it again.
await page.goto(`${WEB}/login`, { waitUntil: 'networkidle2' });
await page.type('#email', EMAIL);
await page.type('#password', PASSWORD);
await page.click('button[type="submit"]');
await sleep(3000);

await page.goto(`${WEB}/duplicates`, { waitUntil: 'networkidle2' });
await sleep(2000);
await shot(page, '01-duplicates');

const pairOnScreen = await page.evaluate(() => {
  const body = document.body.innerText;
  return {
    text: body,
    buttons: [...document.querySelectorAll('button')].filter((b) =>
      /keep .* and merge/i.test(b.getAttribute('aria-label') || ''),
    ).length,
  };
});
if (pairOnScreen.buttons < 2) {
  problems.push(`the page shows ${pairOnScreen.buttons} "keep this one" buttons, not a pair`);
} else if (!/same phone number/i.test(pairOnScreen.text)) {
  problems.push('the pair on the page does not say why it is a pair');
}

if (await clickWords(page, /^Keep this one$/)) {
  await sleep(800);
  await shot(page, '02-merge-dialog');
  const dialog = await page.evaluate(() => {
    const node = document.querySelector('[role="dialog"]');
    return node ? node.innerText : '';
  });
  if (!dialog) problems.push('clicking "Keep this one" opened no dialog');
  else {
    if (!/Fold .+ into .+\?/.test(dialog)) problems.push(`the dialog does not name both records: ${dialog}`);
    if (!/cannot be undone/i.test(dialog)) problems.push('the dialog does not say the merge cannot be undone');
    if (!/moves onto/i.test(dialog)) problems.push('the dialog does not say what moves');
  }

  // Closing it has to leave the pair exactly as it was. If a merge had fired on
  // the first click, one of these buttons would be gone.
  if (!(await clickWords(page, /^Keep both for now$/))) {
    problems.push('the dialog has no way to back out');
  } else {
    await sleep(900);
    await shot(page, '03-back-out');
    const after = await page.evaluate(() => ({
      dialog: Boolean(document.querySelector('[role="dialog"]')),
      buttons: [...document.querySelectorAll('button')].filter((b) =>
        /keep .* and merge/i.test(b.getAttribute('aria-label') || ''),
      ).length,
    }));
    if (after.dialog) problems.push('the dialog stayed open after "Keep both for now"');
    if (after.buttons < 2) {
      problems.push(`backing out of the dialog merged anyway: ${after.buttons} button left`);
    }
  }
} else {
  problems.push('the pair on the page has no "Keep this one" button to press');
}

await browser.close();
if (problems.length) {
  console.error('\nPROBLEMS');
  for (const problem of problems) console.error('  -', problem);
  process.exit(1);
}
console.log(`\ndrove the duplicates merge dialog at ${WIDTH}px`);
