import { defineConfig } from "vite";
import { VitePWA } from "vite-plugin-pwa";

export default defineConfig({
  base: "/daily-news/",
  build: { target: "es2022", chunkSizeWarningLimit: 1500 },
  plugins: [
    VitePWA({
      registerType: "autoUpdate",
      injectRegister: false, // registered in main.ts so a new version reloads the app once
      includeAssets: ["icons/apple-touch-icon.png"],
      manifest: {
        name: "Daily News",
        short_name: "Daily News",
        description: "Daily AI, robotics and quantum news, plus an endless bank of lessons.",
        start_url: "/daily-news/",
        scope: "/daily-news/",
        display: "standalone",
        orientation: "portrait",
        background_color: "#0f172a",
        theme_color: "#0f172a",
        icons: [
          { src: "icons/icon-192.png", sizes: "192x192", type: "image/png" },
          { src: "icons/icon-512.png", sizes: "512x512", type: "image/png" },
          { src: "icons/icon-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
        ],
      },
      workbox: {
        // App shell is precached; data is not (it changes every few hours).
        globPatterns: ["**/*.{js,css,html,svg,png,woff2}"],
        globIgnores: ["data/**"],
        maximumFileSizeToCacheInBytes: 4 * 1024 * 1024, // mermaid chunks
        navigateFallback: "index.html",
        runtimeCaching: [
          {
            // data/**/*.json: network-first, cache fallback -> works offline
            urlPattern: ({ url }) => url.pathname.includes("/data/") && url.pathname.endsWith(".json"),
            handler: "NetworkFirst",
            options: {
              cacheName: "data",
              networkTimeoutSeconds: 5,
              expiration: { maxEntries: 1000, maxAgeSeconds: 60 * 60 * 24 * 60 },
            },
          },
          {
            // Wikimedia Commons figures shown in lessons
            urlPattern: ({ url }) => url.hostname === "upload.wikimedia.org",
            handler: "CacheFirst",
            options: {
              cacheName: "figures",
              expiration: { maxEntries: 300, maxAgeSeconds: 60 * 60 * 24 * 90 },
              cacheableResponse: { statuses: [0, 200] },
            },
          },
        ],
      },
    }),
  ],
});
