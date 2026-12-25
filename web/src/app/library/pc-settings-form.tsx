"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";

import { describeError, type LocalBackend } from "@/lib/data";
import { deviceName, scanQr } from "@/lib/data/native";
import { ES } from "@/lib/i18n/es";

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
      setNote({ text: ES.settings.pairing, ok: true });
      const pc = await backend.pairWithQr(text, await deviceName());
      await load();
      setNote({ text: ES.settings.pairedOk(pc.name), ok: true });
      onSaved();
    } catch (reason) {
      setNote({ text: describeError(reason), ok: false });
    } finally {
      setScanning(false);
    }
  };

  const test = async () => {
    setNote({ text: ES.settings.testing, ok: true });
    try {
      const health = await backend.testConnection({ address, token, addressEdited });
      setNote({ text: ES.settings.connected(health.version), ok: true });
    } catch (reason) {
      setNote({ text: describeError(reason), ok: false });
    }
  };

  const save = async (event: FormEvent) => {
    event.preventDefault();
    try {
      await backend.saveSettings({ address, token, addressEdited });
      await load();
      setNote({ text: ES.settings.saved, ok: true });
      onSaved();
    } catch (reason) {
      setNote({ text: describeError(reason), ok: false });
    }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      {pairedWith !== null && <p className="k-note">{ES.settings.pairedWith(pairedWith)}</p>}
      <p className="k-foot">{ES.settings.pairHint}</p>
      <button type="button" onClick={() => void scan()} disabled={scanning} className="k-btn" style={{ alignSelf: "flex-start" }}>
        {ES.settings.scan}
      </button>
      <details>
        <summary className="k-label" style={{ cursor: "pointer" }}>
          {ES.settings.advanced}
        </summary>
        <form onSubmit={save} style={{ display: "flex", flexDirection: "column", gap: 10, marginTop: 10 }}>
          <label className="k-foot" style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            {ES.settings.address}
            <input
              className="k-field"
              value={address}
              onChange={(event) => {
                setAddress(event.target.value);
                setAddressEdited(true);
              }}
              placeholder="192.168.x.y:8765"
              autoCapitalize="none"
              autoCorrect="off"
            />
          </label>
          <label className="k-foot" style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            {ES.settings.token}
            <input
              className="k-field"
              value={token}
              onChange={(event) => setToken(event.target.value)}
              type="password"
              autoCapitalize="none"
              autoCorrect="off"
            />
          </label>
          <div className="k-actions">
            <button type="button" onClick={() => void test()} className="k-btn small">
              {ES.settings.test}
            </button>
            <button type="submit" className="k-btn primary small">
              {ES.settings.save}
            </button>
          </div>
        </form>
      </details>
      {note && (
        <p role={note.ok ? "status" : "alert"} className={note.ok ? "k-foot" : "k-alert"}>
          {note.text}
        </p>
      )}
    </div>
  );
}
