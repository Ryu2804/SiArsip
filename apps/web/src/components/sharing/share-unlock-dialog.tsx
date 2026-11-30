"use client";

import { useId, useState } from "react";
import { toast } from "sonner";

import { SignatureBadge } from "@/components/signing/signature-badge";
import { SignatureDetailsDialog } from "@/components/signing/signature-details-dialog";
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
import { Label } from "@/components/ui/label";
import { friendlyMessage } from "@/lib/api/errors";
import { downloadSharedFile, unlockShareGrant } from "@/lib/api/shares";
import { verifySharedSignature } from "@/lib/api/signing";
import type {
  ShareFile,
  ShareUnlockResult,
  SignatureVerification,
} from "@/lib/api/types";
import { formatBytes } from "@/lib/files/rules";
import { saveBlob } from "@/lib/files/save";
import { formatDate, maskNik } from "@/lib/format";
import {
  decryptShareToken,
  parseShareToken,
} from "@/lib/sharing/token";
import { listStoredKeys } from "@/lib/sharing/keys";
import { sha256Hex } from "@/lib/sharing/verify";

interface ShareUnlockDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function ShareUnlockDialog({ open, onOpenChange }: ShareUnlockDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Buka akses dengan token</DialogTitle>
          <DialogDescription>
            Tempel token yang Anda terima dari pemilik data. Token dibuka di perangkat ini;
            kunci berbagi tidak dikirim ke server selain untuk membuka akses.
          </DialogDescription>
        </DialogHeader>
        {open && <UnlockForm onClose={() => onOpenChange(false)} />}
      </DialogContent>
    </Dialog>
  );
}

function UnlockForm({ onClose }: { onClose: () => void }) {
  const id = useId();
  const [token, setToken] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [unlocked, setUnlocked] = useState<ShareUnlockResult | null>(null);
  const [shareKey, setShareKey] = useState<string | null>(null);
  const [busyFileId, setBusyFileId] = useState<string | null>(null);
  const [showNik, setShowNik] = useState(false);
  const [signatureResults, setSignatureResults] = useState<
    Record<string, SignatureVerification>
  >({});
  const [signatureDetails, setSignatureDetails] =
    useState<SignatureVerification | null>(null);

  async function paste() {
    try {
      const text = await navigator.clipboard.readText();
      setToken(text);
      setError(null);
    } catch {
      toast.error("Tidak dapat membaca clipboard. Tempel token secara manual.");
    }
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setError(null);

    let parsed;
    try {
      parsed = parseShareToken(token);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Token tidak valid.");
      return;
    }

    setPending(true);
    try {
      const keys = await listStoredKeys();
      if (keys.length === 0) {
        setError(
          "Tidak ada kunci perangkat di browser ini. Token hanya dapat dibuka di browser tempat permintaan akses dibuat.",
        );
        return;
      }

      let opened: { grantId: string; shareKey: string } | null = null;
      for (const key of keys) {
        try {
          opened = await decryptShareToken(token, key.privateKey);
          break;
        } catch {
          // Wrong device key; try the next one. Nothing reaches the server yet.
        }
      }

      if (!opened) {
        setError(
          "Token tidak dapat dibuka dengan kunci di perangkat ini. Pastikan token berasal dari permintaan yang dibuat di browser ini.",
        );
        return;
      }
      if (opened.grantId !== parsed.grantId) {
        setError("Grant id di dalam token tidak konsisten.");
        return;
      }

      const result = await unlockShareGrant(opened.grantId, opened.shareKey);
      setShareKey(opened.shareKey);
      setUnlocked(result);
      toast.success("Akses dibuka. Data pasien ditampilkan sesuai file yang dibagikan.");
    } catch (err) {
      setError(friendlyMessage(err));
    } finally {
      setPending(false);
    }
  }

  async function download(file: ShareFile) {
    if (!unlocked || !shareKey) return;
    setBusyFileId(file.id);
    try {
      const blob = await downloadSharedFile(unlocked.grant_id, file.id, shareKey);
      const digest = await sha256Hex(blob);
      if (digest !== file.sha256) {
        toast.error("SHA-256 unduhan tidak cocok. File tidak disimpan.");
        return;
      }
      saveBlob(blob, file.original_name);
      toast.success(`“${file.original_name}” diunduh dan integritasnya terverifikasi.`);
    } catch (err) {
      toast.error(friendlyMessage(err));
    } finally {
      setBusyFileId(null);
    }
  }

  async function verifySignature(file: ShareFile) {
    if (!unlocked || !shareKey) return;
    setBusyFileId(file.id);
    try {
      const result = await verifySharedSignature(
        unlocked.grant_id,
        file.id,
        shareKey,
      );
      setSignatureResults((current) => ({ ...current, [file.id]: result }));
      setSignatureDetails(result);
    } catch (err) {
      toast.error(friendlyMessage(err));
    } finally {
      setBusyFileId(null);
    }
  }

  if (unlocked) {
    return (
      <div className="flex flex-col gap-4">
        <div className="bg-muted/50 rounded-lg border p-3 text-sm">
          <p className="font-medium">Akses aktif sampai {new Date(unlocked.expires_at).toLocaleString("id-ID")}</p>
          <p className="text-muted-foreground mt-1">
            Kunci berbagi hanya tersimpan di memori dialog ini dan tidak ditulis ke
            penyimpanan browser.
          </p>
        </div>

        <dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
          <Field label="Nama">{unlocked.patient.name}</Field>
          <Field label="No. RM">
            <span className="font-mono">{unlocked.patient.mrn}</span>
          </Field>
          <Field label="Tanggal lahir">{formatDate(unlocked.patient.birth_date)}</Field>
          <Field label="NIK">
            <span className="inline-flex items-center gap-2">
              <span className="font-mono">
                {showNik ? (unlocked.patient.nik ?? "-") : maskNik(unlocked.patient.nik)}
              </span>
              {unlocked.patient.nik && (
                <button
                  type="button"
                  onClick={() => setShowNik((value) => !value)}
                  className="text-muted-foreground hover:text-foreground focus-visible:ring-ring rounded text-xs underline underline-offset-4 focus-visible:outline-none focus-visible:ring-2"
                >
                  {showNik ? "Sembunyikan" : "Tampilkan"}
                </button>
              )}
            </span>
          </Field>
          <Field label="Diagnosis">{unlocked.patient.diagnosis ?? "-"}</Field>
        </dl>

        <div className="flex flex-col gap-2">
          <p className="text-sm font-medium">File yang dibagikan</p>
          <ul className="divide-y rounded-lg border">
            {unlocked.files.map((file) => (
              <li key={file.id} className="flex flex-wrap items-center gap-3 p-3 text-sm">
                <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                  <span className="truncate font-medium" title={file.original_name}>
                    {file.original_name}
                  </span>
                  <span className="text-muted-foreground text-xs">
                    {formatBytes(file.size_bytes)} · SHA-256 {file.sha256.slice(0, 12)}…
                  </span>
                </span>
                <Badge variant="outline">Hanya baca</Badge>
                {file.signature && (
                  <SignatureBadge
                    status={file.signature.status}
                    onClick={() => {
                      const cached = signatureResults[file.id];
                      if (cached) setSignatureDetails(cached);
                      else void verifySignature(file);
                    }}
                  />
                )}
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={busyFileId === file.id}
                  onClick={() => download(file)}
                >
                  {busyFileId === file.id ? "Mengunduh…" : "Unduh"}
                </Button>
                {file.mime_type === "application/pdf" && (
                  <Button
                    type="button"
                    variant="secondary"
                    size="sm"
                    disabled={busyFileId === file.id}
                    onClick={() => void verifySignature(file)}
                  >
                    Cek tanda tangan
                  </Button>
                )}
              </li>
            ))}
          </ul>
        </div>

        <DialogFooter>
          <Button type="button" variant="outline" onClick={onClose}>
            Tutup
          </Button>
        </DialogFooter>
        <SignatureDetailsDialog
          result={signatureDetails}
          onOpenChange={(open) => {
            if (!open) setSignatureDetails(null);
          }}
        />
      </div>
    );
  }

  return (
    <form onSubmit={submit} noValidate className="flex flex-col gap-4">
      {error && (
        <p role="alert" className="bg-destructive/10 text-destructive rounded-lg px-3 py-2 text-sm">
          {error}
        </p>
      )}

      <div className="flex flex-col gap-1.5">
        <div className="flex items-center justify-between gap-2">
          <Label htmlFor={`${id}-token`}>Token akses *</Label>
          <Button type="button" variant="ghost" size="sm" onClick={paste} disabled={pending}>
            Tempel
          </Button>
        </div>
        <textarea
          id={`${id}-token`}
          rows={5}
          value={token}
          disabled={pending}
          onChange={(event) => {
            setToken(event.target.value);
            setError(null);
          }}
          placeholder="SIA-SHARE-1.xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx.xxxxxxxx…"
          className="border-input placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-ring/50 dark:bg-input/30 min-h-28 w-full rounded-lg border bg-transparent px-2.5 py-2 font-mono text-xs break-all outline-none focus-visible:ring-3 disabled:cursor-not-allowed disabled:opacity-50"
        />
        <p className="text-muted-foreground text-xs">
          Token berisi kunci berbagi yang dienkripsi untuk kunci publik perangkat ini. Jangan
          bagikan token kepada orang lain.
        </p>
      </div>

      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose} disabled={pending}>
          Batal
        </Button>
        <Button type="submit" disabled={pending}>
          {pending ? "Membuka akses…" : "Buka akses"}
        </Button>
      </DialogFooter>
    </form>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-0.5">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="break-words">{children}</dd>
    </div>
  );
}
