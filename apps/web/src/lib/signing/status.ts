import type { SignatureStatus } from "@/lib/api/types";

export const SIGNATURE_LABELS: Record<SignatureStatus, string> = {
  valid: "Tanda tangan sah",
  valid_key_revoked: "Sah · kunci dicabut",
  modified_after: "Diubah setelah ditandatangani",
  invalid: "Tanda tangan tidak sah",
  unknown_signer: "Penanda tangan tidak dikenal",
  unsigned: "Tidak bertanda tangan",
  unreadable: "Tanda tangan rusak",
};

export type BadgeTone = "default" | "secondary" | "destructive" | "outline";

export const SIGNATURE_TONES: Record<SignatureStatus, BadgeTone> = {
  valid: "default",
  valid_key_revoked: "secondary",
  modified_after: "destructive",
  invalid: "destructive",
  unknown_signer: "destructive",
  unsigned: "outline",
  unreadable: "outline",
};

export function signatureLabel(status: SignatureStatus): string {
  return SIGNATURE_LABELS[status] ?? status;
}
