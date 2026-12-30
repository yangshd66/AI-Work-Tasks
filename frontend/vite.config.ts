/// <reference types="vitest/config" />
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  publicDir: false,
  // Vitest: ``src/**/*.test.ts`` (page mounts run under jsdom via the per-file comment; the legacy
  // shell regression test builds its own jsdom window so it can read the script from disk).
  test: { include: ['src/**/*.test.ts'] },
  // Library mode does not inline NODE_ENV by default. A standalone WebView
  // has no Node process global, so compile production runtime explicitly.
  define: {
    'process.env.NODE_ENV': JSON.stringify('production'),
    __VUE_OPTIONS_API__: true,
    __VUE_PROD_DEVTOOLS__: false,
    __VUE_PROD_HYDRATION_MISMATCH_DETAILS__: false
  },
  build: {
    // One local script until the legacy shell is migrated. No CDN, no runtime
    // template compiler; the existing strict local CSP continues to apply.
    target: ['safari15', 'chrome100'],
    outDir: fileURLToPath(new URL('../ai_work_tasks/web', import.meta.url)),
    emptyOutDir: false,
    sourcemap: false,
    lib: {
      entry: fileURLToPath(new URL('./src/app/legacyBridge.ts', import.meta.url)),
      name: 'AIWFrontend',
      formats: ['iife'],
      fileName: () => 'aiw-frontend.js'
    },
    rollupOptions: { output: { inlineDynamicImports: true } }
  }
})
