"use client";

import { useCallback, useEffect, useState } from "react";

import { describeError, type HttpBackend, type TagSuggestion, type TokenUsage } from "@/lib/data";
import { ES } from "@/lib/i18n/es";

const total = (usage: TokenUsage, kind: string) => {
  const row = usage[kind];
  return row ? row.input_tokens + row.output_tokens : 0;
};

/** Desktop only: tags that look like the same one, and what the models have cost. */
export function TagSuggestions({ backend }: { backend: HttpBackend }) {
  const [suggestions, setSuggestions] = useState<TagSuggestion[]>([]);
  const [usage, setUsage] = useState<TokenUsage | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [failure, setFailure] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [list, used] = await Promise.all([backend.tagSuggestions(), backend.tokenUsage()]);
      setSuggestions(list);
      setUsage(used);
    } catch (reason) {
      setFailure(describeError(reason));
    }
  }, [backend]);

  useEffect(() => {
    const first = setTimeout(() => void load(), 0);
    return () => clearTimeout(first);
  }, [load]);

  const act = async (suggestion: TagSuggestion, merge: boolean) => {
    const key = `${suggestion.tag}>${suggestion.candidate}`;
    setBusy(key);
    setFailure(null);
    try {
      if (merge) await backend.mergeTags(suggestion.tag, suggestion.candidate);
      else await backend.dismissTagSuggestion(suggestion.tag, suggestion.candidate);
      await load();
    } catch (reason) {
      setFailure(describeError(reason));
    } finally {
      setBusy(null);
    }
  };

  if (!suggestions.length && !usage && !failure) return null;

  return (
    <section style={{ display: "flex", flexDirection: "column", gap: 10, marginTop: 18 }}>
      {suggestions.length > 0 && (
        <>
          <h3 className="k-label">{ES.tags.title}</h3>
          <p className="k-foot">{ES.tags.hint}</p>
          <ul style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {suggestions.map((suggestion) => {
              const key = `${suggestion.tag}>${suggestion.candidate}`;
              return (
                <li key={key} style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  <span style={{ flex: 1, minWidth: 0 }}>
                    <code>{suggestion.tag}</code> ({suggestion.tag_count}) → <code>{suggestion.candidate}</code> ({suggestion.candidate_count})
                  </span>
                  <button type="button" className="k-btn" disabled={busy !== null} onClick={() => void act(suggestion, true)}>
                    {ES.tags.merge}
                  </button>
                  <button type="button" className="k-btn ghost" disabled={busy !== null} onClick={() => void act(suggestion, false)}>
                    {ES.tags.dismiss}
                  </button>
                </li>
              );
            })}
          </ul>
        </>
      )}
      {usage && <p className="k-foot">{ES.tags.usage(total(usage, "summary"), total(usage, "agent"))}</p>}
      {failure && (
        <p role="alert" className="k-alert">
          {failure}
        </p>
      )}
    </section>
  );
}
