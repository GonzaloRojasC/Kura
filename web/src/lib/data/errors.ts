export type KuraErrorCode =
  | "invalid_url"
  | "not_found"
  | "not_failed"
  | "unauthorized"
  | "not_configured"
  | "invalid_qr"
  | "invalid_code"
  | "too_many_attempts"
  | "pairing_failed"
  | "unverified_pc"
  | "invalid_name"
  | "space_deleted"
  | "invalid_space"
  | "network"
  | "server";

/** A failed call to the PC, with a code the UI can branch on. */
export class KuraError extends Error {
  readonly code: KuraErrorCode;
  readonly status: number | null;

  constructor(code: KuraErrorCode, message: string, status: number | null = null) {
    super(message);
    this.name = "KuraError";
    this.code = code;
    this.status = status;
  }
}

export const NETWORK_MESSAGE = "Can't reach Kura on this PC. Is kura-server running?";

/** The text to show the owner for any failure. */
export function describeError(error: unknown): string {
  if (error instanceof KuraError) {
    switch (error.code) {
      case "network":
        return NETWORK_MESSAGE;
      case "invalid_url":
        return "That doesn't look like a valid link.";
      case "not_found":
        return "That item no longer exists.";
      case "not_failed":
        return "Only failed items can be retried.";
      case "unauthorized":
        return "Kura on this PC rejected the device token.";
      case "invalid_name":
        return "A space name needs 1 to 60 characters.";
      case "space_deleted":
        return "That space was deleted.";
      case "invalid_space":
        return "That space is not available. Try again.";
      case "not_configured":
        return "Set your PC address and device token in Settings first.";
      case "invalid_qr":
      case "pairing_failed":
      case "unverified_pc":
        return error.message;
      case "invalid_code":
        return "That pairing code has expired or was already used. Generate a new QR on the PC.";
      case "too_many_attempts":
        return "Too many pairing attempts. Wait 5 minutes and try again.";
      default:
        return `Kura on this PC returned an error${error.status ? ` (${error.status})` : ""}.`;
    }
  }
  return error instanceof Error ? error.message : String(error);
}
