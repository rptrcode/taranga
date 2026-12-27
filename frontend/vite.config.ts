import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import { VitePWA } from "vite-plugin-pwa";

export default defineConfig({
  plugins: [
    react(),
    VitePWA({
      strategies: "injectManifest",
      srcDir: "src",
      filename: "sw.ts",
      registerType: "prompt",
      injectRegister: false,
      manifestFilename: "manifest.webmanifest",
      manifest: {
        name: "ತರಂಗ — Taranga",
        short_name: "ತರಂಗ",
        description: "All India Radio Kannada broadcast schedules, archive player, and live radio.",
        start_url: "/",
        scope: "/",
        display: "standalone",
        display_override: ["standalone", "minimal-ui"],
        orientation: "any",
        theme_color: "#0f3d3e",
        background_color: "#082428",
        icons: [
          {
            src: "/static/icons/taranga-192.png?v=4",
            sizes: "192x192",
            type: "image/png",
            purpose: "any",
          },
          {
            src: "/static/icons/taranga-192.png?v=4",
            sizes: "192x192",
            type: "image/png",
            purpose: "maskable",
          },
          {
            src: "/static/icons/taranga-512.png?v=4",
            sizes: "512x512",
            type: "image/png",
            purpose: "any",
          },
          {
            src: "/static/icons/taranga-512.png?v=4",
            sizes: "512x512",
            type: "image/png",
            purpose: "maskable",
          },
          {
            src: "/static/icons/taranga-icon.svg?v=4",
            sizes: "any",
            type: "image/svg+xml",
            purpose: "any",
          },
        ],
      },
      injectManifest: {
        globPatterns: ["**/*.{js,css,html,ico,png,svg,webmanifest}"],
      },
    }),
  ],
  server: {
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:8069",
      "/archive": "http://127.0.0.1:8069",
      "/data": "http://127.0.0.1:8069",
      "/feeds": "http://127.0.0.1:8069",
      "/static/icons": "http://127.0.0.1:8069",
    },
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
    sourcemap: false,
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: "./src/tests/setup.ts",
  },
});
