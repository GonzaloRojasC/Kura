"use client";

import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";

import { describeError, type ChatAction, type ChatMessage, type ChatSource, type ChatSummary, type HttpBackend } from "@/lib/data";
import { ES } from "@/lib/i18n/es";
import { describeAction, historyForRequest } from "@/lib/ui/chat";
import { relativeTime } from "@/lib/ui/time";

import { confirmAction } from "./ui/confirm";
import { Icon, SourceIcon } from "./ui/icons";
import { gsap, prefersReducedMotion, useGSAP } from "./ui/motion";

type Turn = ChatMessage & { actions?: ChatAction[]; sources?: ChatSource[]; tokens?: number };

interface ChatDockProps {
  backend: HttpBackend;
  open: boolean;
  onClose: () => void;
  /** The library changed: reload it. */
  onChanged: () => void;
  /** Open a cited link's detail. */
  onOpenLink: (id: string) => void;
}

const WIDTH = 380;

/**
 * Desktop only: a chat bar beside the sidebar whose model searches the library
 * and organizes spaces. It stays mounted while closed, so the conversation is kept.
 */
export function ChatDock({ backend, open, onClose, onChanged, onOpenLink }: ChatDockProps) {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState<number | null>(null);
  // The PC keeps each conversation under its id; null until the first message.
  const [chatId, setChatId] = useState<string | null>(null);
  const [chats, setChats] = useState<ChatSummary[] | null>(null);
  const dock = useRef<HTMLElement>(null);
  const log = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);

  useGSAP(
    () => {
      const node = dock.current;
      if (!node) return;
      const duration = prefersReducedMotion() ? 0 : 0.32;
      // A close still running must not hide the bar after it reopens.
      gsap.killTweensOf(node);
      if (open) node.hidden = false;
      gsap.to(node, {
        width: open ? WIDTH : 0,
        marginRight: open ? 0 : -12, // takes back the gap of the closed bar
        opacity: open ? 1 : 0,
        duration,
        ease: "power3.out",
        onComplete: () => {
          if (open) input.current?.focus();
          else node.hidden = true;
        },
      });
    },
    { dependencies: [open] },
  );

  useEffect(() => {
    log.current?.scrollTo({ top: log.current.scrollHeight, behavior: "smooth" });
  }, [turns, busy]);

  // The last message slides in.
  useGSAP(
    () => {
      const last = log.current?.querySelector(".k-msg:last-of-type");
      if (last && !prefersReducedMotion()) gsap.from(last, { y: 8, opacity: 0, duration: 0.25, ease: "power2.out" });
    },
    { dependencies: [turns.length], scope: log },
  );

  const send = async (text: string) => {
    const trimmed = text.trim();
    if (!trimmed || busy) return;
    const next: Turn[] = [...turns, { role: "user", content: trimmed }];
    const id = chatId ?? crypto.randomUUID();
    setChatId(id);
    setTurns(next);
    setDraft("");
    setBusy(true);
    setError(null);
    try {
      const history = historyForRequest(next.map(({ role, content }) => ({ role, content })));
      const reply = await backend.chat(history, id);
      const tokens = (reply.tokens.input ?? 0) + (reply.tokens.output ?? 0);
      const content = reply.incomplete ? ES.ask.incomplete : reply.reply;
      setTurns([...next, { role: "assistant", content, actions: reply.actions, sources: reply.sources ?? [], tokens }]);
      if (reply.actions.length > 0) onChanged();
    } catch (reason) {
      setError(describeError(reason));
    } finally {
      setBusy(false);
    }
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    void send(draft);
  };
  const onKey = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      void send(draft);
    }
    if (event.key === "Escape") onClose();
  };
  const newChat = () => {
    setTurns([]);
    setChatId(null);
    setChats(null);
    setError(null);
  };
  const showHistory = async () => {
    if (chats) return setChats(null);
    try {
      setChats(await backend.listChats());
    } catch (reason) {
      setError(describeError(reason));
    }
  };
  const openChat = async (id: string) => {
    try {
      const saved = await backend.getChat(id);
      setTurns(saved.messages.map(({ role, content, actions, sources }) => ({ role, content, actions, sources })));
      setChatId(id);
      setChats(null);
      setError(null);
    } catch (reason) {
      setError(describeError(reason));
    }
  };
  const removeChat = async (chat: ChatSummary) => {
    if (!(await confirmAction(ES.ask.confirmDelete(chat.title)))) return;
    try {
      await backend.deleteChat(chat.id);
      setChats((list) => list?.filter((other) => other.id !== chat.id) ?? null);
      if (chat.id === chatId) newChat();
    } catch (reason) {
      setError(describeError(reason));
    }
  };

  const copy = (index: number, text: string) => {
    void navigator.clipboard?.writeText(text).then(() => {
      setCopied(index);
      window.setTimeout(() => setCopied((current) => (current === index ? null : current)), 1500);
    });
  };

  return (
    <aside ref={dock} className="k-dock k-glass" aria-label={ES.ask.title} hidden style={{ width: 0, opacity: 0, marginRight: -12 }}>
      <div className="k-dock-inner" style={{ width: WIDTH }}>
        <header className="k-dock-head">
          <span className="k-dock-title">{ES.ask.title}</span>
          {!busy && (
            <button
              type="button"
              className="k-icon-btn"
              aria-pressed={chats !== null}
              onClick={() => void showHistory()}
              title={ES.ask.history}
              aria-label={ES.ask.history}
            >
              <Icon name="history" />
            </button>
          )}
          {(turns.length > 0 || chats) && !busy && (
            <button type="button" className="k-icon-btn" onClick={newChat} title={ES.ask.newChat} aria-label={ES.ask.newChat}>
              <Icon name="plus" />
            </button>
          )}
          <button type="button" className="k-icon-btn" onClick={onClose} title={ES.ask.close} aria-label={ES.ask.close}>
            <Icon name="close" />
          </button>
        </header>

        <div ref={log} className="k-dock-log" aria-live="polite">
          {chats ? (
            chats.length === 0 ? (
              <p className="k-dock-empty">{ES.ask.noHistory}</p>
            ) : (
              <ul className="k-chats">
                {chats.map((chat) => (
                  <li key={chat.id} aria-current={chat.id === chatId ? "true" : undefined}>
                    <button type="button" className="k-chats-open" onClick={() => void openChat(chat.id)}>
                      <span>{chat.title}</span>
                      <small>{relativeTime(chat.updated_at, new Date())}</small>
                    </button>
                    <button type="button" className="k-icon-btn" onClick={() => void removeChat(chat)} title={ES.ask.deleteChat} aria-label={ES.ask.deleteChat}>
                      <Icon name="trash" />
                    </button>
                  </li>
                ))}
              </ul>
            )
          ) : turns.length === 0 ? (
            <div className="k-dock-empty">
              <p>{ES.ask.hint}</p>
              <div className="k-dock-suggest">
                {ES.ask.suggestions.map((text) => (
                  <button key={text} type="button" className="k-chip" onClick={() => void send(text)}>
                    {text}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            turns.map((turn, index) =>
              turn.role === "user" ? (
                <div key={index} className="k-msg me">
                  <p>{turn.content}</p>
                </div>
              ) : (
                <div key={index} className="k-msg bot">
                  {turn.content && <p>{turn.content}</p>}
                  {turn.actions && turn.actions.length > 0 && (
                    <ul className="k-msg-actions">
                      {turn.actions.map((action, n) => (
                        <li key={n}>
                          <Icon name="check" />
                          {describeAction(action)}
                        </li>
                      ))}
                    </ul>
                  )}
                  {turn.sources && turn.sources.length > 0 && (
                    <div className="k-msg-sources">
                      <span className="k-label">{ES.ask.sources}</span>
                      {turn.sources.map((source) => (
                        <button key={source.id} type="button" className="k-source" onClick={() => onOpenLink(source.id)} title={source.url}>
                          <SourceIcon source={source.source} />
                          <span>{source.title}</span>
                        </button>
                      ))}
                    </div>
                  )}
                  <div className="k-msg-foot">
                    {turn.content && (
                      <button type="button" className="k-link" onClick={() => copy(index, turn.content)}>
                        {copied === index ? ES.ask.copied : ES.ask.copy}
                      </button>
                    )}
                    {turn.tokens ? <span>{ES.ask.tokens(turn.tokens)}</span> : null}
                  </div>
                </div>
              ),
            )
          )}
          {busy && (
            <div className="k-msg bot k-typing" role="status" aria-label={ES.ask.thinking}>
              <i />
              <i />
              <i />
            </div>
          )}
        </div>

        {error && (
          <p role="alert" className="k-alert">
            {error}
          </p>
        )}
        <form onSubmit={submit} className="k-dock-form">
          <textarea
            ref={input}
            className="k-dock-input"
            rows={1}
            value={draft}
            maxLength={2000}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={onKey}
            placeholder={ES.ask.placeholder}
            aria-label={ES.ask.placeholder}
          />
          <button type="submit" className="k-send" disabled={busy || !draft.trim()} aria-label={ES.ask.send} title={ES.ask.send}>
            <Icon name="arrow" />
          </button>
        </form>
      </div>
    </aside>
  );
}
