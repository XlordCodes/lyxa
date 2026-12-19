// Look at the thread: the photo a customer sent, the voice note, the file that
// was too large, and the one that could not be retrieved.
const puppeteer = require('puppeteer-core')

const SHOT_DIR = '/downloads/inbound-media'

;(async () => {
  const browser = await puppeteer.launch({
    executablePath: '/usr/bin/google-chrome',
    args: ['--no-sandbox', '--disable-dev-shm-usage'],
    defaultViewport: { width: 1440, height: 900 },
  })
  const page = await browser.newPage()
  const problems = []
  page.on('console', (m) => { if (m.type() === 'error') problems.push(m.text()) })
  page.on('pageerror', (e) => problems.push(String(e)))

  await page.goto('http://localhost:4173/login', { waitUntil: 'networkidle2' })
  await page.type('input[type=email]', 'admin@example.com')
  await page.type('input[type=password]', 'harness_local_password_1')
  await Promise.all([
    page.waitForNavigation({ waitUntil: 'networkidle2' }).catch(() => {}),
    page.click('button[type=submit]'),
  ])

  await page.goto('http://localhost:4173/inbox?thread=19', { waitUntil: 'networkidle2' })
  await new Promise((r) => setTimeout(r, 3500))

  const image = await page.$('img[data-inbound-image]')
  const audio = await page.$('audio[data-inbound-audio]')
  const failed = await page.$('[data-media-state="failed"]')
  const tooLarge = await page.$('[data-media-state="too_large"]')
  console.log('image element:', Boolean(image), 'audio:', Boolean(audio),
    'failed text:', Boolean(failed), 'too large text:', Boolean(tooLarge))

  if (image) {
    const box = await image.boundingBox()
    console.log('image box:', JSON.stringify(box))
    const loaded = await page.evaluate((el) => el.complete && el.naturalWidth > 0, image)
    console.log('image loaded with pixels:', loaded, await page.evaluate((el) => el.naturalWidth, image))
  }
  if (failed) console.log('failed says:', await page.evaluate((el) => el.textContent, failed))
  if (tooLarge) console.log('too large says:', await page.evaluate((el) => el.textContent, tooLarge))

  await page.screenshot({ path: `${SHOT_DIR}/01-thread-media-1440.png`, fullPage: false })

  // The thread at 640, where a bubble is narrow.
  await page.setViewport({ width: 640, height: 900 })
  await new Promise((r) => setTimeout(r, 900))
  await page.screenshot({ path: `${SHOT_DIR}/02-thread-media-640.png` })

  console.log('console problems:', problems.slice(0, 6))
  await browser.close()
})().catch((e) => { console.error('driver failed:', e); process.exit(1) })
