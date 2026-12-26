"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";

import { describeError, type ChatAction, type ChatMessage, type HttpBackend } from "@/lib/data";
import { ES } from "@/lib/i18n/es";
import { describeAction, historyForRequest } from "@/lib/ui/chat";

type Turn = ChatMessage & { actions?: ChatAction[]; tokens?: number };

/** Desktop only: a chat whose model searches the library and organizes spaces. */
export function ChatPanel({ backend, onChanged }: { backend: HttpBackend; onChanged: () => void }) {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [turns, busy]);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const text = draft.trim();
    if (!text || busy) return;
    const next: Turn[] = [...turns, { role: "user", content: text }];
    setTurns(next);
    setDraft("");
    setBusy(true);
    setError(null);
    try {
      const history = historyForRequest(next.map(({ role, content }) => ({ role, content })));
      const reply = await backend.chat(history);
      const tokens = (reply.tokens.input ?? 0) + (reply.tokens.output ?? 0);
      const content = reply.incomplete ? ES.ask.incomplete : reply.reply;
      setTurns([...next, { role: "assistant", content, actions: reply.actions, tokens }]);
      if (reply.actions.length > 0) onChanged();
    } catch (reason) {
      setError(describeError(reason));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="k-chat">
      {turns.length === 0 ? (
        <p className="k-foot">{ES.ask.hint}</p>
      ) : (
        <ol className="k-chat-log" aria-live="polite">
          {turns.map((turn, index) => (
            <li key={index} className={turn.role === "user" ? "k-chat-me" : "k-chat-bot"}>
              <p>{turn.content}</p>
              {turn.actions && turn.actions.length > 0 && (
                <ul className="k-chat-actions">
                  {turn.actions.map((action, n) => (
                    <li key={n}>{describeAction(action)}</li>
                  ))}
                </ul>
              )}
              {turn.tokens ? <span className="k-foot">{ES.ask.tokens(turn.tokens)}</span> : null}
            </li>
          ))}
          {busy && (
            <li className="k-chat-bot k-foot" role="status">
              {ES.ask.thinking}
            </li>
          )}
        </ol>
      )}
      <div ref={end} />
      {error && (
        <p role="alert" className="k-alert">
          {error}
        </p>
      )}
      <form onSubmit={(event) => void submit(event)} className="k-chat-form">
        <input
          className="k-field"
          value={draft}
          maxLength={2000}
          onChange={(event) => setDraft(event.target.value)}
          placeholder={ES.ask.placeholder}
          aria-label={ES.ask.placeholder}
          autoFocus
        />
        <button type="submit" className="k-btn" disabled={busy || !draft.trim()}>
          {ES.ask.send}
        </button>
      </form>
      {turns.length > 0 && !busy && (
        <button type="button" className="k-link" onClick={() => setTurns([])}>
          {ES.ask.newChat}
        </button>
      )}
    </section>
  );
}
