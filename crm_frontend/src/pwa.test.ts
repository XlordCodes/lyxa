// src/pwa.test.ts
/**
 * The installable app, proved served rather than merely present.
 *
 * A manifest and a service worker in the source tree prove nothing: they have to
 * be reachable at the paths the browser asks for, with the right content types,
 * or the install prompt never appears and the shell is never cached. So this
 * serves the same directory the build copies to the web root and asks for them
 * the way a browser would, then reads the two files that have to point at them.
 */
import { createServer, type Server } from 'node:http'
import { readFileSync, existsSync } from 'node:fs'
import { extname, join, resolve } from 'node:path'

import { afterAll, beforeAll, describe, expect, it } from 'vitest'

const ROOT = resolve(__dirname, '..')
const PUBLIC = join(ROOT, 'public')

const TYPES: Record<string, string> = {
  '.webmanifest': 'application/manifest+json',
  '.json': 'application/json',
  '.js': 'text/javascript',
  '.png': 'image/png',
  '.html': 'text/html',
  '.svg': 'image/svg+xml',
}

let server: Server
let base = ''

beforeAll(async () => {
  server = createServer((request, response) => {
    const path = (request.url || '/').split('?')[0]
    // index.html comes from the project root; everything else from public/, which
    // is exactly what vite copies into the served directory.
    const file = path === '/' || path === '/index.html' ? join(ROOT, 'index.html') : join(PUBLIC, path)
    if (!file.startsWith(ROOT) || !existsSync(file)) {
      response.statusCode = 404
      response.end('not found')
      return
    }
    response.setHeader('content-type', TYPES[extname(file)] || 'application/octet-stream')
    response.end(readFileSync(file))
  })
  await new Promise<void>((done) => server.listen(0, '127.0.0.1', done))
  const address = server.address()
  base = `http://127.0.0.1:${typeof address === 'object' && address ? address.port : 0}`
})

afterAll(async () => {
  await new Promise<void>((done) => server.close(() => done()))
})

describe('the installable app', () => {
  it('serves a manifest that would make the browser offer to install it', async () => {
    const res = await fetch(`${base}/manifest.webmanifest`)

    expect(res.status).toBe(200)
    expect(res.headers.get('content-type')).toContain('manifest')
    const manifest = await res.json()
    expect(manifest.name).toBeTruthy()
    expect(manifest.short_name).toBeTruthy()
    expect(manifest.display).toBe('standalone')
    expect(manifest.start_url).toBe('/')

    const sizes = manifest.icons.map((icon: { sizes: string }) => icon.sizes)
    expect(sizes).toContain('192x192')
    expect(sizes).toContain('512x512')
    expect(manifest.icons.some((icon: { purpose?: string }) => icon.purpose === 'maskable')).toBe(true)

    // Every icon the manifest names has to be there, or the install fails at the
    // last step and says nothing useful about why.
    for (const icon of manifest.icons) {
      const iconRes = await fetch(`${base}${icon.src}`)
      expect(iconRes.status, icon.src).toBe(200)
      expect(iconRes.headers.get('content-type')).toContain('image/png')
    }
  })

  it('serves a service worker that caches the shell and leaves the API alone', async () => {
    const res = await fetch(`${base}/sw.js`)

    expect(res.status).toBe(200)
    expect(res.headers.get('content-type')).toContain('javascript')
    const source = await res.text()
    expect(source).toContain("addEventListener('fetch'")
    expect(source).toContain("addEventListener('install'")
    // Data is never answered from the cache: an API response from yesterday is
    // worse than an error that says the connection is gone.
    expect(source).toContain("startsWith('/v1/')")
  })

  it('points the page at the manifest and registers the worker in production only', () => {
    const html = readFileSync(join(ROOT, 'index.html'), 'utf8')
    expect(html).toContain('rel="manifest"')
    expect(html).toContain('/manifest.webmanifest')
    expect(html).toContain('name="theme-color"')

    const entry = readFileSync(join(ROOT, 'src/main.tsx'), 'utf8')
    expect(entry).toContain("serviceWorker.register('/sw.js')")
    expect(entry).toContain('import.meta.env.PROD')
  })
})
