# Kura for Android

A Capacitor 8 shell around the same web UI as the desktop app (`../web`, static export). The phone keeps its own SQLite copy of the library (light fields only; the full text stays on the PC), queues what you save offline, and syncs with the PC over Tailscale, like Anki.

- Share sheet: Kura appears when you share a link (text/plain) from YouTube or a browser. Plugin: `@capgo/capacitor-share-target` 9 (its major version tracks Capacitor and it retains a share received before the UI starts).
- Storage: `@capacitor-community/sqlite` (tables `items`, `queue`, `meta`).
- HTTP: `CapacitorHttp` is enabled in `capacitor.config.json`, so `fetch` goes through native HTTP: no mixed-content or CORS block from the `https://localhost` WebView. The Android manifest allows cleartext HTTP to the PC (`scripts/patch-android.mjs`); Tailscale encrypts the link.

## Requirements

- Node.js 22 or newer (Capacitor 8; Capacitor 9 would need Node 24).
- JDK 21 (`JAVA_HOME` pointing at it) and the Android SDK (install Android Studio and finish its first-run wizard; it installs the SDK and sets up `ANDROID_HOME`).
- A phone with USB debugging, or an emulator.

## Build and install

```sh
# 1. build the web UI
cd web && npm install && npm run build

# 2. create the Android project (first time only) and sync the web build into it
cd ../mobile && npm install
npm run add:android      # first time: cap add android + manifest patch
npm run sync             # every later web build: cap sync android + manifest patch

# 3. build the APK
cd android
./gradlew assembleDebug  # app/build/outputs/apk/debug/app-debug.apk
# Needs JAVA_HOME = the JDK 21 folder. android/gradle.properties sets
# android.overridePathCheck=true because this repo sits under a non-ASCII path.

# 4. install (USB debugging on)
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

Or open `mobile/android` in Android Studio and press Run.

`mobile/android/` is generated; `npm run sync` re-applies the manifest patch (share intent filter and cleartext HTTP), and the patch is safe to repeat.

## Pair with the PC

1. Install Tailscale on the PC and on the phone and sign in to the same account.
2. On the PC set `KURA_SYNC_HOST` to the PC's Tailscale IP (`tailscale ip -4`) and start `kura-server`, so it also listens on `http://<that IP>:8765`.
3. On the PC run `kura-server token` and copy the device token.
4. In the Kura app open Settings, enter the PC address (`100.x.y.z`, the port defaults to 8765) and the token, press Test connection, then Save. The app syncs right away.

From then on: share a link to Kura from any app (it is saved on the phone and synced at once if the PC is reachable), press Sync, or just open the app. Links saved offline wait in the queue and are pushed on the next sync.
