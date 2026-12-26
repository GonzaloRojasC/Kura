import { KuraError, type KuraErrorCode } from "./errors";
import { spaceName } from "./spaces";
import type {
  CaptureResult,
  Health,
  Item,
  ItemDetail,
  KuraBackend,
  ListOptions,
  PairedDevice,
  PairingCode,
  Space,
  SpaceList,
  SyncResult,
  VaultImport,
  AskAnswer,
  ChatMessage,
  ChatHistory,
  ChatReply,
  ChatSummary,
  TagSuggestion,
  TokenUsage,
} from "./types";
import { ERRORS } from "@/lib/i18n/errors";

export const POLL_INTERVAL_MS = 2000;
const DEFAULT_LIMIT = 100;

export type FetchLike = (url: string, init?: RequestInit) => Promise<Response>;

export interface HttpBackendOptions {
  /** Base URL of kura-server, e.g. `http://127.0.0.1:8765`. */
  baseUrl: string;
  /** Device token; only needed when the PC is reached from another machine. */
  token?: string;
  fetch?: FetchLike;
}

/** Talks to kura-server over HTTP (the desktop app and any browser on the PC). */
export class HttpBackend implements KuraBackend {
  private readonly baseUrl: string;
  private readonly token?: string;
  private readonly fetchImpl: FetchLike;
  /** The newest revision pulled so far; the next pull asks for everything after it. */
  private rev = 0;

  constructor(options: HttpBackendOptions) {
    this.baseUrl = options.baseUrl.replace(/\/+$/, "");
    this.token = options.token || undefined;
    this.fetchImpl = options.fetch ?? ((url, init) => fetch(url, init));
  }

  health(): Promise<Health> {
    return this.request<Health>("GET", "/api/health");
  }

  async listItems(options: ListOptions = {}): Promise<Item[]> {
    const params = new URLSearchParams();
    if (options.q) params.set("q", options.q);
    if (options.space) params.set("space", options.space);
    params.set("limit", String(options.limit ?? DEFAULT_LIMIT));
    const body = await this.request<{ items: Item[] }>("GET", `/api/items?${params}`);
    return body.items;
  }

  thumbSrc(item: Item): string | null {
    const version = item.metadata?.thumb;
    if (typeof version !== "string" || !version) return item.thumbnail_url;
    return `${this.baseUrl}/api/thumbs/${encodeURIComponent(item.id)}?v=${encodeURIComponent(version)}`;
  }

  getItem(id: string): Promise<ItemDetail> {
    return this.request<ItemDetail>("GET", `/api/items/${encodeURIComponent(id)}`);
  }

  capture(url: string): Promise<CaptureResult> {
    return this.request<CaptureResult>("POST", "/api/items", {
      url,
      captured_from: "desktop",
      id: crypto.randomUUID(),
    });
  }

  async retry(id: string): Promise<Item> {
    const body = await this.request<{ item: Item }>("POST", `/api/items/${encodeURIComponent(id)}/retry`);
    return body.item;
  }

  async remove(id: string): Promise<void> {
    await this.request<void>("DELETE", `/api/items/${encodeURIComponent(id)}`);
  }

  listSpaces(): Promise<SpaceList> {
    return this.request<SpaceList>("GET", "/api/spaces");
  }

  async createSpace(name: string, parentId: string | null = null): Promise<Space> {
    const body = { name: spaceName(name), id: crypto.randomUUID(), ...(parentId ? { parent_id: parentId } : {}) };
    return (await this.request<{ space: Space }>("POST", "/api/spaces", body)).space;
  }

  async moveSpace(id: string, parentId: string | null): Promise<Space> {
    const body = { parent_id: parentId };
    return (await this.request<{ space: Space }>("PATCH", `/api/spaces/${encodeURIComponent(id)}`, body)).space;
  }

  async renameSpace(id: string, name: string): Promise<Space> {
    const body = { name: spaceName(name) };
    return (await this.request<{ space: Space }>("PATCH", `/api/spaces/${encodeURIComponent(id)}`, body)).space;
  }

  async deleteSpace(id: string): Promise<void> {
    await this.request<void>("DELETE", `/api/spaces/${encodeURIComponent(id)}`);
  }

  async setItemSpaces(itemId: string, spaceIds: string[]): Promise<Item> {
    const path = `/api/items/${encodeURIComponent(itemId)}/spaces`;
    return (await this.request<{ item: Item }>("PUT", path, { space_ids: spaceIds })).item;
  }

  // --- pairing (loopback only: the desktop app) -------------------------

  createPairing(): Promise<PairingCode> {
    return this.request<PairingCode>("POST", "/api/pairing");
  }

  async listDevices(): Promise<PairedDevice[]> {
    return (await this.request<{ devices: PairedDevice[] }>("GET", "/api/devices")).devices;
  }

  async unpair(id: string): Promise<void> {
    await this.request<void>("DELETE", `/api/devices/${encodeURIComponent(id)}`);
  }

  // --- agent, tags and token use (loopback only: the desktop app) ---------

  /** Answers from the saved links: search on the PC first, the model last. */
  ask(question: string): Promise<AskAnswer> {
    return this.request<AskAnswer>("POST", "/api/ask", { question });
  }

  /** Whether the PC downloads and transcribes video posts. */
  async transcribeVideos(): Promise<boolean> {
    return (await this.request<{ transcribe_videos: boolean }>("GET", "/api/settings")).transcribe_videos;
  }

  async setTranscribeVideos(on: boolean): Promise<boolean> {
    return (await this.request<{ transcribe_videos: boolean }>("PUT", "/api/settings", { transcribe_videos: on })).transcribe_videos;
  }

  /** One turn of the library chat; its model may search and organize spaces. */
  chat(messages: ChatMessage[], chatId: string | null = null): Promise<ChatReply> {
    // The PC keeps the conversation under `chatId`, and answers in the owner's local time.
    const body = { messages, ...(chatId ? { chat_id: chatId } : {}), tz_offset: new Date().getTimezoneOffset() };
    return this.request<ChatReply>("POST", "/api/chat", body);
  }

  async listChats(): Promise<ChatSummary[]> {
    return (await this.request<{ chats: ChatSummary[] }>("GET", "/api/chats")).chats;
  }

  getChat(id: string): Promise<ChatHistory> {
    return this.request<ChatHistory>("GET", `/api/chats/${encodeURIComponent(id)}`);
  }

  async deleteChat(id: string): Promise<void> {
    await this.request<void>("DELETE", `/api/chats/${encodeURIComponent(id)}`);
  }

  async tagSuggestions(): Promise<TagSuggestion[]> {
    return (await this.request<{ suggestions: TagSuggestion[] }>("GET", "/api/tags/suggestions")).suggestions;
  }

  /** Renames `from` to `to` on every link; returns how many changed. */
  async mergeTags(from: string, to: string): Promise<number> {
    return (await this.request<{ items: number }>("POST", "/api/tags/merge", { from, to })).items;
  }

  async dismissTagSuggestion(tag: string, candidate: string): Promise<void> {
    await this.request<void>("POST", "/api/tags/dismiss", { tag, candidate });
  }

  async tokenUsage(): Promise<TokenUsage> {
    return (await this.request<{ usage: TokenUsage }>("GET", "/api/usage")).usage;
  }

  // --- vault (loopback only: the desktop app) ----------------------------

  /** The PC writes the vault zip into its Downloads folder. */
  exportVault(): Promise<{ path: string }> {
    return this.request<{ path: string }>("POST", "/api/vault/export");
  }

  /** Sends a vault file as is; the PC merges it into the library. */
  async importVault(file: Blob): Promise<VaultImport> {
    const headers: Record<string, string> = { "content-type": "application/zip" };
    if (this.token) headers.authorization = `Bearer ${this.token}`;
    let response: Response;
    try {
      response = await this.fetchImpl(`${this.baseUrl}/api/vault/import`, { method: "POST", headers, body: file });
    } catch (cause) {
      throw new KuraError("network", cause instanceof Error ? cause.message : ERRORS.networkFallback);
    }
    if (!response.ok) throw await failure(response);
    return (await response.json()) as VaultImport;
  }

  async sync(): Promise<SyncResult> {
    const result = await this.request<SyncResult>("GET", `/api/sync?since=${this.rev}`);
    this.rev = Math.max(this.rev, result.rev);
    return result;
  }

  subscribe(onChange: (changes: SyncResult) => void, onError?: (error: unknown) => void): () => void {
    let active = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const poll = async () => {
      try {
        const changes = await this.sync();
        if (active) onChange(changes);
      } catch (error) {
        if (active) onError?.(error);
      }
      if (active) timer = setTimeout(poll, POLL_INTERVAL_MS);
    };
    void poll();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }

  private request<T>(method: string, path: string, body?: unknown): Promise<T> {
    return pcRequest<T>(this.fetchImpl, { baseUrl: this.baseUrl, token: this.token }, method, path, body);
  }
}


/** One JSON call to kura-server; failures become typed `KuraError`s. */
export async function pcRequest<T>(
  fetchImpl: FetchLike,
  target: { baseUrl: string; token?: string },
  method: string,
  path: string,
  body?: unknown,
): Promise<T> {
  const headers: Record<string, string> = {};
  if (target.token) headers.authorization = `Bearer ${target.token}`;
  if (body !== undefined) headers["content-type"] = "application/json";

  let response: Response;
  try {
    response = await fetchImpl(`${target.baseUrl}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (cause) {
    throw new KuraError("network", cause instanceof Error ? cause.message : ERRORS.networkFallback);
  }

  if (!response.ok) throw await failure(response);
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

async function failure(response: Response): Promise<KuraError> {
  let apiError: unknown;
  try {
    apiError = ((await response.json()) as { error?: unknown }).error;
  } catch {
    apiError = undefined;
  }
  const known: Partial<Record<number, KuraErrorCode>> = {
    400: "invalid_url",
    401: "unauthorized",
    404: "not_found",
    409: "not_failed",
  };
  const named: Record<string, KuraErrorCode> = {
    invalid_code: "invalid_code",
    invalid_name: "invalid_name",
    space_deleted: "space_deleted",
    invalid_space: "invalid_space",
    invalid_space_ids: "invalid_space",
    cycle: "cycle",
    invalid_vault: "invalid_vault",
    agent_unavailable: "agent_unavailable",
    invalid_question: "invalid_question",
  };
  const code = typeof apiError === "string" && Object.hasOwn(named, apiError) ? named[apiError] : response.status === 429 ? "too_many_attempts" : known[response.status];
  if (code) return new KuraError(code, typeof apiError === "string" ? apiError : code, response.status);
  return new KuraError("server", `Server error (${response.status})`, response.status);
}
