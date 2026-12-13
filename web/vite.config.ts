import { defineConfig } from 'vite'
export default defineConfig({
  build: {
    outDir: '../jarvis/static',
    emptyOutDir: true,
    license: { fileName: 'THIRD_PARTY.md' },
  },
})
