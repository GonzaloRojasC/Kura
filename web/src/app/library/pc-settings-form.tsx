"use client";

import { useEffect, useState, type FormEvent } from "react";

import { describeError, type LocalBackend } from "@/lib/data";

/** The PC's address and the device token (shown on the PC by `kura-server token`). */
export function PcSettingsForm({ backend, onSaved }: { backend: LocalBackend; onSaved: () => void }) {
  const [address, setAddress] = useState("");
  const [token, setToken] = useState("");
  const [note, setNote] = useState<{ text: string; ok: boolean } | null>(null);

  useEffect(() => {
    void backend.getSettings().then((settings) => {
      if (!settings) return;
      setAddress(settings.address);
      setToken(settings.token);
    });
  }, [backend]);

  const test = async () => {
    setNote({ text: "Testing…", ok: true });
    try {
      const health = await backend.testConnection({ address, token });
      setNote({ text: `Connected to Kura on your PC (version ${health.version}).`, ok: true });
    } catch (reason) {
      setNote({ text: describeError(reason), ok: false });
    }
  };

  const save = async (event: FormEvent) => {
    event.preventDefault();
    try {
      await backend.saveSettings({ address, token });
      setNote({ text: "Saved.", ok: true });
      onSaved();
    } catch (reason) {
      setNote({ text: describeError(reason), ok: false });
    }
  };

  return (
    <form onSubmit={save} className="flex flex-col gap-2 rounded border border-neutral-700 p-3">
      <label className="flex flex-col gap-1">
        PC address (its Tailscale IP)
        <input
          value={address}
          onChange={(event) => setAddress(event.target.value)}
          placeholder="100.x.y.z:8765"
          autoCapitalize="none"
          autoCorrect="off"
          className="rounded border border-neutral-600 bg-transparent px-3 py-2"
        />
      </label>
      <label className="flex flex-col gap-1">
        Device token (run `kura-server token` on the PC)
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
      {note && (
        <p role={note.ok ? "status" : "alert"} className={note.ok ? "text-neutral-300" : "text-red-400"}>
          {note.text}
        </p>
      )}
    </form>
  );
}
