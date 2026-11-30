"use client";

import { useEffect, useState } from "react";
import { toast } from "sonner";

import { SignatureBadge } from "@/components/signing/signature-badge";
import { SignatureDetailsDialog } from "@/components/signing/signature-details-dialog";
import { TextField } from "@/components/form/text-field";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { friendlyMessage } from "@/lib/api/errors";
import {
  downloadCaCertificate,
  verifyUploadedPdf,
} from "@/lib/api/signing";
import type { SignatureVerification } from "@/lib/api/types";
import { formatDateTime } from "@/lib/format";
import { downloadPem, pemToDer, sha256Hex } from "@/lib/signing/ca";
import {
  useCreateSigningKey,
  useRevokeSigningKey,
  useSigningKeyStatus,
} from "@/lib/signing/queries";

export function SigningView() {
  const { data: keyStatus, isPending, refetch } = useSigningKeyStatus();
  const createKey = useCreateSigningKey();
  const revoke = useRevokeSigningKey();

  const [pin, setPin] = useState("");
  const [revokeSecret, setRevokeSecret] = useState("");
  const [revokeMethod, setRevokeMethod] = useState<"pin" | "password">("pin");
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<SignatureVerification | null>(null);
  const [details, setDetails] = useState<SignatureVerification | null>(null);
  const [caPem, setCaPem] = useState<string | null>(null);
  const [caFingerprint, setCaFingerprint] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    void downloadCaCertificate()
      .then(async (pem) => {
        if (!active) return;
        setCaPem(pem);
        setCaFingerprint(await sha256Hex(pemToDer(pem)));
      })
      .catch(() => {
        if (active) setError("Sertifikat Root CA belum tersedia.");
      });
    return () => {
      active = false;
    };
  }, []);

  async function submitCreate(event: React.FormEvent) {
    event.preventDefault();
    setError(null);
    try {
      if (pin.length < 8) {
        setError("PIN tanda tangan minimal 8 karakter.");
        return;
      }
      await createKey.mutateAsync(pin);
      setPin("");
      toast.success("Kunci tanda tangan dan sertifikat berhasil dibuat.");
      void refetch();
    } catch (err) {
      setError(friendlyMessage(err));
    }
  }

  async function submitRevoke(event: React.FormEvent) {
    event.preventDefault();
    setError(null);
    try {
      await revoke.mutateAsync(
        revokeMethod === "pin"
          ? { pin: revokeSecret }
          : { password: revokeSecret },
      );
      setRevokeSecret("");
      toast.success("Kunci tanda tangan dicabut.");
      void refetch();
    } catch (err) {
      setError(friendlyMessage(err));
    }
  }

  async function verify(event: React.ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    setError(null);
    setResult(null);
    try {
      setResult(await verifyUploadedPdf(file));
    } catch (err) {
      setError(friendlyMessage(err));
    } finally {
      event.target.value = "";
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-2xl font-semibold">Tanda tangan digital</h1>
      <section className="flex flex-col gap-3 rounded-lg border p-5">
        <div>
          <h2 className="text-lg font-semibold">Kunci tanda tangan Anda</h2>
          <p className="text-muted-foreground mt-1 text-sm">
            Satu pasangan RSA-3072 per akun, dilindungi PIN dan sertifikat dari SiArsip Root CA.
          </p>
        </div>

        {isPending ? (
          <p className="text-muted-foreground text-sm">Memuat status kunci…</p>
        ) : keyStatus?.has_key ? (
          <div className="flex flex-col gap-3 text-sm">
            <div className="grid gap-2 sm:grid-cols-2">
              <p>
                <span className="text-muted-foreground">Penanda tangan: </span>
                {keyStatus.subject}
              </p>
              <p>
                <span className="text-muted-foreground">Dibuat: </span>
                {formatDateTime(keyStatus.created_at)}
              </p>
            </div>
            <p className="font-mono break-all text-xs">{keyStatus.fingerprint}</p>
            {keyStatus.certificate_pem && (
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="self-start"
                onClick={() => downloadPem(keyStatus.certificate_pem as string, "sertifikat-saya.pem")}
              >
                Unduh sertifikat saya
              </Button>
            )}
            {keyStatus.failed_attempts > 0 && (
              <p className="text-destructive text-sm">
                {keyStatus.failed_attempts} percobaan PIN gagal
                {keyStatus.locked_until
                  ? ` · terkunci sampai ${formatDateTime(keyStatus.locked_until)}`
                  : ""}
              </p>
            )}
            <form onSubmit={submitRevoke} className="flex flex-wrap items-end gap-2">
              <div className="w-full sm:w-40">
                <label className="text-muted-foreground text-xs">Cabut dengan</label>
                <Select
                  value={revokeMethod}
                  onValueChange={(value) => setRevokeMethod(value as "pin" | "password")}
                >
                  <SelectTrigger className="mt-1.5 w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="pin">PIN tanda tangan</SelectItem>
                    <SelectItem value="password">Password login</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              <div className="w-full sm:w-72">
                <TextField
                  label={revokeMethod === "pin" ? "PIN tanda tangan" : "Password login"}
                  type="password"
                  autoComplete="off"
                  value={revokeSecret}
                  disabled={revoke.isPending}
                  hint={
                    revokeMethod === "password"
                      ? "Gunakan ini jika PIN tanda tangan lupa."
                      : undefined
                  }
                  onChange={(event) => setRevokeSecret(event.target.value)}
                />
              </div>
              <Button type="submit" variant="destructive" disabled={revoke.isPending}>
                {revoke.isPending ? "Mencabut…" : "Cabut kunci"}
              </Button>
            </form>
          </div>
        ) : (
          <form onSubmit={submitCreate} className="flex flex-wrap items-end gap-2">
            <div className="w-full sm:w-80">
              <TextField
                label="PIN tanda tangan (min. 8 karakter)"
                type="password"
                autoComplete="off"
                value={pin}
                disabled={createKey.isPending}
                hint="Berbeda dari password login. Simpan baik-baik; tidak dapat dikembalikan."
                onChange={(event) => setPin(event.target.value)}
              />
            </div>
            <Button type="submit" disabled={createKey.isPending}>
              {createKey.isPending ? "Membuat…" : "Buat kunci"}
            </Button>
          </form>
        )}
      </section>

      {error && (
        <p role="alert" className="bg-destructive/10 text-destructive rounded-lg px-3 py-2 text-sm">
          {error}
        </p>
      )}

      <section className="flex flex-col gap-3 rounded-lg border p-5">
        <div>
          <h2 className="text-lg font-semibold">Periksa PDF dari mana pun</h2>
          <p className="text-muted-foreground mt-1 text-sm">
            File hanya diperiksa, tidak disimpan. Maksimal 100 MB.
          </p>
        </div>
        <input
          type="file"
          accept="application/pdf,.pdf"
          onChange={(event) => void verify(event)}
          className="text-muted-foreground text-sm"
          aria-label="PDF untuk diverifikasi"
        />
        {result && (
          <div className="bg-muted/50 flex flex-wrap items-center gap-3 rounded-lg border p-4">
            <SignatureBadge
              status={result.status}
              onClick={() => setDetails(result)}
            />
            <p className="text-sm">{result.detail}</p>
            <Button type="button" variant="link" size="sm" onClick={() => setDetails(result)}>
              Detail
            </Button>
          </div>
        )}
      </section>

      <section className="flex flex-col gap-3 rounded-lg border p-5">
        <div>
          <h2 className="text-lg font-semibold">Verifikasi di Adobe Acrobat Reader</h2>
          <p className="text-muted-foreground mt-1 text-sm">
            Percayai Root CA SiArsip sekali, lalu PDF bertanda tangan dinyatakan valid di pembaca
            pihak ketiga.
          </p>
        </div>
        {caPem ? (
          <>
            <pre className="bg-muted/50 max-h-32 overflow-auto rounded-lg border p-3 text-xs">
              {caPem}
            </pre>
            <p className="text-muted-foreground font-mono break-all text-xs">
              SHA-256: {caFingerprint ?? "menghitung…"}
            </p>
            <Button
              type="button"
              variant="outline"
              className="self-start"
              onClick={() => downloadPem(caPem, "siarsip-root-ca.pem")}
            >
              Unduh siarsip-root-ca.pem
            </Button>
            <ol className="text-muted-foreground ml-5 list-decimal text-sm">
              <li>Simpan file PEM di atas.</li>
              <li>
                Di Adobe Reader: Edit → Preferences → Signatures → Identities &amp; Trusted
                Certificates → impor PEM dan centang “Use this certificate as a trusted root”.
              </li>
              <li>Buka PDF bertanda tangan; status harus “Signature is valid”.</li>
            </ol>
          </>
        ) : (
          <p className="text-muted-foreground text-sm">Memuat sertifikat Root CA…</p>
        )}
      </section>

      <SignatureDetailsDialog result={details} onOpenChange={(open) => !open && setDetails(null)} />
    </div>
  );
}
