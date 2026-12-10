import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // The default corner sits on the sidebar's account chip.
  devIndicators: { position: "bottom-right" },
  // The playground's preview iframe has an opaque (null) origin, so the module
  // scripts it loads from here are cross-origin. Public copies of open-source
  // libraries (scripts/build-playground-runtime.mjs). docs/specs/Playground.md §4.
  async headers() {
    return [
      {
        source: "/playground-runtime/:path*",
        headers: [{ key: "Access-Control-Allow-Origin", value: "*" }],
      },
    ];
  },
};

export default nextConfig;
