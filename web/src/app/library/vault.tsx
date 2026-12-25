"use client";

import { useRef, useState } from "react";

import { describeError, type HttpBackend } from "@/lib/data";
import { ES } from "@/lib/i18n/es";

type State = { kind: "idle" } | { kind: "busy"; label: string } | { kind: "done"; text: string } | { kind: "error"; text: string };

/** Desktop only: write the vault file to Downloads, or merge one back in. */
export function VaultActions({ backend }: { backend: HttpBackend }) {
  const [state, setState] = useState<State>({ kind: "idle" });
  const picker = useRef<HTMLInputElement>(null);
  const busy = state.kind === "busy";

  const exportVault = async () => {
    setState({ kind: "busy", label: ES.vault.exporting });
    try {
      const { path } = await backend.exportVault();
      setState({ kind: "done", text: ES.vault.exported(path) });
    } catch (reason) {
      setState({ kind: "error", text: describeError(reason) });
    }
  };

  const importVault = async (file: File | undefined) => {
    if (!file) return;
    setState({ kind: "busy", label: ES.vault.importing });
    try {
      const result = await backend.importVault(file);
      setState({ kind: "done", text: ES.vault.imported(result.items_added, result.items_kept) });
    } catch (reason) {
      setState({ kind: "error", text: describeError(reason) });
    } finally {
      if (picker.current) picker.current.value = "";
    }
  };

  return (
    <section style={{ display: "flex", flexDirection: "column", gap: 10, marginTop: 18 }}>
      <h3 className="k-label">{ES.vault.title}</h3>
      <p className="k-foot">{ES.vault.hint}</p>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
        <button type="button" className="k-btn" disabled={busy} onClick={() => void exportVault()}>
          {busy && state.label === ES.vault.exporting ? ES.vault.exporting : ES.vault.export}
        </button>
        <button type="button" className="k-btn ghost" disabled={busy} onClick={() => picker.current?.click()}>
          {busy && state.label === ES.vault.importing ? ES.vault.importing : ES.vault.import}
        </button>
        <input
          ref={picker}
          type="file"
          accept=".zip,application/zip"
          hidden
          onChange={(event) => void importVault(event.target.files?.[0])}
        />
      </div>
      {state.kind === "done" && (
        <p className="k-foot" role="status" style={{ wordBreak: "break-all" }}>
          {state.text}
        </p>
      )}
      {state.kind === "error" && (
        <p role="alert" className="k-alert">
          {state.text}
        </p>
      )}
    </section>
  );
}
