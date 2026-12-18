/*
  Drive the Finance screen's invoice actions as a person would: move an invoice to
  another customer, and read the trail back.

  The customer delete refuses with "Void or reassign them before deleting the
  customer". This is the screen half of that sentence - until it existed the
  instruction pointed at something nobody could do without writing a PATCH.

  Nothing is seeded: the customers and the invoice are made through the API the
  page itself calls, then the move happens by clicking.
*/
import fs from 'node:fs';
import puppeteer from 'puppeteer-core';

const WEB = process.env.WEB_BASE || 'http://127.0.0.1:4180';
const API = process.env.API_BASE || 'http://127.0.0.1:8100';
const EMAIL = process.env.ADMIN_EMAIL || 'admin@example.com';
const PASSWORD = process.env.ADMIN_PASSWORD || 'harness_local_password_1';
const SHOTS = process.env.SHOT_DIR || '/tmp/invoice-shots';
fs.mkdirSync(SHOTS, { recursive: true });

const problems = [];
const shot = async (page, name) => {
  await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: false });
  console.log(`shot ${name}`);
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const clickText = async (page, text) =>
  page.evaluate((wanted) => {
    const nodes = [...document.querySelectorAll('button, a, [role="option"], [role="menuitem"], [role="button"]')];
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

// The API the page talks to is on its own port; the harness sets API_BASE from
// its API_PORT and this is the check that it set it somewhere that speaks JSON.
const apiSpeaksJson = await page.evaluate(async (api) => {
  try {
    const response = await fetch(`${api}/v1/api/health`);
    return { ok: response.status < 500, type: response.headers.get('content-type') || '' };
  } catch (error) {
    return { ok: false, type: String(error) };
  }
}, API);
if (!apiSpeaksJson.ok || !/json/.test(apiSpeaksJson.type)) {
  problems.push(`the driver's API base does not answer JSON: ${JSON.stringify(apiSpeaksJson)}`);
}

const pageToken = await page.evaluate(() => {
  const entry = Object.entries(localStorage).find(([key]) => /token/i.test(key));
  return entry ? String(entry[1]).replace(/^"|"$/g, '') : '';
});

// Moving an invoice to another customer: the control the customer delete's
// refusal assumes exists. Two customers and an invoice are made through the API
// so the screen has something real to move, then the move happens by clicking.
const setup = await page.evaluate(async ({ bearer, api }) => {
  const stamp = Date.now().toString().slice(-6);
  const post = (path, body) =>
    fetch(`${api}/v1/api${path}`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${bearer}`, 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then((response) => response.json());
  const from = await post('/contacts', { name: `Move From ${stamp}`, email: `from${stamp}@buyer.example` });
  const to = await post('/contacts', { name: `Move To ${stamp}`, email: `to${stamp}@buyer.example` });
  const invoice = await post('/finance/invoices', {
    contact_id: from.id,
    items: [{ description: 'Harness line', quantity: '1', unit_price: '1200.00' }],
  });
  return { from, to, invoice, stamp };
}, { bearer: pageToken, api: API });
if (!setup.invoice?.id) {
  problems.push(`could not make an invoice to move: ${JSON.stringify(setup).slice(0, 300)}`);
} else {
  await page.goto(`${WEB}/finance`, { waitUntil: 'networkidle2' });
  await sleep(2500);
  await shot(page, '15-invoices');

  // Radix opens on a real pointer event, not on a synthetic .click(), so the
  // button is found by its label and then clicked where it actually is.
  const triggerBox = await page.evaluate((invoiceId) => {
    const trigger = [...document.querySelectorAll('button')].find((b) =>
      new RegExp(`Actions for invoice ${invoiceId}$`).test(b.getAttribute('aria-label') || ''),
    );
    if (!trigger) return null;
    const box = trigger.getBoundingClientRect();
    return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
  }, setup.invoice.id);
  if (!triggerBox) problems.push('no actions menu on the invoice row');
  else await page.mouse.click(triggerBox.x, triggerBox.y);
  await sleep(700);
  if (!(await clickText(page, 'Move to another customer'))) {
    problems.push('the invoice actions menu has no "Move to another customer"');
  } else {
    await sleep(700);
    await shot(page, '16-move-dialog');
    const dialogText = await page.evaluate(() => document.body.innerText);
    if (!/Move to another customer/.test(dialogText)) problems.push('the move dialog did not open');
    await page.type('#move-customer-search', setup.to.name, { delay: 20 });
    await sleep(1500);
    const optionBox = await page.evaluate((name) => {
      const option = [...document.querySelectorAll('button')].find(
        (b) => b.innerText.trim().startsWith(name) && b.className.includes('w-full'),
      );
      if (!option) return null;
      const box = option.getBoundingClientRect();
      return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
    }, setup.to.name);
    if (!optionBox) problems.push('the move dialog found no customer to pick');
    else await page.mouse.click(optionBox.x, optionBox.y);
    await sleep(500);
    if (!(await clickText(page, 'Move invoice'))) problems.push('no Move invoice button in the dialog');
    await sleep(2500);
    await shot(page, '17-moved');

    const moved = await page.evaluate(async ({ id, bearer, api }) => {
      const invoices = await fetch(`${api}/v1/api/finance/invoices?limit=100`, {
        headers: { Authorization: `Bearer ${bearer}` },
      })
        .then((response) => response.json())
        .catch(() => null);
      const items = Array.isArray(invoices) ? invoices : invoices?.items || [];
      const invoice = items.find((row) => String(row.id) === String(id));
      const trail = await fetch(`${api}/v1/api/audit/logs?entity=Invoice&limit=100`, {
        headers: { Authorization: `Bearer ${bearer}` },
      })
        .then((response) => response.json())
        .catch(() => null);
      const row = Array.isArray(trail)
        ? trail.find((entry) => entry.action === 'reassign' && String(entry.entity_id) === String(id))
        : null;
      return { contact: invoice ? invoice.contact_id : null, reassigned: Boolean(row) };
    }, { id: setup.invoice.id, bearer: pageToken, api: API });

    if (String(moved.contact) !== String(setup.to.id)) {
      problems.push(`the invoice still belongs to ${moved.contact}, not ${setup.to.id}`);
    }
    if (!moved.reassigned) problems.push('the move left no reassign row in the trail');
  }
}


// The register after a customer is deleted: the invoice stays, and the screen
// says who it was for. The API half of this was 500 on the row and 200 with the
// row missing; a person's screen is what this checks.
const orphan = await page.evaluate(async ({ api, bearer, password }) => {
  const auth = { Authorization: `Bearer ${bearer}`, 'Content-Type': 'application/json' };
  const stamp = Date.now();
  const makeCustomer = (name) =>
    fetch(`${api}/v1/api/contacts`, {
      method: 'POST',
      headers: auth,
      body: JSON.stringify({ name, email: `${name.toLowerCase().replace(/\W+/g, '')}${stamp}@example.com` }),
    }).then((r) => r.json());
  const customer = await makeCustomer('Leaving Soon');
  if (!customer?.id) return { error: `could not create the customer: ${JSON.stringify(customer)}` };
  const invoice = await fetch(`${api}/v1/api/finance/invoices`, {
    method: 'POST',
    headers: auth,
    body: JSON.stringify({
      contact_id: customer.id,
      items: [{ description: 'Orphan check', quantity: '1', unit_price: '100.00' }],
    }),
  }).then((r) => r.json());
  if (!invoice?.id) return { error: `could not create the invoice: ${JSON.stringify(invoice)}` };
  const removed = await fetch(`${api}/v1/api/contacts/${customer.id}`, {
    method: 'DELETE',
    headers: { ...auth, 'X-Confirm-Password': password },
  });
  return { customerId: customer.id, name: customer.name, invoiceId: invoice.id, deleteStatus: removed.status };
}, { api: API, bearer: pageToken, password: PASSWORD });

if (orphan.error) {
  problems.push(orphan.error);
} else {
  if (orphan.deleteStatus >= 400) {
    problems.push(`deleting a customer with an invoice answered ${orphan.deleteStatus}`);
  }
  await page.goto(`${WEB}/finance`, { waitUntil: 'networkidle2' });
  await sleep(2500);
  await shot(page, '18-register-after-delete');
  const onScreen = await page.evaluate((name) => document.body.innerText.includes(name), orphan.name);
  if (!onScreen) {
    problems.push(`the register does not show the invoice of the deleted customer ${orphan.name}`);
  }
}

// "Send via Email" sends the invoice, not a template about it. The screen used
// to queue a template with no attachment, so the customer got an email saying
// "here is your invoice" with no invoice. What is asserted is the request the
// page makes, because the harness has no mail provider to deliver one.
await page.goto(`${WEB}/finance`, { waitUntil: 'networkidle2' });
await sleep(2500);
const sendRequests = [];
page.on('request', (request) => {
  const url = request.url();
  if (url.includes('/send-email')) sendRequests.push(url);
});

const sendOpened = await page.evaluate(() => {
  const triggers = [...document.querySelectorAll('button')].filter((node) =>
    /^Actions for invoice/.test(node.getAttribute('aria-label') || ''),
  );
  if (!triggers.length) return false;
  const box = triggers[0].getBoundingClientRect();
  triggers[0].dataset.driverBox = `${box.x + box.width / 2},${box.y + box.height / 2}`;
  return true;
});
if (!sendOpened) {
  problems.push('the register has no invoice actions menu to send from');
} else {
  const box = await page.evaluate(() => {
    const trigger = [...document.querySelectorAll('button')].find(
      (node) => /^Actions for invoice/.test(node.getAttribute('aria-label') || ''),
    );
    const [x, y] = trigger.dataset.driverBox.split(',').map(Number);
    return { x, y };
  });
  await page.mouse.click(box.x, box.y);
  await sleep(700);
  if (!(await clickText(page, 'Send via Email'))) {
    problems.push('the invoice actions menu has no "Send via Email"');
  } else {
    await sleep(700);
    await shot(page, '19-send-email-dialog');
    await page.type('#email-recipient', 'buyer@example.com', { delay: 20 });
    if (!(await clickText(page, 'Send'))) problems.push('the email dialog has no Send button');
    await sleep(2500);
    await shot(page, '20-email-request');
    const invoiceSend = sendRequests.find((url) => /\/finance\/invoices\/\d+\/send-email/.test(url));
    const queuedSend = sendRequests.find((url) => /\/email\/send-email/.test(url));
    if (!invoiceSend) {
      problems.push(`"Send via Email" did not call the invoice route: ${JSON.stringify(sendRequests)}`);
    }
    if (queuedSend) {
      problems.push('"Send via Email" still queues a template instead of sending the document');
    }
  }
}

await browser.close();
if (problems.length) {
  console.error('\nPROBLEMS');
  for (const problem of problems) console.error('  -', problem);
  process.exit(1);
}
console.log('\ndrove the invoice actions');
