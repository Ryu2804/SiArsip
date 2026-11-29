/**
 * The share token is `SIA-SHARE-1.<grant uuid>.<base64url RSA-OAEP ciphertext>`.
 * Only the requester's private key can open it, and the OAEP label binds the
 * ciphertext to the grant id so a token cannot be replayed on another grant.
 */

export const SHARE_TOKEN_PREFIX = "SIA-SHARE-1";

const UUID_PATTERN =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const BASE64URL_PATTERN = /^[A-Za-z0-9_-]+$/;

export interface ParsedShareToken {
  grantId: string;
  ciphertext: Uint8Array<ArrayBuffer>;
}

export function parseShareToken(raw: string): ParsedShareToken {
  const token = raw.trim();
  const parts = token.split(".");
  if (parts.length !== 3 || parts[0] !== SHARE_TOKEN_PREFIX) {
    throw new Error("Format token harus SIA-SHARE-1.<grant_id>.<data>.");
  }
  if (!UUID_PATTERN.test(parts[1])) {
    throw new Error("Grant id di dalam token tidak valid.");
  }
  if (!BASE64URL_PATTERN.test(parts[2])) {
    throw new Error("Isi token bukan base64url yang valid.");
  }

  const padded = parts[2] + "=".repeat((4 - (parts[2].length % 4)) % 4);
  const binary = atob(padded.replace(/-/g, "+").replace(/_/g, "/"));
  const ciphertext = Uint8Array.from(binary, (char) => char.charCodeAt(0));
  if (ciphertext.length < 256) {
    throw new Error("Isi token terlalu pendek untuk RSA-OAEP.");
  }

  return { grantId: parts[1].toLowerCase(), ciphertext };
}

/**
 * Decrypt the token with the request's private key and return K_share as the
 * standard base64 string the API expects. The key never leaves this function.
 */
export async function decryptShareToken(
  rawToken: string,
  privateKey: CryptoKey,
): Promise<{ grantId: string; shareKey: string }> {
  const { grantId, ciphertext } = parseShareToken(rawToken);
  let plaintext: ArrayBuffer;
  try {
    plaintext = await crypto.subtle.decrypt(
      {
        name: "RSA-OAEP",
        label: new TextEncoder().encode(grantId),
      },
      privateKey,
      ciphertext,
    );
  } catch {
    throw new Error(
      "Token tidak dapat dibuka dengan kunci perangkat ini. Pastikan token berasal dari permintaan yang dibuat di browser ini.",
    );
  }

  const key = new Uint8Array(plaintext);
  if (key.length !== 32) {
    throw new Error("Isi token bukan kunci berbagi 256-bit yang valid.");
  }
  let binary = "";
  for (const byte of key) binary += String.fromCharCode(byte);
  return { grantId, shareKey: btoa(binary) };
}

/** Message sent through WhatsApp/email: the token is the secret, so no patient data. */
export function shareTokenMessage(token: string, expiresAt?: string): string {
  const lines = [
    "Token akses SiArsip",
    "",
    "Buka aplikasi SiArsip, pilih Berbagi → Buka akses, lalu tempel token berikut:",
    "",
    token,
    "",
    "Token ini hanya dapat dibuka di perangkat peminta dan berisi kunci akses. Jangan teruskan ke orang lain.",
  ];
  if (expiresAt) {
    lines.push("", `Berlaku sampai: ${new Date(expiresAt).toLocaleString("id-ID")}.`);
  }
  return lines.join("\n");
}

export function whatsappLink(token: string, expiresAt?: string): string {
  return `https://wa.me/?text=${encodeURIComponent(shareTokenMessage(token, expiresAt))}`;
}

export function mailtoLink(token: string, expiresAt?: string): string {
  const subject = encodeURIComponent("Token akses SiArsip");
  const body = encodeURIComponent(shareTokenMessage(token, expiresAt));
  return `mailto:?subject=${subject}&body=${body}`;
}
