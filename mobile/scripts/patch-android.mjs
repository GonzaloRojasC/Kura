// Run after `npx cap add android` (and safe to re-run): makes the generated
// Android project receive shared links and talk plain HTTP to the PC.
//  - adds the share-sheet intent filter (ACTION_SEND, text/plain) to MainActivity
//  - allows cleartext HTTP (the PC API is http://<tailscale ip>:8765; Tailscale encrypts the link)
import { readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const SHARE_FILTER = `
            <intent-filter>
                <action android:name="android.intent.action.SEND" />
                <category android:name="android.intent.category.DEFAULT" />
                <data android:mimeType="text/plain" />
            </intent-filter>
`;

export function patchManifest(xml) {
  let out = xml;
  if (!out.includes("android.intent.action.SEND")) {
    out = out.replace("</activity>", `${SHARE_FILTER}        </activity>`);
  }
  if (!out.includes("usesCleartextTraffic")) {
    out = out.replace("<application", '<application\n        android:usesCleartextTraffic="true"');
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
