"use client";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import type { SignatureVerification } from "@/lib/api/types";
import { formatDateTime } from "@/lib/format";
import { SIGNATURE_LABELS } from "@/lib/signing/status";

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid gap-1 sm:grid-cols-[10rem_minmax(0,1fr)]">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="break-words">{children}</dd>
    </div>
  );
}

export function SignatureDetailsDialog({
  result,
  onOpenChange,
}: {
  result: SignatureVerification | null;
  onOpenChange: (open: boolean) => void;
}) {
  return (
    <Dialog open={result !== null} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Detail tanda tangan digital</DialogTitle>
          <DialogDescription>
            Hasil dihitung ulang dari byte PDF saat ini, bukan dari data yang disimpan.
          </DialogDescription>
        </DialogHeader>
        {result && (
          <div className="flex flex-col gap-4">
            <div>
              <Badge
                variant={
                  result.status === "valid" || result.status === "valid_key_revoked"
                    ? "default"
                    : "destructive"
                }
              >
                {SIGNATURE_LABELS[result.status] ?? result.status}
              </Badge>
              <p className="text-muted-foreground mt-2 text-sm">{result.detail}</p>
            </div>

            <dl className="flex flex-col gap-3 text-sm">
              <Row label="Penanda tangan">
                {result.signer_name || "-"}
                {result.signer_email ? ` · ${result.signer_email}` : ""}
              </Row>
              <Row label="Waktu tanda tangan">
                {formatDateTime(result.signing_time)}
              </Row>
              <Row label="Waktu tercatat server">
                {formatDateTime(result.signed_at)}
              </Row>
              <Row label="Alasan">{result.reason || "-"}</Row>
              <Row label="Sidik jari kunci">
                <span className="font-mono break-all">
                  {result.fingerprint || "-"}
                </span>
              </Row>
              <Row label="Digest dokumen">
                <span className="font-mono break-all">
                  {result.document_digest || "-"}
                </span>
              </Row>
            </dl>

            {result.certificate_pem && (
              <div className="flex flex-col gap-2">
                <p className="text-sm font-medium">Sertifikat penanda tangan</p>
                <pre className="bg-muted/50 max-h-40 overflow-auto rounded-lg border p-3 text-xs">
                  {result.certificate_pem}
                </pre>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => {
                    const blob = new Blob([result.certificate_pem as string], {
                      type: "application/x-pem-file",
                    });
                    const url = URL.createObjectURL(blob);
                    const anchor = document.createElement("a");
                    anchor.href = url;
                    anchor.download = "siarsip-signer.pem";
                    anchor.click();
                    URL.revokeObjectURL(url);
                  }}
                >
                  Unduh sertifikat penanda tangan
                </Button>
              </div>
            )}
          </div>
        )}
        <DialogFooter>
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
            Tutup
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
