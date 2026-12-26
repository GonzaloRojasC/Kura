import { ERRORS } from "@/lib/i18n/errors";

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
  | "cycle"
  | "invalid_vault"
  | "agent_unavailable"
  | "invalid_question"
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

export const NETWORK_MESSAGE = ERRORS.network;

/** The text to show the owner for any failure. */
export function describeError(error: unknown): string {
  if (error instanceof KuraError) {
    switch (error.code) {
      case "network":
        return NETWORK_MESSAGE;
      case "invalid_url":
        return ERRORS.invalidUrl;
      case "not_found":
        return ERRORS.notFound;
      case "not_failed":
        return ERRORS.notFailed;
      case "unauthorized":
        return ERRORS.unauthorized;
      case "invalid_name":
        return ERRORS.invalidName;
      case "invalid_vault":
        return ERRORS.invalidVault;
      case "space_deleted":
        return ERRORS.spaceDeleted;
      case "invalid_space":
        return ERRORS.invalidSpace;
      case "cycle":
        return ERRORS.spaceCycle;
      case "agent_unavailable":
        return ERRORS.agentUnavailable;
      case "invalid_question":
        return ERRORS.invalidQuestion;
      case "not_configured":
        return ERRORS.notConfigured;
      case "invalid_qr":
      case "pairing_failed":
      case "unverified_pc":
        return error.message;
      case "invalid_code":
        return ERRORS.invalidCode;
      case "too_many_attempts":
        return ERRORS.tooManyAttempts;
      default:
        return ERRORS.server(error.status);
    }
  }
  return error instanceof Error ? error.message : String(error);
}
