"use client";

import { useState, type FormEvent } from "react";

import { describeError, type AskAnswer, type HttpBackend } from "@/lib/data";
import { ES } from "@/lib/i18n/es";

type State = { kind: "idle" } | { kind: "busy" } | { kind: "done"; answer: AskAnswer } | { kind: "error"; text: string };

/** Desktop only: ask the library a question; the PC searches first and pays tokens last. */
export function AskPanel({ backend, onOpen }: { backend: HttpBackend; onOpen: (id: string) => void }) {
  const [question, setQuestion] = useState("");
  const [state, setState] = useState<State>({ kind: "idle" });
  const busy = state.kind === "busy";

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const text = question.trim();
    if (!text || busy) return;
    setState({ kind: "busy" });
    try {
      setState({ kind: "done", answer: await backend.ask(text) });
    } catch (reason) {
      setState({ kind: "error", text: describeError(reason) });
    }
  };

  return (
    <section style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      <p className="k-foot">{ES.ask.hint}</p>
      <form onSubmit={(event) => void submit(event)} style={{ display: "flex", gap: 8 }}>
        <input
          className="k-field"
          style={{ flex: 1 }}
          value={question}
          maxLength={500}
          onChange={(event) => setQuestion(event.target.value)}
          placeholder={ES.ask.placeholder}
          aria-label={ES.ask.placeholder}
          autoFocus
        />
        <button type="submit" className="k-btn" disabled={busy || !question.trim()}>
          {ES.ask.send}
        </button>
      </form>
      {busy && (
        <p className="k-foot" role="status">
          {ES.ask.thinking}
        </p>
      )}
      {state.kind === "error" && (
        <p role="alert" className="k-alert">
          {state.text}
        </p>
      )}
      {state.kind === "done" && (
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <p style={{ whiteSpace: "pre-wrap", lineHeight: 1.55 }}>{state.answer.answer}</p>
          {state.answer.sources.length > 0 && (
            <>
              <h3 className="k-label">{ES.ask.sources}</h3>
              <ol style={{ display: "flex", flexDirection: "column", gap: 6, paddingLeft: 18 }}>
                {state.answer.sources.map((source) => (
                  <li key={source.id}>
                    <button type="button" className="k-link" onClick={() => onOpen(source.id)}>
                      {source.title || source.url}
                    </button>
                  </li>
                ))}
              </ol>
            </>
          )}
          {state.answer.tokens.input + state.answer.tokens.output > 0 && (
            <p className="k-foot">{ES.ask.tokens(state.answer.tokens.input, state.answer.tokens.output)}</p>
          )}
        </div>
      )}
    </section>
  );
}
