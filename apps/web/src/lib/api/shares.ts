import {
  apiFetch,
  apiRequest,
  authHeaders,
  buildUrl,
  parseApiError,
  reportUnauthorized,
} from "./client";
import { ApiError } from "./errors";
import type {
  IncomingShareRequest,
  Meta,
  OutgoingShareRequest,
  ShareApproveInput,
  ShareApproveResult,
  ShareGrantAction,
  ShareGrantLog,
  ShareRequestInput,
  ShareTokenResult,
  ShareUnlockResult,
} from "./types";

export interface SharePage<T> {
  items: T[];
  meta: Meta;
}

async function listPage<T>(
  path: string,
  page: number,
  size: number,
  signal?: AbortSignal,
): Promise<SharePage<T>> {
  const envelope = await apiRequest<T[]>(path, { query: { page, size }, signal });
  const items = envelope.data ?? [];
  return { items, meta: envelope.meta ?? { page, size, total: items.length } };
}

export function listIncomingShares(
  page: number,
  size: number,
  signal?: AbortSignal,
): Promise<SharePage<IncomingShareRequest>> {
  return listPage("/share-requests/incoming", page, size, signal);
}

export function listOutgoingShares(
  page: number,
  size: number,
  signal?: AbortSignal,
): Promise<SharePage<OutgoingShareRequest>> {
  return listPage("/share-requests/outgoing", page, size, signal);
}

/** Always 202, whether or not the owner email has an account. */
export function createShareRequest(input: ShareRequestInput): Promise<{ status: "accepted" }> {
  return apiFetch("/share-requests", { method: "POST", body: input });
}

export function approveShareRequest(
  requestId: string,
  input: ShareApproveInput,
): Promise<ShareApproveResult> {
  return apiFetch(`/share-requests/${requestId}/approve`, { method: "POST", body: input });
}

export function rejectShareRequest(requestId: string): Promise<ShareGrantAction> {
  return apiFetch(`/share-requests/${requestId}/reject`, { method: "POST" });
}

export function reissueShareToken(grantId: string): Promise<ShareTokenResult> {
  return apiFetch(`/share-grants/${grantId}/reissue-token`, { method: "POST" });
}

export function revokeShareGrant(grantId: string): Promise<ShareGrantAction> {
  return apiFetch(`/share-grants/${grantId}/revoke`, { method: "POST" });
}

export function unlockShareGrant(
  grantId: string,
  shareKey: string,
): Promise<ShareUnlockResult> {
  return apiFetch(`/share-grants/${grantId}/unlock`, {
    method: "POST",
    body: { share_key: shareKey },
  });
}

export function listShareGrantLogs(
  grantId: string,
  page: number,
  size: number,
  signal?: AbortSignal,
): Promise<SharePage<ShareGrantLog>> {
  return listPage(`/share-grants/${grantId}/logs`, page, size, signal);
}

/**
 * Download one shared file. The K_share travels in the POST body, never in a
 * URL, and the server re-verifies the plaintext SHA-256 before sending bytes.
 */
export async function downloadSharedFile(
  grantId: string,
  fileId: string,
  shareKey: string,
  signal?: AbortSignal,
): Promise<Blob> {
  let response: Response;
  try {
    response = await fetch(buildUrl(`/share-grants/${grantId}/files/${fileId}/download`), {
      method: "POST",
      headers: { ...authHeaders(), "Content-Type": "application/json" },
      body: JSON.stringify({ share_key: shareKey }),
      signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(0, "network_error", "Network request failed");
  }

  if (!response.ok) {
    const error = parseApiError(response.status, response.statusText, await response.text());
    if (response.status === 401) reportUnauthorized();
    throw error;
  }
  return response.blob();
}
