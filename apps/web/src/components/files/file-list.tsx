"use client";

import { LockIcon } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { CipherBadge } from "@/components/cipher-badge";
import { FilePreviewDialog } from "@/components/files/file-preview-dialog";
import { PinPromptDialog } from "@/components/files/pin-prompt-dialog";
import { SignatureBadge } from "@/components/signing/signature-badge";
import { SignatureDetailsDialog } from "@/components/signing/signature-details-dialog";
import { SignDialog } from "@/components/signing/sign-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { friendlyMessage } from "@/lib/api/errors";
import { downloadFileBlob, shareImageBlob } from "@/lib/api/files";
import { getStoredSignature } from "@/lib/api/signing";
import type {
  FileCategory,
  FileRecord,
  SignatureVerification,
} from "@/lib/api/types";
import { formatDateTime } from "@/lib/format";
import { usePatientFiles } from "@/lib/files/queries";
import { useSigningKeyStatus } from "@/lib/signing/queries";
import { CATEGORIES, formatBytes, getCategory } from "@/lib/files/rules";
import { previewKind, saveBlob } from "@/lib/files/save";

const PAGE_SIZE = 20;
const ALL = "all";

const categoryItems = [
  { value: ALL, label: "Semua kategori" },
  ...CATEGORIES.map((c) => ({ value: c.value, label: c.label })),
];

type PendingPin = { file: FileRecord; kind: "download" | "share" };

export function FileList({ patientId, onUpload }: { patientId: string; onUpload: () => void }) {
  const [page, setPage] = useState(1);
  const [category, setCategory] = useState<FileCategory | typeof ALL>(ALL);
  const [previewing, setPreviewing] = useState<FileRecord | null>(null);
  const [pinAction, setPinAction] = useState<PendingPin | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [signingFile, setSigningFile] = useState<FileRecord | null>(null);
  const [signatureResult, setSignatureResult] = useState<SignatureVerification | null>(null);
  const { data: keyStatus } = useSigningKeyStatus();

  const { data, error, isPending, isFetching, refetch } = usePatientFiles(
    patientId,
    page,
    PAGE_SIZE,
    category === ALL ? undefined : category,
  );

  const total = data?.meta.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  async function run(file: FileRecord, task: () => Promise<void>) {
    setBusyId(file.id);
    try {
      await task();
    } catch (err) {
      toast.error(friendlyMessage(err));
    } finally {
      setBusyId(null);
    }
  }

  async function saveFile(file: FileRecord, pin?: string) {
    saveBlob(await downloadFileBlob(file.id, undefined, pin), file.original_name);
  }

  async function saveSharedFile(file: FileRecord, pin?: string) {
    const blob = await shareImageBlob(file.id, undefined, pin);
    // Named by file id: the original name can carry patient identity.
    saveBlob(blob, `konsultasi-${file.id}.${blob.type === "image/png" ? "png" : "jpg"}`);
    toast.success("Gambar konsultasi diunduh. Identitas pasien tidak disertakan.");
  }

  const download = (file: FileRecord) => run(file, () => saveFile(file));

  const downloadShared = (file: FileRecord) => run(file, () => saveSharedFile(file));

  function requestDownload(file: FileRecord) {
    if (file.has_pin) {
      setPinAction({ file, kind: "download" });
      return;
    }
    void download(file);
  }

  function requestShared(file: FileRecord) {
    if (file.has_pin) {
      setPinAction({ file, kind: "share" });
      return;
    }
    void downloadShared(file);
  }

  // Errors propagate to PinPromptDialog so a wrong PIN keeps the dialog open.
  async function submitPin(pin: string) {
    const action = pinAction;
    if (!action) return;
    setBusyId(action.file.id);
    try {
      if (action.kind === "download") await saveFile(action.file, pin);
      else await saveSharedFile(action.file, pin);
    } finally {
      setBusyId(null);
    }
    setPinAction(null);
  }

  async function showSignature(file: FileRecord) {
    try {
      setSignatureResult(await getStoredSignature(file.id));
    } catch (err) {
      toast.error(friendlyMessage(err));
    }
  }

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-lg font-semibold">File</h2>
        <div className="flex flex-wrap items-center gap-2">
          <Select
            items={categoryItems}
            value={category}
            onValueChange={(value) => {
              setCategory((value as FileCategory | typeof ALL | null) ?? ALL);
              setPage(1);
            }}
          >
            <SelectTrigger className="w-full sm:w-56" aria-label="Filter kategori">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {categoryItems.map((c) => (
                <SelectItem key={c.value} value={c.value}>
                  {c.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Button onClick={onUpload}>+ Unggah file</Button>
        </div>
      </div>

      {isPending ? (
        <p role="status" className="text-muted-foreground text-sm">
          Memuat daftar file…
        </p>
      ) : error ? (
        <div role="alert" className="flex flex-col items-start gap-3 rounded-lg border p-4">
          <p className="text-destructive text-sm">{friendlyMessage(error)}</p>
          <Button variant="outline" onClick={() => refetch()}>
            Coba lagi
          </Button>
        </div>
      ) : total === 0 ? (
        <div className="flex flex-col items-start gap-3 rounded-lg border border-dashed p-6">
          <p className="text-muted-foreground text-sm">
            {category === ALL
              ? "Belum ada file untuk pasien ini."
              : "Tidak ada file di kategori ini."}
          </p>
          {category === ALL && <Button onClick={onUpload}>+ Unggah file pertama</Button>}
        </div>
      ) : (
        <>
          <div className="overflow-x-auto rounded-lg border">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Nama file</TableHead>
                  <TableHead>Kategori</TableHead>
                  <TableHead>Cipher</TableHead>
                  <TableHead>Ukuran</TableHead>
                  <TableHead>Diunggah</TableHead>
                  <TableHead>
                    <span className="sr-only">Aksi</span>
                  </TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {data?.items.map((file) => {
                  const busy = busyId === file.id;
                  return (
                    <TableRow key={file.id}>
                      <TableCell className="max-w-64 font-medium" title={file.original_name}>
                        <span className="flex min-w-0 items-center gap-2">
                          <span className="truncate">{file.original_name}</span>
                          {file.has_pin && (
                            <Badge variant="outline" className="shrink-0">
                              <LockIcon /> PIN
                            </Badge>
                          )}
                          {file.signature && (
                            <SignatureBadge
                              status={file.signature.status}
                              onClick={() => void showSignature(file)}
                            />
                          )}
                        </span>
                      </TableCell>
                      <TableCell>
                        <span className="flex flex-col items-start gap-1">
                          <span className="text-sm">{getCategory(file.category).label}</span>
                          {file.pdp_class === "specific" && (
                            <Badge variant="outline">Data spesifik</Badge>
                          )}
                        </span>
                      </TableCell>
                      <TableCell>
                        <CipherBadge algorithm={file.algorithm} />
                      </TableCell>
                      <TableCell>{formatBytes(file.size_bytes)}</TableCell>
                      <TableCell>{formatDateTime(file.created_at)}</TableCell>
                      <TableCell>
                        <div className="flex flex-wrap justify-end gap-2">
                          {previewKind(file.mime_type) && (
                            <Button
                              variant="outline"
                              size="sm"
                              disabled={busy}
                              onClick={() => setPreviewing(file)}
                              aria-label={`Pratinjau ${file.original_name}`}
                            >
                              Pratinjau
                            </Button>
                          )}
                          {file.mime_type === "application/pdf" && !file.signature && (
                            <Button
                              variant="secondary"
                              size="sm"
                              disabled={busy}
                              onClick={() => setSigningFile(file)}
                              aria-label={`Tandatangani ${file.original_name}`}
                            >
                              Tandatangani
                            </Button>
                          )}
                          {file.signature && (
                            <Button
                              variant="outline"
                              size="sm"
                              disabled={busy}
                              onClick={() => void showSignature(file)}
                              aria-label={`Lihat tanda tangan ${file.original_name}`}
                            >
                              Detail tanda tangan
                            </Button>
                          )}
                          <Button
                            variant="outline"
                            size="sm"
                            disabled={busy}
                            onClick={() => requestDownload(file)}
                            aria-label={`Unduh ${file.original_name}`}
                          >
                            {busy ? "Memproses…" : "Unduh"}
                          </Button>
                          {file.shareable && (
                            <Button
                              variant="secondary"
                              size="sm"
                              disabled={busy}
                              onClick={() => requestShared(file)}
                              aria-label={`Unduh untuk konsultasi: ${file.original_name}`}
                            >
                              Unduh untuk konsultasi
                            </Button>
                          )}
                        </div>
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 text-sm">
            <p className="text-muted-foreground" aria-live="polite">
              Halaman {page} dari {totalPages} · {total} file
            </p>
            <div className="flex gap-2">
              <Button
                variant="outline"
                disabled={page <= 1 || isFetching}
                onClick={() => setPage((p) => p - 1)}
              >
                Sebelumnya
              </Button>
              <Button
                variant="outline"
                disabled={page >= totalPages || isFetching}
                onClick={() => setPage((p) => p + 1)}
              >
                Berikutnya
              </Button>
            </div>
          </div>
        </>
      )}

      <FilePreviewDialog
        file={previewing}
        onOpenChange={(open) => {
          if (!open) setPreviewing(null);
        }}
      />

      <PinPromptDialog
        open={pinAction !== null}
        title={pinAction?.kind === "share" ? "Unduh untuk konsultasi" : "Unduh file"}
        description={
          pinAction
            ? `File “${pinAction.file.original_name}” dilindungi PIN. Masukkan PIN untuk mendekripsinya.`
            : ""
        }
        submitLabel={pinAction?.kind === "share" ? "Unduh gambar" : "Unduh"}
        onOpenChange={(open) => {
          if (!open) setPinAction(null);
        }}
        onSubmit={submitPin}
      />

      {signingFile && (
        <SignDialog
          key={signingFile.id}
          file={signingFile}
          keyStatus={keyStatus ?? null}
          open
          onOpenChange={(open) => {
            if (!open) setSigningFile(null);
          }}
          onSigned={() => void refetch()}
        />
      )}

      <SignatureDetailsDialog
        result={signatureResult}
        onOpenChange={(open) => {
          if (!open) setSignatureResult(null);
        }}
      />
    </div>
  );
}
