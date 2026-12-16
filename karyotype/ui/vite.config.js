import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// Built into the platform's web server under /karyoai/, so asset paths are relative.
// Dev server: http://localhost:5173, with the platform's proxy paths forwarded to the local services.
const forward = (target, prefix) => ({ target, changeOrigin: true, rewrite: p => p.slice(prefix.length) });
export default defineConfig({
  base: './',
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/karyotype': { target: process.env.VITE_BACKEND || 'http://localhost:8080', changeOrigin: true },
      '/session-logger': forward(process.env.VITE_LOGGER || 'http://localhost:8002', '/session-logger'),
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
