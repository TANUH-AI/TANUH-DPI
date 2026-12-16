import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// Built into the platform's web server under /balasuraksha/, so asset paths are relative.
// Dev server: http://localhost:5174. /malnutrition is proxied to the backend (default http://localhost:8000, started with
// MAL_ROOT_PATH=/malnutrition) and /session-logger to the platform's logger (default http://localhost:8002).
const target = process.env.VITE_BACKEND || 'http://localhost:8000';
const logger = process.env.VITE_LOGGER || 'http://localhost:8002';
export default defineConfig({
  base: './',
  plugins: [react()],
  server: {
    port: 5174,
    proxy: {
      '/malnutrition': { target, changeOrigin: true, timeout: 300000, proxyTimeout: 300000 },
      '/session-logger': { target: logger, changeOrigin: true, rewrite: p => p.slice('/session-logger'.length) },
    },
  },
  // Two entries: index.html (the stand-alone page) and src/embed.jsx, which the platform page imports as assets/embed.js (mount()).
  build: {
    outDir: 'dist',
    sourcemap: false,
    rollupOptions: {
      input: { index: 'index.html', embed: 'src/embed.jsx' },
      preserveEntrySignatures: 'exports-only',
      output: { entryFileNames: c => (c.name === 'embed' ? 'assets/embed.js' : 'assets/[name]-[hash].js') },
    },
  },
});
