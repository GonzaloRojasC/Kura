import type { MetadataRoute } from "next";

/**
 * Installing the app on Android registers it as a share target, so Kura shows
 * up in the system "Share" sheet. Shared content opens /share as query params.
 */
export default function manifest(): MetadataRoute.Manifest {
  return {
    id: "/",
    name: "Kura",
    short_name: "Kura",
    description: "Your personal library of shared links.",
    start_url: "/",
    scope: "/",
    display: "standalone",
    background_color: "#111827",
    theme_color: "#111827",
    icons: [
      { src: "/icon-192.png", sizes: "192x192", type: "image/png" },
      { src: "/icon-512.png", sizes: "512x512", type: "image/png" },
    ],
    share_target: {
      action: "/share",
      method: "GET",
      params: { title: "title", text: "text", url: "url" },
    },
  };
}
