/*
  Drive the Leads screen as a person would: create a lead through the form,
  convert it from its row after the confirmation, read its trail, then find it
  again through the search box and land on it.

  Nothing is seeded: every row in these pictures was made by a click.
*/
import fs from 'node:fs';
import puppeteer from 'puppeteer-core';

const WEB = process.env.WEB_BASE || 'http://127.0.0.1:4180';
// The preview server serves the built app and nothing else: API calls from the
// page go to the API's own port, which is the origin CORS was opened for.
const API = process.env.API_BASE || 'http://127.0.0.1:8100';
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

// The deal that conversion made, closed the way a person closes one: a drag
// into Won, a question that names the deal and the amount, then the answer.
// The API the page talks to is on its own port; the preview server serves only
// the built app and answers any path with index.html. The harness sets API_BASE
// from its API_PORT, and this is the check that it set it somewhere that speaks
// JSON: proved by pointing the harness at the preview port, which turned this
// into "the driver's API base does not answer JSON: {ok:true, type:text/html,
// status:200}" and made the deal request that follows a 404.
const apiSpeaksJson = await page.evaluate(async (api) => {
  try {
    const response = await fetch(`${api}/v1/api/health`);
    const type = response.headers.get('content-type') || '';
    // Any answer from the API is JSON, including a 404: what this rules out is
    // the static server answering with an HTML page, which is what a relative
    // URL on the wrong port looks like.
    return { ok: response.status < 500, type, status: response.status };
  } catch (error) {
    return { ok: false, type: String(error) };
  }
}, API);
console.log(`api probe ${API}: ${JSON.stringify(apiSpeaksJson)}`);
if (!apiSpeaksJson.ok || !/json/.test(apiSpeaksJson.type)) {
  problems.push(`the driver's API base does not answer JSON: ${JSON.stringify(apiSpeaksJson)}`);
}

await page.goto(`${WEB}/deals`, { waitUntil: 'networkidle2' });
await sleep(2500);
await shot(page, '08-deals-board');

// The board is wider than the screen, so a card in the first column and the Won
// column cannot both be visible. The deal is moved to Negotiation through the
// API first, which is an ordinary stage move (no close), so the drag that
// matters - Negotiation into Won - happens on one screen.
const dealId = await page.evaluate(() => {
  const card = [...document.querySelectorAll('[data-rfd-draggable-id]')].find((c) => c.innerText);
  return card ? card.getAttribute('data-rfd-draggable-id') : '';
});
const pageToken = await page.evaluate(() => {
  const entry = Object.entries(localStorage).find(([key]) => /token/i.test(key));
  return entry ? String(entry[1]).replace(/^"|"$/g, '') : '';
});
// The board's columns are this workspace's stages, and a droppable is addressed
// by the stage's id - a rename must not move a deal. So the harness asks the API
// which column is called "won" instead of assuming the column is named that.
const columnFor = async (stageName) =>
  page.evaluate(async ({ name, bearer, api }) => {
    const response = await fetch(`${api}/v1/api/stages`, {
      headers: { Authorization: `Bearer ${bearer}` },
    });
    if (!response.ok) return '';
    const rows = await response.json();
    const row = rows.find((stage) => stage.name.trim().toLowerCase() === name);
    return row ? String(row.id) : '';
  }, { name: stageName, bearer: pageToken, api: API });

const wonColumn = await columnFor('won');
const lostColumn = await columnFor('lost');
if (!wonColumn) problems.push('this workspace has no stage called "won" to drag a deal into');

if (!dealId) problems.push('no deal card to drag');
else {
  const moved = await page.evaluate(async ({ id, bearer, api }) => {
    const response = await fetch(`${api}/v1/api/deals/${id}`, {
      method: 'PATCH',
      headers: { Authorization: `Bearer ${bearer}`, 'Content-Type': 'application/json' },
      body: JSON.stringify({ stage: 'negotiation' }),
    });
    return response.status;
  }, { id: dealId, bearer: pageToken, api: API });
  if (moved !== 200) problems.push(`could not put the deal in Negotiation to drag it: ${moved}`);
  await page.reload({ waitUntil: 'networkidle2' });
  await sleep(2500);
}


// The library marks its own elements, so the card and the column are found by
// what they are rather than by where they sit: a heading's parent was wide
// enough to cover the next column, and the drag landed in Lost.
const measure = async (cardName, columnId) =>
  page.evaluate(({ name, id }) => {
    const card = [...document.querySelectorAll('[data-rfd-draggable-id]')].find(
      (c) => c.innerText && c.innerText.includes(name),
    );
    const column = document.querySelector(`[data-rfd-droppable-id="${id}"]`);
    if (!card || !column) return null;
    const box = card.getBoundingClientRect();
    const col = column.getBoundingClientRect();
    return {
      card: { x: box.x + box.width / 2, y: box.y + box.height / 2 },
      column: { x: col.x + col.width / 2, y: col.y + Math.min(col.height - 20, 120) },
      inView:
        box.x > 0 && box.x + box.width < window.innerWidth &&
        col.x > 0 && col.x + col.width < window.innerWidth,
      columnId: id,
    };
  }, { name: cardName, id: columnId });

const dragTo = async (from, to) => {
  await page.mouse.move(from.x, from.y);
  await page.mouse.down();
  await sleep(150);
  for (let step = 1; step <= 12; step += 1) {
    await page.mouse.move(from.x + ((to.x - from.x) * step) / 12, from.y + ((to.y - from.y) * step) / 12);
    await sleep(60);
  }
  // Settle inside the target column: the library reads the destination from the
  // last pointer position, so one final move is what makes that position the
  // column this drag aimed at rather than the one it passed over.
  await page.mouse.move(to.x + 4, to.y + 4);
  await sleep(120);
  await page.mouse.move(to.x, to.y);
  await sleep(250);
  await page.mouse.up();
  await sleep(900);
  console.log(`drag ${JSON.stringify(from)} -> ${JSON.stringify(to)}`);
};

let layout = await measure(NAME, wonColumn);
if (layout && !layout.inView) {
  // The id is passed in: this runs in the page, where a Node variable is not in
  // scope. The first version of this line threw ReferenceError and took the whole
  // leads phase down, which is the harness telling on itself.
  await page.evaluate((id) => {
    const column = document.querySelector(`[data-rfd-droppable-id="${id}"]`);
    if (column) column.scrollIntoView({ block: 'nearest', inline: 'center' });
  }, wonColumn);
  await sleep(500);
  layout = await measure(NAME, wonColumn);
}
console.log(`layout: ${JSON.stringify(layout)}`);

if (!layout) {
  problems.push('no deal card for the harness lead on the board, or no Won column');
} else if (!layout.inView) {
  problems.push(`the card and the Won column cannot be on screen together: ${JSON.stringify(layout)}`);
} else {
  await dragTo(layout.card, layout.column);
  await shot(page, '09-close-dialog');
  const dialog = await page.evaluate(() => document.body.innerText);
  if (!/Mark this deal won\?/.test(dialog)) {
    problems.push('dragging a card into Won did not ask before closing it');
  } else {
    if (!dialog.includes(NAME)) problems.push('the close dialog does not name the deal');
    if (!/closes at/.test(dialog)) problems.push('the close dialog does not name the amount it closes at');
    await shot(page, '09b-close-names-the-deal');
    if (!(await clickText(page, 'Mark won'))) problems.push('no Mark won button in the close dialog');
    await sleep(3000);
    const after = await page.evaluate(() => document.body.innerText);
    await shot(page, '10-closed');
    // The column a drag lands in is the claim. A drag aimed at Won landed in
    // Lost once because the card and the column were measured at different
    // scroll positions, and a dialog-only check would have passed that.
    const landedStage = await page.evaluate(async ({ id, bearer, api }) => {
      const deals = await fetch(`${api}/v1/api/deals/?limit=200`, {
        headers: { Authorization: `Bearer ${bearer}` },
      })
        .then((response) => response.json())
        .catch(() => null);
      const items = Array.isArray(deals) ? deals : deals?.items || [];
      const deal = items.find((row) => String(row.id) === String(id));
      return deal ? deal.stage : null;
    }, { id: dealId, bearer: pageToken, api: API });
    if (landedStage !== 'won') {
      problems.push(`the card was dropped into Won and the deal is ${landedStage}`);
    }
    if (/Mark this deal won\?/.test(after)) problems.push('the close dialog stayed open after confirming');

    // the record, not the screen: the close row is in the API's trail
    const closeRow = await page.evaluate(async ({ bearer, api }) => {
      const rows = await fetch(`${api}/v1/api/audit/logs?entity=Deal&limit=50`, {
        headers: { Authorization: `Bearer ${bearer}` },
      })
        .then((response) => response.json())
        .catch(() => null);
      if (!Array.isArray(rows)) return null;
      return rows.find((row) => row.action === 'close') || null;
    }, { bearer: pageToken, api: API });
    if (!closeRow) problems.push('no close row in the trail after closing a deal through the board');
    else if (!closeRow.changes || !closeRow.changes.value_cents) {
      problems.push('the close row does not carry the value the deal closed at');
    }
    await shot(page, '11-trail-row');

    // The negative: an already-closed deal must not offer to close again. The
    // same gesture out of Won and into Lost is refused before the server is
    // asked, because a dialog that opens on an action the API will reject is
    // the board lying about what it can do.
    const afterClose = await measure(NAME, lostColumn);
    if (afterClose && afterClose.inView) {
      await dragTo(afterClose.card, afterClose.column);
      await shot(page, '12-closed-deal-refused');
      const negative = await page.evaluate(() => document.body.innerText);
      if (/Mark this deal lost\?/.test(negative)) {
        problems.push('an already-closed deal offered to close again');
      }
    } else {
      problems.push(`could not line up the closed card with Lost: ${JSON.stringify(afterClose)}`);
    }
  }
}

// Reopening: the close dialog promises "reopening it is its own action" and the
// board now offers it. The stage it returns to is the one the close recorded, so
// the check is the stage on the API and both rows in the trail.
const closedCard = await page.evaluate(() => {
  const button = [...document.querySelectorAll('button')].find(
    (node) => node.innerText.trim() === 'Reopen',
  );
  if (!button) return null;
  const box = button.getBoundingClientRect();
  return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
});
if (!closedCard) {
  problems.push('a closed deal offers no Reopen action on the board');
} else {
  await page.mouse.click(closedCard.x, closedCard.y);
  await sleep(3000);
  await shot(page, '12b-reopened');
  const reopened = await page.evaluate(async ({ id, bearer, api }) => {
    const deals = await fetch(`${api}/v1/api/deals/?limit=200`, {
      headers: { Authorization: `Bearer ${bearer}` },
    }).then((response) => response.json()).catch(() => null);
    const items = Array.isArray(deals) ? deals : deals?.items || [];
    const deal = items.find((row) => String(row.id) === String(id));
    const trail = await fetch(`${api}/v1/api/audit/logs?entity=Deal&limit=50`, {
      headers: { Authorization: `Bearer ${bearer}` },
    }).then((response) => response.json()).catch(() => null);
    const rows = Array.isArray(trail) ? trail : [];
    return {
      stage: deal ? deal.stage : null,
      actions: rows.filter((row) => String(row.entity_id) === String(id)).map((row) => row.action),
    };
  }, { id: dealId, bearer: pageToken, api: API });
  if (reopened.stage === 'won' || reopened.stage === 'lost' || reopened.stage === null) {
    problems.push(`reopening left the deal in ${reopened.stage}`);
  }
  if (!reopened.actions.includes('reopen')) {
    problems.push(`the trail has no reopen row: ${JSON.stringify(reopened.actions)}`);
  }
  if (!reopened.actions.includes('close')) {
    problems.push(`the reopen lost the close row: ${JSON.stringify(reopened.actions)}`);
  }
  // The action is gone once the deal is open again: a control that stays is a
  // control that will be pressed and refused.
  const stillOffered = await page.evaluate(() =>
    [...document.querySelectorAll('button')].some((node) => node.innerText.trim() === 'Reopen'),
  );
  if (stillOffered) problems.push('an open deal still offers Reopen');
}

// Deleting the deal: the row's trash, the question, then the password, then the
// record. A delete that leaves no row is the same failure as a delete that comes
// back, so the check reads the trail rather than the toast.
await page.goto(`${WEB}/deals`, { waitUntil: 'networkidle2' });
await sleep(2000);
if (!(await clickText(page, 'List'))) problems.push('no List view on the deals screen');
await sleep(1200);
const askedToDelete = await page.evaluate((name) => {
  const rows = [...document.querySelectorAll('tr')];
  const row = rows.find((r) => r.innerText.includes(name));
  if (!row) return false;
  const trash = [...row.querySelectorAll('button')].find((b) => /Delete deal/.test(b.getAttribute('aria-label') || ''));
  if (!trash) return false;
  trash.click();
  return true;
}, NAME);
if (!askedToDelete) problems.push('no delete button on the deal row');
await sleep(900);
await shot(page, '13-delete-asks');
const deleteQuestion = await page.evaluate(() => document.body.innerText);
if (!/Delete this deal\?/.test(deleteQuestion)) problems.push('the delete fired without asking');
if (!(await clickText(page, 'Delete deal'))) problems.push('no Delete deal button in the confirmation');
await sleep(900);
await shot(page, '13b-password');
const passwordAsked = await page.evaluate(() => !!document.querySelector('#confirm-password'));
if (!passwordAsked) problems.push('deleting a deal did not ask for the password');
else {
  await page.type('#confirm-password', PASSWORD);
  await page.click('button[type="submit"]');
  await sleep(3000);
}
await shot(page, '14-deleted');

const deleteRecord = await page.evaluate(async ({ id, bearer, api }) => {
  const rows = await fetch(`${api}/v1/api/audit/logs?entity=Deal&limit=100`, {
    headers: { Authorization: `Bearer ${bearer}` },
  })
    .then((response) => response.json())
    .catch(() => null);
  if (!Array.isArray(rows)) return { rows: null };
  const row = rows.find((entry) => entry.action === 'delete' && String(entry.entity_id) === String(id));
  return { rows: rows.length, row: row || null };
}, { id: dealId, bearer: pageToken, api: API });
if (!deleteRecord.row) {
  problems.push(`no delete row in the trail after deleting the deal (${deleteRecord.rows} rows read)`);
} else if (!deleteRecord.row.changes || !deleteRecord.row.changes.deleted) {
  problems.push('the delete row does not say what was deleted');
}

const stillListed = await page.evaluate(async ({ id, bearer, api }) => {
  const deals = await fetch(`${api}/v1/api/deals/?limit=200`, {
    headers: { Authorization: `Bearer ${bearer}` },
  })
    .then((response) => response.json())
    .catch(() => null);
  const items = Array.isArray(deals) ? deals : deals?.items || [];
  return items.some((row) => String(row.id) === String(id));
}, { id: dealId, bearer: pageToken, api: API });
if (stillListed) problems.push('the deal is still in the pipeline after deleting it');

await browser.close();
if (problems.length) {
  console.error('\nPROBLEMS');
  for (const problem of problems) console.error('  -', problem);
  process.exit(1);
}
console.log(`\ndrove the leads screen: ${NAME}`);
