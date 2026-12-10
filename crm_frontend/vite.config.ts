import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import path from 'path'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  build: {
    // The app shipped as one 1.35 MB chunk, so any change invalidated the
    // whole download. Split the parts that change for different reasons.
    rollupOptions: {
      output: {
        manualChunks: {
          react: ['react', 'react-dom', 'react-router-dom'],
          data: [
            '@tanstack/react-query',
            '@tanstack/react-table',
            'axios',
            'zod',
            'react-hook-form',
            '@hookform/resolvers',
          ],
          editor: ['@tiptap/react', '@tiptap/starter-kit', '@tiptap/extension-link'],
        },
      },
    },
  },
})
