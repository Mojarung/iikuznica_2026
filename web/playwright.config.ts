import { defineConfig } from "@playwright/test";

const address = "http://127.0.0.1:5178";

export default defineConfig({
  testDir: "./tests",
  use: {
    baseURL: address,
    channel: process.env.PLAYWRIGHT_CHANNEL || undefined,
    viewport: { width: 360, height: 800 },
    isMobile: true,
    hasTouch: true,
    locale: "ru-RU",
  },
  webServer: {
    command: "node ./node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5178 --strictPort",
    url: address,
    reuseExistingServer: !process.env.CI,
  },
});
