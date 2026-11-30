import { apiFetch, apiRequest, buildUrl } from "./client";
import type {
  KeyCreated,
  SignDocumentInput,
  SignDocumentResult,
  SignatureVerification,
  SigningKeyStatus,
} from "./types";

export function getSigningKey(): Promise<SigningKeyStatus> {
  return apiFetch<SigningKeyStatus>("/signing/key");
}

export function createSigningKey(pin: string): Promise<KeyCreated> {
  return apiFetch<KeyCreated>("/signing/key", { method: "POST", body: { pin } });
}

export function revokeSigningKey(secret: {
  pin?: string;
  password?: string;
}): Promise<SigningKeyStatus> {
  return apiFetch<SigningKeyStatus>("/signing/key/revoke", {
    method: "POST",
    body: secret,
  });
}

export function signFile(
  fileId: string,
  input: SignDocumentInput,
): Promise<SignDocumentResult> {
  return apiFetch<SignDocumentResult>(`/files/${fileId}/sign`, {
    method: "POST",
    body: input,
  });
}

/** Full verification, recomputed from the encrypted file bytes on the server. */
export function getStoredSignature(
  fileId: string,
  filePin?: string,
): Promise<SignatureVerification> {
  return apiFetch<SignatureVerification>(`/files/${fileId}/signature`, {
    headers: filePin ? { "X-File-PIN": filePin } : undefined,
  });
}

export function verifySharedSignature(
  grantId: string,
  fileId: string,
  shareKey: string,
): Promise<SignatureVerification> {
  return apiFetch<SignatureVerification>(
    `/share-grants/${grantId}/files/${fileId}/signature`,
    { method: "POST", body: { share_key: shareKey } },
  );
}

export function verifyUploadedPdf(file: File): Promise<SignatureVerification> {
  const form = new FormData();
  form.append("file", file, file.name);
  return apiFetch<SignatureVerification>("/signatures/verify", {
    method: "POST",
    body: form,
  });
}

/** Public endpoint: no bearer token is attached. */
export async function downloadCaCertificate(): Promise<string> {
  const response = await fetch(buildUrl("/signing/ca.pem"));
  if (!response.ok) throw new Error("Sertifikat Root CA tidak dapat diunduh");
  return response.text();
}

/** Also used by key generation forms that need the raw envelope message. */
export async function getSigningKeyEnvelope() {
  return apiRequest<SigningKeyStatus>("/signing/key");
}
