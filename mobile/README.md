# Kura for Android

A Capacitor 8 shell around the same web UI as the desktop app (`../web`, static export). The phone keeps its own SQLite copy of the library (including the full text, so it reads offline), queues what you save offline, and syncs with the PC when both are on the same Wi-Fi, like Anki.

- Share sheet: Kura appears when you share a link (text/plain) from YouTube or a browser. Plugin: `@capgo/capacitor-share-target` 9 (its major version tracks Capacitor and it retains a share received before the UI starts).
- Storage: `@capacitor-community/sqlite` (tables `items`, `spaces`, `content`, `queue`, `meta`).
- Pairing: `@capacitor-mlkit/barcode-scanning` reads the QR (Google's scanner module; installed on first use if missing) and `@capacitor/device` names the device.
- Discovery: `@devioarts/capacitor-mdns` (Android `NsdManager`) finds the PC's `_kura._tcp` service. `@capacitor/app` and `@capacitor/network` trigger syncs.
- Link preview: title, image and author are read from the page (Open Graph, Twitter card, YouTube oEmbed) when you save a link; no AI.
- HTTP: `CapacitorHttp` is enabled in `capacitor.config.json`, so `fetch` goes through native HTTP: no mixed-content or CORS block from the `https://localhost` WebView. The Android manifest allows cleartext HTTP to the PC (`scripts/patch-android.mjs`). The traffic is not encrypted, so sync only on a Wi-Fi you trust.

## Inbox and Spaces

Spaces are groups you make by hand; a link can be in several, and a link in none is in the Inbox. Deleting a space never deletes links. Tags stay automatic and separate.

When you share a link to Kura it is saved first, then a sheet lists your spaces (with a field for a new one). Done adds the link to the chosen ones; closing the sheet leaves it in the Inbox. This works offline: space changes wait in the queue like shared links, and on sync the PC has the last word.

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

`mobile/android/` is generated; `npm run sync` re-applies the manifest patch (share intent filter, cleartext HTTP, permissions and scanner module), and the patch is safe to repeat.

## Pair with the PC

1. Connect the PC and the phone to the same Wi-Fi and start Kura on the PC. On Windows, allow it on private networks only.
2. In Kura on the PC open Devices and press Pair a device. The QR holds a one-time code that expires after 5 minutes.
3. In the Kura app on the phone open Settings, press Scan QR and allow the camera. The app pairs and syncs right away.

Repeat for each phone or tablet; unpair one from the same Devices section. If scanning is not possible, Settings > Advanced takes the PC address and a device token by hand.

While pairing, each address in the QR must first prove it is the PC with the key the QR carries (never sent over the network), so only that address gets the one-time code; a QR from an older desktop app has no key and is refused, so update the desktop app. Before sending its token to an address it found on the Wi-Fi or read from the QR, the app asks the PC to prove it is the paired one; an address that cannot is skipped (the proof is tied to the address dialed, so another machine cannot relay it). It asks again before every use, never once per session. An address typed by hand under Advanced is trusted as typed. A phone paired with an earlier build has to scan the QR again. Traffic is plain HTTP, so sync only on a Wi-Fi you trust.

From then on the app finds the PC even if its IP changes, and syncs when you open or return to it, when the network comes back, every 60 seconds while it is open, and after a shared link. Sync is still there as a button. Links saved away from home wait in the queue.

## Permissions

| Permission | Used for |
| --- | --- |
| `INTERNET` | Talking to the PC and reading link previews |
| `ACCESS_NETWORK_STATE` | Syncing when the network comes back |
| `ACCESS_WIFI_STATE`, `CHANGE_WIFI_MULTICAST_STATE` | Finding the PC on the Wi-Fi (mDNS) |
| `CAMERA` | Scanning the pairing QR |
