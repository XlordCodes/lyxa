import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'
import path from 'path'

/**
 * The frontend's own test run.
 *
 * There was no test runner at all: CI linted and built the app, which proves it
 * compiles, not that it can be used. This is the smallest harness that can hold
 * an accessibility check - jsdom for a DOM, React Testing Library to render into
 * it, and axe-core to look at what came out.
 */
export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: { '@': path.resolve(__dirname, './src') },
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    include: ['src/**/*.test.{ts,tsx}'],
  },
})
