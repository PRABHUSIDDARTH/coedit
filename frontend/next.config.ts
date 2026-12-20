import type { NextConfig } from "next";
import { parseCspMode, securityHeaders } from "./src/lib/security-headers";

const nextConfig: NextConfig = {
  // Self-contained server for the Docker image (see Dockerfile).
  output: "standalone",
  // Do not send "X-Powered-By: Next.js": it tells a scanner which framework (and so which advisories) to try.
  poweredByHeader: false,
  // Next writes an AGENTS.md into the app folder on `dev`; the repo already has one at the root.
  agentRules: false,
  // pptxgenjs (.pptx export) imports node:fs / node:https for its Node-only paths. Never reached in the browser, so resolve them to nothing there.
  webpack(config, { isServer, webpack }) {
    if (!isServer) {
      config.plugins.push(new webpack.NormalModuleReplacementPlugin(/^node:(fs|https)$/, (r: { request: string }) => { r.request = r.request.replace(/^node:/, ""); }));
      config.resolve.fallback = { ...config.resolve.fallback, fs: false, https: false };
    }
    return config;
  },
  // Dev only: Next blocks dev resources (HMR) requested from a host other than localhost, which stalls
  // hydration when the app is opened on 127.0.0.1 (a separate cookie jar, handy for a second user).
  allowedDevOrigins: ["127.0.0.1"],
  // Not applied to /api: the proxied API responses carry their own headers (downloads set a sandbox CSP).
  // CSP_MODE (build time): enforce (default) | report-only | off. HSTS is opt-in at build time (ENABLE_HSTS=1) because it must only be sent over HTTPS.
  async headers() {
    return [
      {
        source: "/((?!api/).*)",
        headers: securityHeaders({
          production: process.env.NODE_ENV === "production",
          syncUrl: process.env.NEXT_PUBLIC_SYNC_URL,
          hsts: process.env.ENABLE_HSTS === "1",
          cspMode: parseCspMode(process.env.CSP_MODE),
        }),
      },
    ];
  },
};

export default nextConfig;
