import { defineConfig } from 'vitest/config'

// Merged into the config that `ng test` generates
export default defineConfig({
  test: {
    // Undo every vi.spyOn and vi.stubGlobal before each test
    restoreMocks: true,
    unstubGlobals: true,
  },
})
