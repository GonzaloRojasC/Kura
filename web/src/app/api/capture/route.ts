import { isAuthRetryableFetchError, type AuthError } from "@supabase/supabase-js";

import { InvalidUrlError, normalizeUrl } from "@/lib/capture/normalize-url";
import { createAdminClient } from "@/lib/supabase/admin";

const CAPTURED_FROM = ["android", "ios", "extension", "web"] as const;
type CapturedFrom = (typeof CAPTURED_FROM)[number];

interface CaptureRow {
  item_id: string;
  item_status: string;
  duplicate: boolean;
}

/**
 * Saves a shared link for the signed-in user.
 *
 * Request: `Authorization: Bearer <Supabase access token>` and a JSON body
 * `{ "url": string, "capturedFrom"?: "android" | "ios" | "extension" | "web" }`.
 * Responses: 201 new item, 200 already saved (`duplicate: true`),
 * 400 invalid body or URL (see normalizeUrl for the URL rules),
 * 401 missing or invalid session, 503 Supabase Auth unreachable.
 */
export async function POST(request: Request): Promise<Response> {
  const token = readBearerToken(request.headers.get("authorization"));
  if (!token) {
    return error(401, "missing_token");
  }

  const admin = createAdminClient();
  const { data: auth, error: authError } = await admin.auth.getUser(token);
  if (authError && isAuthUnavailable(authError)) {
    // Not the client's fault: it must keep its session and retry later.
    console.error("auth.getUser failed", authError);
    return error(503, "auth_unavailable");
  }
  if (authError || !auth.user) {
    return error(401, "invalid_token");
  }

  const body = await readBody(request);
  if (!body) {
    return error(400, "invalid_body");
  }

  let normalized;
  try {
    normalized = normalizeUrl(body.url);
  } catch (cause) {
    if (cause instanceof InvalidUrlError) {
      return error(400, "invalid_url");
    }
    throw cause;
  }

  const { data, error: captureError } = await admin.rpc("capture_item", {
    p_owner_id: auth.user.id,
    p_url: body.url.trim(),
    p_canonical_url: normalized.canonicalUrl,
    p_source: normalized.source,
    p_captured_from: body.capturedFrom,
  });
  const row = (data as CaptureRow[] | null)?.[0];
  if (captureError || !row) {
    console.error("capture_item failed", captureError);
    return error(500, "capture_failed");
  }

  return Response.json(
    { id: row.item_id, status: row.item_status, duplicate: row.duplicate },
    { status: row.duplicate ? 200 : 201 },
  );
}

/**
 * Network failures, rate limiting (429) and 5xx answers mean Auth could not
 * check the token, not that the token is bad.
 */
function isAuthUnavailable(authError: AuthError): boolean {
  const status = authError.status ?? 0;
  return isAuthRetryableFetchError(authError) || status === 429 || status >= 500;
}

function readBearerToken(header: string | null): string | null {
  const match = header?.match(/^Bearer\s+(.+)$/i);
  return match ? match[1].trim() : null;
}

async function readBody(
  request: Request,
): Promise<{ url: string; capturedFrom: CapturedFrom } | null> {
  let json: unknown;
  try {
    json = await request.json();
  } catch {
    return null;
  }
  if (typeof json !== "object" || json === null) {
    return null;
  }
  const { url, capturedFrom = "web" } = json as Record<string, unknown>;
  if (typeof url !== "string" || !CAPTURED_FROM.includes(capturedFrom as CapturedFrom)) {
    return null;
  }
  return { url, capturedFrom: capturedFrom as CapturedFrom };
}

function error(status: number, code: string): Response {
  return Response.json({ error: code }, { status });
}
