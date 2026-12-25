/**
 * The phone's native plugins: QR scanner, device model, mDNS discovery, app
 * resume and network changes. Each is imported on first use, so the desktop
 * build never loads them. Only called inside the Android app.
 */

import type { MdnsDiscover } from "./discovery";

export const discoverServices: MdnsDiscover = async (options) => {
  const { mDNS } = await import("@devioarts/capacitor-mdns");
  return mDNS.discover(options);
};

export async function deviceName(): Promise<string> {
  try {
    const { Device } = await import("@capacitor/device");
    return (await Device.getInfo()).model || "Android device";
  } catch {
    return "Android device";
  }
}

/** The text of the scanned QR, or null when the owner closed the scanner. */
export async function scanQr(): Promise<string | null> {
  const { BarcodeFormat, BarcodeScanner } = await import("@capacitor-mlkit/barcode-scanning");
  const { camera } = await BarcodeScanner.requestPermissions();
  if (camera !== "granted" && camera !== "limited") throw new Error("Allow the camera to scan the pairing QR.");
  if (!(await BarcodeScanner.isGoogleBarcodeScannerModuleAvailable()).available) await installScanner();
  try {
    const { barcodes } = await BarcodeScanner.scan({ formats: [BarcodeFormat.QrCode] });
    return barcodes[0]?.rawValue ?? null;
  } catch (error) {
    if (error instanceof Error && /cancell?ed/i.test(error.message)) return null;
    throw error;
  }
}

/** Downloads Google's scanner module (once) and waits until it is ready. */
async function installScanner(): Promise<void> {
  const { BarcodeScanner, GoogleBarcodeScannerModuleInstallState: State } = await import(
    "@capacitor-mlkit/barcode-scanning"
  );
  let settle: { done: () => void; fail: () => void };
  const installed = new Promise<void>((resolve, reject) => {
    settle = { done: resolve, fail: () => reject(new Error("Could not install the QR scanner. Try again.")) };
  });
  const handle = await BarcodeScanner.addListener("googleBarcodeScannerModuleInstallProgress", ({ state }) => {
    if (state === State.COMPLETED) settle.done();
    if (state === State.FAILED || state === State.CANCELED) settle.fail();
  });
  try {
    await BarcodeScanner.installGoogleBarcodeScannerModule();
    await installed;
  } finally {
    void handle.remove();
  }
}

export function onAppResume(run: () => void): () => void {
  return listen(async () => {
    const { App } = await import("@capacitor/app");
    return App.addListener("appStateChange", ({ isActive }) => {
      if (isActive) run();
    });
  });
}

export function onNetworkReconnect(run: () => void): () => void {
  return listen(async () => {
    const { Network } = await import("@capacitor/network");
    return Network.addListener("networkStatusChange", ({ connected }) => {
      if (connected) run();
    });
  });
}

/** Turns a plugin's async listener handle into a plain unsubscribe. */
function listen(add: () => Promise<{ remove: () => Promise<void> }>): () => void {
  let active = true;
  let remove: (() => void) | undefined;
  void add().then((handle) => {
    if (active) remove = () => void handle.remove();
    else void handle.remove();
  });
  return () => {
    active = false;
    remove?.();
  };
}
