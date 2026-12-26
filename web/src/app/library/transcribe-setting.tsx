"use client";

import { useEffect, useState } from "react";

import { describeError, type HttpBackend } from "@/lib/data";
import { ES } from "@/lib/i18n/es";

/** Desktop only: lets the owner stop the PC from downloading and transcribing videos. */
export function TranscribeSetting({ backend }: { backend: HttpBackend }) {
  const [on, setOn] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    backend.transcribeVideos().then(
      (value) => active && setOn(value),
      (reason: unknown) => active && setError(describeError(reason)),
    );
    return () => {
      active = false;
    };
  }, [backend]);

  const flip = async () => {
    if (on === null || busy) return;
    setBusy(true);
    setError(null);
    try {
      setOn(await backend.setTranscribeVideos(!on));
    } catch (reason) {
      setError(describeError(reason));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section style={{ display: "flex", flexDirection: "column", gap: 8, marginTop: 18 }}>
      <h3 className="k-label">{ES.transcribe.title}</h3>
      <label className="k-switch-row">
        <span>
          <strong>{ES.transcribe.label}</strong>
          <span className="k-foot">{on === false ? ES.transcribe.offHint : ES.transcribe.onHint}</span>
        </span>
        <button
          type="button"
          role="switch"
          aria-checked={on === true}
          aria-label={ES.transcribe.label}
          className="k-switch"
          disabled={on === null || busy}
          onClick={() => void flip()}
        >
          <i />
        </button>
      </label>
      {error && (
        <p role="alert" className="k-alert">
          {error}
        </p>
      )}
    </section>
  );
}
