"use client";

import { useId, useState } from "react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { friendlyMessage } from "@/lib/api/errors";
import { useCreateShareRequest } from "@/lib/sharing/queries";
import {
  formatFingerprint,
  generateRequesterKey,
  type GeneratedRequesterKey,
} from "@/lib/sharing/keys";

const REASON_MAX = 500;

interface ShareRequestDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function ShareRequestDialog({ open, onOpenChange }: ShareRequestDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Minta akses data</DialogTitle>
          <DialogDescription>
            Permintaan dikirim ke pemilik data. Kunci perangkat dibuat di browser ini dan
            tidak pernah dikirim ke server.
          </DialogDescription>
        </DialogHeader>
        {open && <RequestForm onClose={() => onOpenChange(false)} />}
      </DialogContent>
    </Dialog>
  );
}

function RequestForm({ onClose }: { onClose: () => void }) {
  const id = useId();
  const create = useCreateShareRequest();

  const [ownerEmail, setOwnerEmail] = useState("");
  const [reason, setReason] = useState("");
  const [generated, setGenerated] = useState<GeneratedRequesterKey | null>(null);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setError(null);

    if (!ownerEmail.trim() || !ownerEmail.includes("@")) {
      setError("Masukkan email pemilik data yang valid.");
      return;
    }
    if (!reason.trim()) {
      setError("Tuliskan alasan permintaan.");
      return;
    }

    try {
      // One keypair per request; retries reuse it so the fingerprint the owner
      // confirms is the one that can open the resulting token.
      const key = generated ?? (await generateRequesterKey());
      if (!generated) setGenerated(key);

      await create.mutateAsync({
        owner_email: ownerEmail.trim(),
        reason: reason.trim(),
        requester_public_key: key.publicKeySpki,
      });
      setSent(true);
    } catch (err) {
      setError(friendlyMessage(err));
    }
  }

  if (sent && generated) {
    return (
      <div className="flex flex-col gap-4">
        <div role="status" className="rounded-lg border p-4 text-sm">
          <p className="font-medium">Permintaan terkirim.</p>
          <p className="text-muted-foreground mt-1">
            Jika email tersebut terdaftar, pemilik akan melihat permintaan ini beserta
            fingerprint perangkat Anda. Tidak ada informasi apakah email terdaftar yang
            ditampilkan di sini.
          </p>
        </div>

        <div className="flex flex-col gap-1.5">
          <p className="text-muted-foreground text-xs">Fingerprint perangkat ini</p>
          <code className="bg-muted rounded-lg p-3 font-mono text-sm break-all">
            {formatFingerprint(generated.fingerprint)}
          </code>
          <p className="text-muted-foreground text-xs">
            Cocokkan saat pemilik meminta konfirmasi. Kunci privat hanya tersimpan di browser
            ini; bila data browser dihapus, token tidak dapat dibuka lagi.
          </p>
        </div>

        <DialogFooter>
          <Button type="button" onClick={onClose}>
            Selesai
          </Button>
        </DialogFooter>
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
        <Label htmlFor={`${id}-owner`}>Email pemilik data *</Label>
        <Input
          id={`${id}-owner`}
          type="email"
          autoComplete="email"
          placeholder="dokter@contoh.id"
          value={ownerEmail}
          disabled={create.isPending}
          onChange={(event) => setOwnerEmail(event.target.value)}
        />
      </div>

      <div className="flex flex-col gap-1.5">
        <Label htmlFor={`${id}-reason`}>Alasan *</Label>
        <textarea
          id={`${id}-reason`}
          rows={3}
          maxLength={REASON_MAX}
          value={reason}
          disabled={create.isPending}
          onChange={(event) => setReason(event.target.value)}
          placeholder="Misalnya: konsultasi lanjutan untuk pasien rujukan."
          className="border-input placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-ring/50 dark:bg-input/30 min-h-20 w-full rounded-lg border bg-transparent px-2.5 py-2 text-base outline-none focus-visible:ring-3 disabled:cursor-not-allowed disabled:opacity-50 md:text-sm"
        />
        <p className="text-muted-foreground text-xs">
          {reason.length}/{REASON_MAX} karakter. Alasan dienkripsi di server.
        </p>
      </div>

      <p className="text-muted-foreground text-xs">
        Saat dikirim, browser membuat pasangan kunci RSA-OAEP 3072-bit. Kunci privat tidak
        dapat diekspor dan disimpan di IndexedDB perangkat ini.
      </p>

      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose} disabled={create.isPending}>
          Batal
        </Button>
        <Button type="submit" disabled={create.isPending}>
          {create.isPending ? "Membuat kunci & mengirim…" : "Buat kunci & kirim permintaan"}
        </Button>
      </DialogFooter>
    </form>
  );
}
