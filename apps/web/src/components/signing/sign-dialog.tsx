"use client";

import { useEffect, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { TextAreaField, TextField } from "@/components/form/text-field";
import { downloadFileBlob } from "@/lib/api/files";
import { friendlyMessage } from "@/lib/api/errors";
import type { FileRecord, SignDocumentResult, SigningKeyStatus } from "@/lib/api/types";
import {
  useCreateSigningKey,
  useSignFile,
} from "@/lib/signing/queries";

function countPdfPages(bytes: Uint8Array): number {
  const text = new TextDecoder("latin1").decode(bytes);
  return (text.match(/\/Type\s*\/Page\b/g) ?? []).length;
}

export function SignDialog({
  file,
  keyStatus,
  open,
  onOpenChange,
  onSigned,
}: {
  file: FileRecord | null;
  keyStatus: SigningKeyStatus | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSigned?: (result: SignDocumentResult) => void;
}) {
  const createKey = useCreateSigningKey();
  const sign = useSignFile();
  const [keyPin, setKeyPin] = useState("");
  const [reason, setReason] = useState("");
  const [filePin, setFilePin] = useState("");
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [pages, setPages] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  const needsKey = !keyStatus?.has_key;

  useEffect(() => {
    return () => {
      if (previewUrl) URL.revokeObjectURL(previewUrl);
    };
  }, [previewUrl]);

  async function loadPreview(pin: string) {
    if (!file) return;
    try {
      // The sign endpoint checks the PIN too; this only makes the confirmation
      // screen show the real first page and the real page count.
      const blob = await downloadFileBlob(file.id, undefined, pin || undefined);
      const bytes = new Uint8Array(await blob.arrayBuffer());
      setPages(countPdfPages(bytes) || null);
      setPreviewUrl(URL.createObjectURL(blob));
      setError(null);
    } catch (err) {
      setError(friendlyMessage(err));
    }
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!file) return;
    setError(null);
    try {
      if (needsKey) {
        if (keyPin.length < 8) {
          setError("PIN tanda tangan minimal 8 karakter.");
          return;
        }
        await createKey.mutateAsync(keyPin);
        toast.success("Kunci dan sertifikat tanda tangan berhasil dibuat.");
      } else {
        const result = await sign.mutateAsync({
          fileId: file.id,
          input: {
            pin: keyPin,
            reason: reason.trim() || undefined,
            file_pin: file.has_pin ? filePin || undefined : undefined,
          },
        });
        toast.success("PDF berhasil ditandatangani sebagai salinan baru.");
        onSigned?.(result);
      }
      onOpenChange(false);
    } catch (err) {
      setError(friendlyMessage(err));
    }
  }

  const pending = createKey.isPending || sign.isPending;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>
            {needsKey ? "Buat kunci tanda tangan" : "Tandatangani PDF"}
          </DialogTitle>
          <DialogDescription>
            {needsKey
              ? "Kunci RSA-3072 dibuat sekali per akun dan dilindungi PIN tanda tangan."
              : "File asli tidak diubah. Hasilnya disimpan sebagai salinan bertanda tangan."}
          </DialogDescription>
        </DialogHeader>

        {file && (
          <div className="bg-muted/50 rounded-lg border p-3 text-sm">
            <p className="font-medium">{file.original_name}</p>
            <p className="text-muted-foreground mt-1 text-xs">
              {needsKey
                ? "Setelah kunci dibuat, Anda akan kembali ke layar penandatanganan."
                : `Halaman: ${pages ?? "memuat pratinjau…"}`}
            </p>
          </div>
        )}

        {!needsKey && file && (
          <div className="flex flex-col gap-2">
            <div className="flex items-center gap-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => void loadPreview(file.has_pin ? filePin : "")}
                disabled={pending}
              >
                Muat pratinjau halaman pertama
              </Button>
              {file.has_pin && (
                <span className="text-muted-foreground text-xs">
                  Masukkan PIN file terlebih dahulu untuk pratinjau.
                </span>
              )}
            </div>
            {previewUrl && (
              <iframe
                src={previewUrl}
                title="Pratinjau halaman pertama PDF"
                className="h-64 w-full rounded-lg border bg-white"
              />
            )}
          </div>
        )}

        <form onSubmit={submit} noValidate className="flex flex-col gap-4">
          {error && (
            <p role="alert" className="bg-destructive/10 text-destructive rounded-lg px-3 py-2 text-sm">
              {error}
            </p>
          )}

          <TextField
            label={needsKey ? "PIN tanda tangan (min. 8 karakter)" : "PIN tanda tangan"}
            type="password"
            autoComplete="off"
            value={keyPin}
            disabled={pending}
            hint={needsKey ? "Jangan samakan dengan password login." : undefined}
            onChange={(event) => {
              setKeyPin(event.target.value);
              setError(null);
            }}
          />

          {!needsKey && file?.has_pin && (
            <TextField
              label="PIN file (untuk membuka PDF asli)"
              type="password"
              inputMode="numeric"
              autoComplete="off"
              value={filePin}
              disabled={pending}
              onChange={(event) => setFilePin(event.target.value)}
            />
          )}

          {!needsKey && (
            <TextAreaField
              label="Alasan (opsional)"
              maxLength={200}
              value={reason}
              disabled={pending}
              placeholder="Contoh: Rujukan pasien luka diabetes"
              onChange={(event) => setReason(event.target.value)}
            />
          )}

          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={pending}>
              Batal
            </Button>
            <Button type="submit" disabled={pending}>
              {pending
                ? "Memproses…"
                : needsKey
                  ? "Buat kunci"
                  : "Tandatangani PDF"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
