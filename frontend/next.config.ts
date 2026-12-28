import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  /* config options here */
  // Local dev runs on 127.0.0.1 (Spotify's redirect rules; one cookie site with the API).
  allowedDevOrigins: ["127.0.0.1"],
  cacheComponents: true,
  partialPrefetching: true,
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
