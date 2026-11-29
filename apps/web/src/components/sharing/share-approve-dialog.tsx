"use client";

import { useId, useState } from "react";
import { toast } from "sonner";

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
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { friendlyMessage } from "@/lib/api/errors";
import type {
  FileRecord,
  IncomingShareRequest,
  ShareApproveResult,
} from "@/lib/api/types";
import { usePatientFiles } from "@/lib/files/queries";
import { formatBytes, getCategory } from "@/lib/files/rules";
import { usePatients } from "@/lib/patients/queries";
import { formatFingerprint } from "@/lib/sharing/keys";
import { useApproveShareRequest } from "@/lib/sharing/queries";
import { ShareTokenPanel } from "@/components/sharing/share-token-panel";

const EXPIRY_ITEMS = [
  { value: "1", label: "1 hari" },
  { value: "7", label: "7 hari" },
  { value: "30", label: "30 hari" },
];

interface ShareApproveDialogProps {
  request: IncomingShareRequest | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function ShareApproveDialog({ request, open, onOpenChange }: ShareApproveDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Setujui permintaan akses</DialogTitle>
          <DialogDescription>
            Pilih pasien dan file yang dibagikan. Peminta hanya dapat membaca file yang Anda
            pilih.
          </DialogDescription>
        </DialogHeader>
        {open && request && (
          <ApproveForm request={request} onClose={() => onOpenChange(false)} />
        )}
      </DialogContent>
    </Dialog>
  );
}

function ApproveForm({
  request,
  onClose,
}: {
  request: IncomingShareRequest;
  onClose: () => void;
}) {
  const id = useId();
  const patients = usePatients(1, 100);
  const approve = useApproveShareRequest(request.id);

  const [patientId, setPatientId] = useState<string | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [expiresInDays, setExpiresInDays] = useState<"1" | "7" | "30">("7");
  const [confirmed, setConfirmed] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<ShareApproveResult | null>(null);

  const patientItems = (patients.data?.items ?? []).map((patient) => ({
    value: patient.id,
    label: `${patient.name} · ${patient.mrn}`,
  }));

  function toggle(file: FileRecord) {
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(file.id)) next.delete(file.id);
      else next.add(file.id);
      return next;
    });
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setError(null);

    if (!patientId) {
      setError("Pilih pasien yang datanya dibagikan.");
      return;
    }
    if (selected.size === 0) {
      setError("Pilih minimal satu file.");
      return;
    }
    if (!confirmed) {
      setError("Centang konfirmasi fingerprint sebelum menyetujui.");
      return;
    }

    try {
      const body = await approve.mutateAsync({
        patient_id: patientId,
        file_ids: [...selected],
        expires_in_days: Number(expiresInDays) as 1 | 7 | 30,
        fingerprint_confirmed: true,
      });
      setResult(body);
      toast.success("Akses dibuat. Kirim token kepada peminta.");
    } catch (err) {
      setError(friendlyMessage(err));
    }
  }

  if (result) {
    return (
      <ShareTokenPanel
        token={result.token}
        expiresAt={result.expires_at}
        fingerprint={result.fingerprint}
        note={`Akses untuk ${result.patient.name} (${result.patient.mrn}) mencakup ${result.files.length} file.`}
        onDone={onClose}
      />
    );
  }

  return (
    <form onSubmit={submit} noValidate className="flex flex-col gap-4">
      {error && (
        <p role="alert" className="bg-destructive/10 text-destructive rounded-lg px-3 py-2 text-sm">
          {error}
        </p>
      )}

      <div className="bg-muted/50 flex flex-col gap-1 rounded-lg border p-3 text-sm">
        <p>
          Peminta: <span className="font-medium">{request.requester_name}</span> (
          {request.requester_email})
        </p>
        <p className="text-muted-foreground">Alasan: {request.reason}</p>
        <div className="mt-1 flex flex-col gap-0.5">
          <span className="text-muted-foreground text-xs">Fingerprint perangkat peminta</span>
          <code className="font-mono text-xs break-all">
            {formatFingerprint(request.pubkey_fingerprint)}
          </code>
        </div>
      </div>

      <div className="flex flex-col gap-1.5">
        <Label htmlFor={`${id}-patient`}>Pasien *</Label>
        <Select
          items={patientItems}
          value={patientId}
          onValueChange={(value) => {
            setPatientId((value as string | null) ?? null);
            setSelected(new Set());
          }}
        >
          <SelectTrigger id={`${id}-patient`} className="w-full">
            <SelectValue placeholder={patients.isPending ? "Memuat pasien…" : "Pilih pasien"} />
          </SelectTrigger>
          <SelectContent>
            {patientItems.map((item) => (
              <SelectItem key={item.value} value={item.value}>
                {item.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        {patients.error && (
          <p className="text-destructive text-sm">{friendlyMessage(patients.error)}</p>
        )}
        {!patients.isPending && patientItems.length === 0 && (
          <p className="text-muted-foreground text-sm">
            Belum ada pasien. Tambahkan pasien terlebih dahulu.
          </p>
        )}
      </div>

      {patientId && (
        <FilePicker
          patientId={patientId}
          selected={selected}
          onToggle={toggle}
          onSelectAll={(files) => setSelected(new Set(files.map((file) => file.id)))}
          onClear={() => setSelected(new Set())}
        />
      )}

      <div className="flex flex-col gap-1.5">
        <Label htmlFor={`${id}-expiry`}>Masa berlaku *</Label>
        <Select
          items={EXPIRY_ITEMS}
          value={expiresInDays}
          onValueChange={(value) => value && setExpiresInDays(value as "1" | "7" | "30")}
        >
          <SelectTrigger id={`${id}-expiry`} className="w-full sm:w-40">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {EXPIRY_ITEMS.map((item) => (
              <SelectItem key={item.value} value={item.value}>
                {item.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      <label className="flex items-start gap-2 rounded-lg border p-3 text-sm">
        <input
          type="checkbox"
          className="accent-primary mt-0.5 size-4 shrink-0"
          checked={confirmed}
          onChange={(event) => setConfirmed(event.target.checked)}
        />
        <span>
          Saya sudah mencocokkan fingerprint di atas dengan perangkat peminta melalui saluran
          terpisah.
        </span>
      </label>

      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose} disabled={approve.isPending}>
          Batal
        </Button>
        <Button type="submit" disabled={approve.isPending}>
          {approve.isPending ? "Membuat akses…" : "Setujui & buat token"}
        </Button>
      </DialogFooter>
    </form>
  );
}

function FilePicker({
  patientId,
  selected,
  onToggle,
  onSelectAll,
  onClear,
}: {
  patientId: string;
  selected: Set<string>;
  onToggle: (file: FileRecord) => void;
  onSelectAll: (files: FileRecord[]) => void;
  onClear: () => void;
}) {
  const { data, error, isPending, refetch } = usePatientFiles(patientId, 1, 100);
  const files = data?.items ?? [];
  const selectable = files.filter((file) => !file.has_pin);

  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm font-medium">File yang dibagikan *</p>
        <div className="flex gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={selectable.length === 0}
            onClick={() => onSelectAll(selectable)}
          >
            Pilih semua
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            disabled={selected.size === 0}
            onClick={onClear}
          >
            Kosongkan
          </Button>
        </div>
      </div>

      {isPending ? (
        <p role="status" className="text-muted-foreground text-sm">
          Memuat file pasien…
        </p>
      ) : error ? (
        <div className="flex flex-col items-start gap-2 rounded-lg border p-3">
          <p className="text-destructive text-sm">{friendlyMessage(error)}</p>
          <Button type="button" variant="outline" size="sm" onClick={() => refetch()}>
            Coba lagi
          </Button>
        </div>
      ) : files.length === 0 ? (
        <p className="text-muted-foreground rounded-lg border border-dashed p-3 text-sm">
          Pasien ini belum memiliki file.
        </p>
      ) : (
        <ul className="max-h-64 overflow-y-auto rounded-lg border">
          {files.map((file) => {
            const disabled = file.has_pin;
            return (
              <li key={file.id} className="border-b last:border-b-0">
                <label
                  className={`flex items-start gap-2 p-2.5 text-sm ${
                    disabled ? "opacity-60" : "cursor-pointer"
                  }`}
                >
                  <input
                    type="checkbox"
                    className="accent-primary mt-0.5 size-4 shrink-0"
                    disabled={disabled}
                    checked={selected.has(file.id)}
                    onChange={() => onToggle(file)}
                  />
                  <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                    <span className="flex flex-wrap items-center gap-2">
                      <span className="min-w-0 truncate font-medium" title={file.original_name}>
                        {file.original_name}
                      </span>
                      {file.has_pin && <Badge variant="outline">PIN</Badge>}
                    </span>
                    <span className="text-muted-foreground text-xs">
                      {getCategory(file.category).label} · {formatBytes(file.size_bytes)}
                      {file.has_pin && " · file ber-PIN tidak dapat dibagikan"}
                    </span>
                  </span>
                </label>
              </li>
            );
          })}
        </ul>
      )}
      <p className="text-muted-foreground text-xs">
        {selected.size} file dipilih. File ber-PIN harus dibuka dengan PIN pemilik sehingga
        tidak dapat disalin ke akses berbagi.
      </p>
    </div>
  );
}
