import { randomUUID } from "node:crypto";

import { createClient, type SupabaseClient } from "@supabase/supabase-js";
import { afterAll, beforeAll, describe, expect, it } from "vitest";

import { useLocalSupabase } from "@/test/local-supabase";

import { POST } from "./route";

let admin: SupabaseClient;
let userId: string;
let accessToken: string;

beforeAll(async () => {
  const local = useLocalSupabase();
  admin = createClient(local.url, local.secretKey, {
    auth: { persistSession: false, autoRefreshToken: false },
  });

  const email = `capture-${randomUUID()}@kura.test`;
  const password = randomUUID();
  const created = await admin.auth.admin.createUser({ email, password, email_confirm: true });
  if (created.error) throw created.error;
  userId = created.data.user.id;

  const client = createClient(local.url, local.publishableKey, {
    auth: { persistSession: false, autoRefreshToken: false },
  });
  const session = await client.auth.signInWithPassword({ email, password });
  if (session.error) throw session.error;
  accessToken = session.data.session.access_token;
});

afterAll(async () => {
  // Deleting the user cascades to its items and jobs.
  if (userId) await admin.auth.admin.deleteUser(userId);
});

function capture(body: unknown, token: string | null = accessToken): Promise<Response> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;
  return POST(
    new Request("http://localhost/api/capture", {
      method: "POST",
      headers,
      body: typeof body === "string" ? body : JSON.stringify(body),
    }),
  );
}

async function jobsFor(itemId: string) {
  const { data, error } = await admin.from("jobs").select("status").eq("item_id", itemId);
  if (error) throw error;
  return data;
}

describe("POST /api/capture", () => {
  describe("authentication", () => {
    it("rejects a request without a session token", async () => {
      const response = await capture({ url: "https://example.com/a" }, null);

      expect(response.status).toBe(401);
      expect(await response.json()).toEqual({ error: "missing_token" });
    });

    it("rejects an invalid session token", async () => {
      const response = await capture({ url: "https://example.com/a" }, "not-a-real-token");

      expect(response.status).toBe(401);
      expect(await response.json()).toEqual({ error: "invalid_token" });
    });

    it("answers 503 instead of 401 when Supabase Auth rate-limits the check", async () => {
      const realFetch = globalThis.fetch;
      globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
        if (String(input).includes("/auth/v1/user")) {
          return Response.json({ code: 429, msg: "rate limited" }, { status: 429 });
        }
        return realFetch(input, init);
      }) as typeof fetch;
      try {
        const response = await capture({ url: "https://example.com/a" });

        expect(response.status).toBe(503);
        expect(await response.json()).toEqual({ error: "auth_unavailable" });
      } finally {
        globalThis.fetch = realFetch;
      }
    });

    it("answers 503 instead of 401 when Supabase Auth cannot be reached", async () => {
      const realUrl = process.env.NEXT_PUBLIC_SUPABASE_URL;
      // Nothing listens on port 9: the session cannot be checked at all.
      process.env.NEXT_PUBLIC_SUPABASE_URL = "http://127.0.0.1:9";
      try {
        const response = await capture({ url: "https://example.com/a" });

        expect(response.status).toBe(503);
        expect(await response.json()).toEqual({ error: "auth_unavailable" });
      } finally {
        process.env.NEXT_PUBLIC_SUPABASE_URL = realUrl;
      }
    });
  });

  describe("validation", () => {
    it("rejects a body that is not JSON", async () => {
      const response = await capture("url=https://example.com");

      expect(response.status).toBe(400);
      expect(await response.json()).toEqual({ error: "invalid_body" });
    });

    it("rejects a body without a url", async () => {
      const response = await capture({ link: "https://example.com" });

      expect(response.status).toBe(400);
      expect(await response.json()).toEqual({ error: "invalid_body" });
    });

    it("rejects a url that is not http(s)", async () => {
      const response = await capture({ url: "javascript:alert(1)" });

      expect(response.status).toBe(400);
      expect(await response.json()).toEqual({ error: "invalid_url" });
    });

    it("rejects a url the database cannot store as invalid instead of failing", async () => {
      const response = await capture({ url: "https://example.com/a\u0000b" });

      expect(response.status).toBe(400);
      expect(await response.json()).toEqual({ error: "invalid_url" });
    });

    it("rejects an unknown capturedFrom value", async () => {
      const response = await capture({ url: "https://example.com/a", capturedFrom: "fax" });

      expect(response.status).toBe(400);
      expect(await response.json()).toEqual({ error: "invalid_body" });
    });
  });

  describe("saving", () => {
    it("saves a new link as pending and enqueues one job", async () => {
      const response = await capture({
        url: "https://youtu.be/dQw4w9WgXcQ?si=share",
        capturedFrom: "android",
      });

      expect(response.status).toBe(201);
      const body = await response.json();
      expect(body).toEqual({ id: expect.any(String), status: "pending", duplicate: false });

      const { data: item } = await admin
        .from("items")
        .select("owner_id, url, canonical_url, source, captured_from, status")
        .eq("id", body.id)
        .single();
      expect(item).toEqual({
        owner_id: userId,
        url: "https://youtu.be/dQw4w9WgXcQ?si=share",
        canonical_url: "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        source: "youtube",
        captured_from: "android",
        status: "pending",
      });
      expect(await jobsFor(body.id)).toEqual([{ status: "queued" }]);
    });

    it("returns the existing item when the same content is shared again", async () => {
      const first = await (await capture({ url: "https://www.youtube.com/watch?v=dQw4w9WgXcQ" })).json();

      const response = await capture({ url: "https://m.youtube.com/watch?v=dQw4w9WgXcQ&si=again" });

      expect(response.status).toBe(200);
      expect(await response.json()).toEqual({ id: first.id, status: "pending", duplicate: true });
      expect(await jobsFor(first.id)).toEqual([{ status: "queued" }]);
    });

    it("records web as the origin when capturedFrom is omitted", async () => {
      const response = await capture({ url: "https://blog.example.com/post?utm_source=x" });

      const body = await response.json();
      const { data: item } = await admin
        .from("items")
        .select("captured_from, source, canonical_url")
        .eq("id", body.id)
        .single();
      expect(item).toEqual({
        captured_from: "web",
        source: "article",
        canonical_url: "https://blog.example.com/post",
      });
    });
  });
});
