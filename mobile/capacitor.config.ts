import type { CapacitorConfig } from "@capacitor/cli";

/**
 * The app is a native shell around the hosted Coedit web app, so every web release reaches phones
 * at once and the editors (TipTap, Sheets, Excalidraw) are the same code. Set COEDIT_URL to the
 * production origin (https only) before `npx cap sync`. Without it the app opens the bundled
 * page in www/, which says the server is not configured.
 */
const raw = process.env.COEDIT_URL?.trim();
let origin: URL | null = null;
if (raw) {
  origin = new URL(raw);
  if (origin.protocol !== "https:" && origin.hostname !== "localhost" && !/^10\.0\.2\.2$/.test(origin.hostname)) {
    throw new Error("COEDIT_URL must be an https:// address (http only for localhost / the Android emulator).");
  }
}

const config: CapacitorConfig = {
  appId: "app.coedit.mobile",
  appName: "Coedit",
  webDir: "www",
  ...(origin
    ? {
        server: {
          url: origin.origin,
          // Only the Coedit origin may load inside the app; any other link opens in the system browser.
          allowNavigation: [origin.hostname],
          cleartext: origin.protocol === "http:",
        },
      }
    : {}),
  ios: { contentInset: "never", backgroundColor: "#ffffff" },
  android: { allowMixedContent: false },
  plugins: {
    SplashScreen: { launchAutoHide: true, launchShowDuration: 800 },
    Keyboard: { resize: "body" },
  },
};

export default config;
