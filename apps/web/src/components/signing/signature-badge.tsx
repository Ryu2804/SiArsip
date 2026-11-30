"use client";

import { Badge } from "@/components/ui/badge";
import type { SignatureStatus } from "@/lib/api/types";
import { SIGNATURE_LABELS, SIGNATURE_TONES } from "@/lib/signing/status";

export function SignatureBadge({
  status,
  onClick,
}: {
  status: SignatureStatus;
  onClick?: () => void;
}) {
  const badge = (
    <Badge variant={SIGNATURE_TONES[status]} className="shrink-0">
      {SIGNATURE_LABELS[status] ?? status}
    </Badge>
  );
  if (!onClick) return badge;
  return (
    <button
      type="button"
      onClick={onClick}
      className="focus-visible:ring-ring rounded-md focus-visible:outline-none focus-visible:ring-2"
      aria-label={`Lihat detail: ${SIGNATURE_LABELS[status] ?? status}`}
    >
      {badge}
    </button>
  );
}
