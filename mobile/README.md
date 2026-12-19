# Coedit mobile (Capacitor)

A native iOS and Android app that wraps the hosted Coedit web app. It is not a separate codebase: the
editors, Council and settings are the web app, so a web release reaches phones immediately. Users sign
in with their normal Coedit account. The session cookie lives inside the app's web view.

## Build

```bash
cd mobile
npm install
export COEDIT_URL=https://your-coedit-host      # https only (http only for localhost / 10.0.2.2)
npx cap sync
npx cap open android     # Android Studio: run, or Build > Generate Signed Bundle
npx cap open ios         # Xcode on a Mac: set the signing team, run or Archive
```

`COEDIT_URL` is read at sync time and baked into the app. Without it the app opens `www/index.html`,
which says no server is configured.

## What is in the repo

- `capacitor.config.ts`: app id `app.coedit.mobile`, the server address, and navigation limited to the Coedit host.
- `android/`, `ios/`: the generated native projects. Build output, signing keys and per-machine files are git-ignored.
- `www/`: the page shown when no server address is set.

## Not done yet

- Store listings: app icons and splash art, signing keys, privacy answers, review notes. Apple may reject an
  app that is only a website, so a few native features (push, share and file import, biometric unlock) are planned.
- Native token sign-in screen: the backend side is PR #47 (`/api/auth/mobile/*`). The web view signs in with
  the cookie today.
- Phone-width polish for Sheets and the Council survey tables.
- Real-device testing. Nothing here has been run on a phone or in an emulator.
