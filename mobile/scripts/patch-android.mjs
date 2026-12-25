// Run after `npx cap add android` (and safe to re-run): makes the generated
// Android project receive shared links, find the PC on the Wi-Fi and talk plain HTTP to it.
//  - adds the share-sheet intent filter (ACTION_SEND, text/plain) to MainActivity
//  - allows cleartext HTTP (the PC API is http://<lan ip>:8765 on the home Wi-Fi)
//  - adds the permissions for discovery, reconnect detection and the QR scanner
//  - asks Play services to preinstall the QR scanner module
import { readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const SHARE_FILTER = `
            <intent-filter>
                <action android:name="android.intent.action.SEND" />
                <category android:name="android.intent.category.DEFAULT" />
                <data android:mimeType="text/plain" />
            </intent-filter>
`;

const PERMISSIONS = ["ACCESS_NETWORK_STATE", "ACCESS_WIFI_STATE", "CHANGE_WIFI_MULTICAST_STATE", "CAMERA"];

const SCANNER_MODULE = `    <meta-data android:name="com.google.mlkit.vision.DEPENDENCIES" android:value="barcode_ui" />
`;

export function patchManifest(xml) {
  let out = xml;
  if (!out.includes("android.intent.action.SEND")) {
    out = out.replace("</activity>", `${SHARE_FILTER}        </activity>`);
  }
  if (!out.includes("usesCleartextTraffic")) {
    out = out.replace("<application", '<application\n        android:usesCleartextTraffic="true"');
  }
  if (!out.includes("com.google.mlkit.vision.DEPENDENCIES")) {
    out = out.replace("</application>", `${SCANNER_MODULE}    </application>`);
  }
  for (const name of PERMISSIONS) {
    const permission = `<uses-permission android:name="android.permission.${name}" />`;
    if (!out.includes(permission)) out = out.replace("</manifest>", `    ${permission}\n</manifest>`);
  }
  return out;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const path = new URL("../android/app/src/main/AndroidManifest.xml", import.meta.url);
  const before = readFileSync(path, "utf8");
  const after = patchManifest(before);
  if (after !== before) writeFileSync(path, after);
  console.log(after === before ? "AndroidManifest.xml already patched" : "AndroidManifest.xml patched");
}
