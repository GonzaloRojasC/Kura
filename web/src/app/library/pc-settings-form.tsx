"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";

import { describeError, type LocalBackend } from "@/lib/data";
import { deviceName, scanQr } from "@/lib/data/native";

/** Pairs with the PC by scanning its QR; address and token by hand are the fallback. */
export function PcSettingsForm({ backend, onSaved }: { backend: LocalBackend; onSaved: () => void }) {
  const [address, setAddress] = useState("");
  // The prefilled address may go stale; only an edited one counts as typed by hand.
  const [addressEdited, setAddressEdited] = useState(false);
  const [token, setToken] = useState("");
  const [note, setNote] = useState<{ text: string; ok: boolean } | null>(null);

  const [pairedWith, setPairedWith] = useState<string | null>(null);
  const [scanning, setScanning] = useState(false);

  const load = useCallback(async () => {
    const [settings, pc] = await Promise.all([backend.getSettings(), backend.getPairedPc()]);
    setPairedWith(pc ? pc.name : null);
    if (!settings) return;
    setAddress(settings.address);
    setAddressEdited(false);
    setToken(settings.token);
  }, [backend]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- state is set after the storage answers.
    void load();
  }, [load]);

  const scan = async () => {
    setScanning(true);
    setNote(null);
    try {
      const text = await scanQr();
      if (text === null) return;
      setNote({ text: "Pairing…", ok: true });
      const pc = await backend.pairWithQr(text, await deviceName());
      await load();
      setNote({ text: `Paired with ${pc.name}.`, ok: true });
      onSaved();
    } catch (reason) {
      setNote({ text: describeError(reason), ok: false });
    } finally {
      setScanning(false);
    }
  };

  const test = async () => {
    setNote({ text: "Testing…", ok: true });
    try {
      const health = await backend.testConnection({ address, token, addressEdited });
      setNote({ text: `Connected to Kura on your PC (version ${health.version}).`, ok: true });
    } catch (reason) {
      setNote({ text: describeError(reason), ok: false });
    }
  };

  const save = async (event: FormEvent) => {
    event.preventDefault();
    try {
      await backend.saveSettings({ address, token, addressEdited });
      await load();
      setNote({ text: "Saved.", ok: true });
      onSaved();
    } catch (reason) {
      setNote({ text: describeError(reason), ok: false });
    }
  };

  return (
    <div className="flex flex-col gap-2 rounded border border-neutral-700 p-3">
      {pairedWith !== null && <p>Paired with {pairedWith}.</p>}
      <p className="text-neutral-400">
        On your PC open Kura, choose Devices, then Pair a device, and scan the QR. Both must be on the same Wi-Fi.
      </p>
      <button
        type="button"
        onClick={() => void scan()}
        disabled={scanning}
        className="self-start rounded border border-neutral-600 px-3 py-2"
      >
        Scan QR
      </button>
      <details>
        <summary>Advanced</summary>
        <form onSubmit={save} className="mt-2 flex flex-col gap-2">
          <label className="flex flex-col gap-1">
            PC address
            <input
              value={address}
              onChange={(event) => {
                setAddress(event.target.value);
                setAddressEdited(true);
              }}
              placeholder="192.168.x.y:8765"
              autoCapitalize="none"
              autoCorrect="off"
              className="rounded border border-neutral-600 bg-transparent px-3 py-2"
            />
          </label>
          <label className="flex flex-col gap-1">
            Device token
            <input
              value={token}
              onChange={(event) => setToken(event.target.value)}
              type="password"
              autoCapitalize="none"
              autoCorrect="off"
              className="rounded border border-neutral-600 bg-transparent px-3 py-2"
            />
          </label>
          <div className="flex gap-2">
            <button type="button" onClick={() => void test()} className="rounded border border-neutral-600 px-3 py-2">
              Test connection
            </button>
            <button type="submit" className="rounded border border-neutral-600 px-3 py-2">
              Save
            </button>
          </div>
        </form>
      </details>
      {note && (
        <p role={note.ok ? "status" : "alert"} className={note.ok ? "text-neutral-300" : "text-red-400"}>
          {note.text}
        </p>
      )}
    </div>
  );
}
