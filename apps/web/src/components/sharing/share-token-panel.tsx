"use client";

import { QRCodeSVG } from "qrcode.react";
import { toast } from "sonner";

import { Button, buttonVariants } from "@/components/ui/button";
import { formatFingerprint } from "@/lib/sharing/keys";
import { mailtoLink, shareTokenMessage, whatsappLink } from "@/lib/sharing/token";
import { cn } from "@/lib/utils";

interface ShareTokenPanelProps {
  token: string;
  expiresAt: string;
  fingerprint: string;
  /** Extra explanation under the warning, e.g. "grant baru dibuat". */
  note?: string;
  onDone?: () => void;
}

/**
 * The token is the only copy of K_share for the requester, so it is shown as
 * selectable text and a QR code, never as a hidden clipboard-only value.
 */
export function ShareTokenPanel({
  token,
  expiresAt,
  fingerprint,
  note,
  onDone,
}: ShareTokenPanelProps) {
  async function copy() {
    try {
      await navigator.clipboard.writeText(token);
      toast.success("Token disalin ke clipboard.");
    } catch {
      toast.error("Tidak dapat menyalin otomatis. Pilih teks token lalu salin manual.");
    }
  }

  const message = shareTokenMessage(token, expiresAt);

  return (
    <div className="flex flex-col gap-4">
      <div
        role="alert"
        className="rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-sm"
      >
        <p className="font-medium">Token ini adalah kunci akses.</p>
        <p className="text-muted-foreground mt-1">
          Kirim hanya kepada peminta melalui saluran yang sudah Anda percaya. Siapa pun yang
          memegang token dan perangkat peminta dapat membuka data yang dibagikan.
        </p>
        {note && <p className="text-muted-foreground mt-1">{note}</p>}
      </div>

      <div className="flex flex-col items-center gap-3 sm:flex-row sm:items-start">
        <div
          role="img"
          aria-label="Kode QR berisi token akses"
          className="bg-white w-fit rounded-lg border p-2"
        >
          <QRCodeSVG value={token} size={168} level="M" />
        </div>
        <div className="flex min-w-0 flex-1 flex-col gap-2">
          <p className="text-muted-foreground text-xs">Token akses</p>
          <code className="bg-muted max-h-40 overflow-auto rounded-lg p-3 font-mono text-xs break-all whitespace-pre-wrap select-all">
            {token}
          </code>
          <p className="text-muted-foreground text-xs">
            Berlaku sampai {new Date(expiresAt).toLocaleString("id-ID")}.
          </p>
        </div>
      </div>

      <div className="flex flex-col gap-1.5">
        <p className="text-muted-foreground text-xs">Fingerprint perangkat peminta</p>
        <code className="font-mono text-sm break-all">{formatFingerprint(fingerprint)}</code>
      </div>

      <div className="flex flex-wrap gap-2">
        <Button type="button" onClick={copy}>
          Salin token
        </Button>
        <a
          href={whatsappLink(token, expiresAt)}
          target="_blank"
          rel="noreferrer"
          className={cn(buttonVariants({ variant: "outline" }))}
        >
          Kirim via WhatsApp
        </a>
        <a
          href={mailtoLink(token, expiresAt)}
          className={cn(buttonVariants({ variant: "outline" }))}
        >
          Kirim via email
        </a>
        {onDone && (
          <Button type="button" variant="ghost" onClick={onDone}>
            Selesai
          </Button>
        )}
      </div>

      <details className="text-sm">
        <summary className="text-muted-foreground cursor-pointer">Pratinjau pesan</summary>
        <pre className="bg-muted mt-2 rounded-lg p-3 text-xs whitespace-pre-wrap">{message}</pre>
      </details>
    </div>
  );
}
