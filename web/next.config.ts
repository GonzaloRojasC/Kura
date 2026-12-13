import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Static export: the desktop app (Tauri) and the Android app (Capacitor) load `out/`.
  output: "export",
  images: { unoptimized: true },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
