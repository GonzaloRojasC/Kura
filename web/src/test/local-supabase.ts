import { execSync } from "node:child_process";
import path from "node:path";

interface LocalSupabase {
  url: string;
  publishableKey: string;
  secretKey: string;
}

/**
 * Reads the running local stack (`npx supabase start`) and exposes it through
 * the same environment variables the app reads in production.
 */
export function useLocalSupabase(): LocalSupabase {
  const repoRoot = path.resolve(process.cwd(), "..");
  let raw: string;
  try {
    raw = execSync("npx supabase status -o json", { cwd: repoRoot, encoding: "utf8" });
  } catch {
    throw new Error("Local Supabase is not running. Start it with `npx supabase start`.");
  }
  const status = JSON.parse(raw.slice(raw.indexOf("{")));
  const local = {
    url: status.API_URL as string,
    publishableKey: status.PUBLISHABLE_KEY as string,
    secretKey: status.SECRET_KEY as string,
  };

  process.env.NEXT_PUBLIC_SUPABASE_URL = local.url;
  process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY = local.publishableKey;
  process.env.SUPABASE_SECRET_KEY = local.secretKey;
  return local;
}
