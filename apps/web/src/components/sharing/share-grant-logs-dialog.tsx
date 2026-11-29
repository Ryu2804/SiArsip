"use client";

import { useState } from "react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { friendlyMessage } from "@/lib/api/errors";
import { formatDateTime } from "@/lib/format";
import { ACTION_LABELS } from "@/lib/logs/actions";
import { useShareGrantLogs } from "@/lib/sharing/queries";

const PAGE_SIZE = 20;

interface ShareGrantLogsDialogProps {
  grantId: string | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function ShareGrantLogsDialog({
  grantId,
  open,
  onOpenChange,
}: ShareGrantLogsDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Riwayat akses</DialogTitle>
          <DialogDescription>
            Jejak audit untuk akses ini. Tidak memuat nama atau isi data pasien.
          </DialogDescription>
        </DialogHeader>
        {open && grantId && <LogsBody grantId={grantId} />}
      </DialogContent>
    </Dialog>
  );
}

function LogsBody({ grantId }: { grantId: string }) {
  const [page, setPage] = useState(1);
  const { data, error, isPending, isFetching, refetch } = useShareGrantLogs(
    grantId,
    page,
    PAGE_SIZE,
  );

  const total = data?.meta.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  if (isPending) {
    return (
      <p role="status" className="text-muted-foreground text-sm">
        Memuat riwayat…
      </p>
    );
  }

  if (error) {
    return (
      <div className="flex flex-col items-start gap-2 rounded-lg border p-3">
        <p className="text-destructive text-sm">{friendlyMessage(error)}</p>
        <Button variant="outline" size="sm" onClick={() => refetch()}>
          Coba lagi
        </Button>
      </div>
    );
  }

  if (total === 0) {
    return <p className="text-muted-foreground text-sm">Belum ada aktivitas untuk akses ini.</p>;
  }

  return (
    <div className="flex flex-col gap-3">
      <div className="overflow-x-auto rounded-lg border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Waktu</TableHead>
              <TableHead>Aksi</TableHead>
              <TableHead>Pelaku</TableHead>
              <TableHead>File</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {data?.items.map((log) => (
              <TableRow key={log.id}>
                <TableCell className="whitespace-nowrap">{formatDateTime(log.created_at)}</TableCell>
                <TableCell>{ACTION_LABELS[log.action] ?? log.action}</TableCell>
                <TableCell className="max-w-48 truncate" title={log.actor_email ?? undefined}>
                  {log.actor_email ?? "-"}
                </TableCell>
                <TableCell className="font-mono text-xs">
                  {log.file_id ? `${log.file_id.slice(0, 8)}…` : "-"}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
        <p className="text-muted-foreground" aria-live="polite">
          Halaman {page} dari {totalPages} · {total} entri
        </p>
        <div className="flex gap-2">
          <Button
            variant="outline"
            size="sm"
            disabled={page <= 1 || isFetching}
            onClick={() => setPage((current) => current - 1)}
          >
            Sebelumnya
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={page >= totalPages || isFetching}
            onClick={() => setPage((current) => current + 1)}
          >
            Berikutnya
          </Button>
        </div>
      </div>
    </div>
  );
}
