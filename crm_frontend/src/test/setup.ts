import '@testing-library/jest-dom/vitest'
import { afterEach } from 'vitest'
import { cleanup } from '@testing-library/react'

/*
  jsdom has no layout and no observers. Radix's menus and selects ask for both
  the moment they mount, so without these stubs every test fails on a browser
  feature the component is entitled to.
*/
if (!window.matchMedia) {
  window.matchMedia = ((query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addListener: () => {},
    removeListener: () => {},
    addEventListener: () => {},
    removeEventListener: () => {},
    dispatchEvent: () => false,
  })) as unknown as typeof window.matchMedia
}

class _Observer {
  observe() {}
  unobserve() {}
  disconnect() {}
  takeRecords() {
    return []
  }
}
;(window as unknown as Record<string, unknown>).ResizeObserver ??= _Observer
;(window as unknown as Record<string, unknown>).IntersectionObserver ??= _Observer

afterEach(() => {
  cleanup()
})
