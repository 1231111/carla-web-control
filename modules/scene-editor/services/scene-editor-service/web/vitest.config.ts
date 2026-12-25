import { defineConfig } from 'vitest/config'
import type { Plugin } from 'vite'
import vue from '@vitejs/plugin-vue'

// Components run in Vue's custom renderer, so compile their normal client render functions.
const componentPlugin = vue()
const transform = componentPlugin.transform as (this: unknown, code: string, id: string, options?: { ssr?: boolean }) => unknown
componentPlugin.transform = function (code, id, options) { return transform.call(this, code, id, { ...options, ssr: false }) } as Plugin['transform']

export default defineConfig({
  plugins: [componentPlugin],
  test: {
    environment: 'node',
    include: ['src/**/*.test.ts'],
    restoreMocks: true,
    unstubGlobals: true,
  },
})
