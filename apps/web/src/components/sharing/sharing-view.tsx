"use client";

import { useState } from "react";
import { toast } from "sonner";

import { ShareApproveDialog } from "@/components/sharing/share-approve-dialog";
import { ShareGrantLogsDialog } from "@/components/sharing/share-grant-logs-dialog";
import { ShareRequestDialog } from "@/components/sharing/share-request-dialog";
import { ShareTokenPanel } from "@/components/sharing/share-token-panel";
import { ShareUnlockDialog } from "@/components/sharing/share-unlock-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { friendlyMessage } from "@/lib/api/errors";
import type {
  IncomingShareRequest,
  OutgoingShareRequest,
  ShareRequestStatus,
} from "@/lib/api/types";
import { formatDateTime } from "@/lib/format";
import { formatFingerprint } from "@/lib/sharing/keys";
import {
  useIncomingShares,
  useOutgoingShares,
  useReissueShareToken,
  useRejectShareRequest,
  useRevokeShareGrant,
} from "@/lib/sharing/queries";

const PAGE_SIZE = 20;

const STATUS_LABELS: Record<ShareRequestStatus, string> = {
  pending: "Menunggu",
  approved: "Disetujui",
  rejected: "Ditolak",
  revoked: "Dicabut",
  expired: "Kedaluwarsa",
  locked: "Terkunci",
};

type BadgeVariant = "default" | "secondary" | "destructive" | "outline";

function statusVariant(status: ShareRequestStatus): BadgeVariant {
  if (status === "approved") return "default";
  if (status === "rejected" || status === "locked") return "destructive";
  if (status === "pending") return "secondary";
  return "outline";
}

interface TokenPanelState {
  token: string;
  expiresAt: string;
  fingerprint: string;
  note?: string;
}

type Tab = "incoming" | "outgoing";

export function SharingView() {
  const [tab, setTab] = useState<Tab>("incoming");
  const [requestOpen, setRequestOpen] = useState(false);
  const [unlockOpen, setUnlockOpen] = useState(false);
  const [approveTarget, setApproveTarget] = useState<IncomingShareRequest | null>(null);
  const [logsGrantId, setLogsGrantId] = useState<string | null>(null);
  const [tokenPanel, setTokenPanel] = useState<TokenPanelState | null>(null);

  return (
    <section className="flex flex-col gap-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex max-w-2xl flex-col gap-1">
          <h1 className="text-2xl font-semibold tracking-tight">Berbagi akses</h1>
          <p className="text-muted-foreground text-sm">
            Pemilik data menyetujui permintaan, lalu mengirim token di luar aplikasi. Token
            hanya dapat dibuka oleh kunci perangkat peminta.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" onClick={() => setUnlockOpen(true)}>
            Buka akses
          </Button>
          <Button onClick={() => setRequestOpen(true)}>Minta akses</Button>
        </div>
      </div>

      <div
        role="tablist"
        aria-label="Jenis permintaan berbagi"
        className="flex w-fit gap-1 rounded-lg border p-1"
      >
        <TabButton active={tab === "incoming"} onClick={() => setTab("incoming")}>
          Permintaan masuk
        </TabButton>
        <TabButton active={tab === "outgoing"} onClick={() => setTab("outgoing")}>
          Permintaan saya
        </TabButton>
      </div>

      {tab === "incoming" ? (
        <IncomingList
          onApprove={setApproveTarget}
          onLogs={setLogsGrantId}
          onToken={setTokenPanel}
        />
      ) : (
        <OutgoingList onRequest={() => setRequestOpen(true)} onUnlock={() => setUnlockOpen(true)} />
      )}

      <ShareRequestDialog open={requestOpen} onOpenChange={setRequestOpen} />
      <ShareUnlockDialog open={unlockOpen} onOpenChange={setUnlockOpen} />

      <ShareApproveDialog
        request={approveTarget}
        open={approveTarget !== null}
        onOpenChange={(open) => {
          if (!open) setApproveTarget(null);
        }}
      />

      <ShareGrantLogsDialog
        grantId={logsGrantId}
        open={logsGrantId !== null}
        onOpenChange={(open) => {
          if (!open) setLogsGrantId(null);
        }}
      />

      <Dialog open={tokenPanel !== null} onOpenChange={(open) => !open && setTokenPanel(null)}>
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>Token akses</DialogTitle>
            <DialogDescription>
              Kirim token ini kepada peminta. Token tidak dapat ditampilkan lagi setelah
              ditutup, tetapi dapat dibuat ulang selama akses aktif.
            </DialogDescription>
          </DialogHeader>
          {tokenPanel && (
            <ShareTokenPanel
              token={tokenPanel.token}
              expiresAt={tokenPanel.expiresAt}
              fingerprint={tokenPanel.fingerprint}
              note={tokenPanel.note}
              onDone={() => setTokenPanel(null)}
            />
          )}
        </DialogContent>
      </Dialog>
    </section>
  );
}

function TabButton({
  active,
  onClick,
  children,
}: {
  active: boolean;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      role="tab"
      aria-selected={active}
      onClick={onClick}
      className={`focus-visible:ring-ring rounded-md px-3 py-1.5 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 ${
        active
          ? "bg-primary text-primary-foreground"
          : "text-muted-foreground hover:bg-muted hover:text-foreground"
      }`}
    >
      {children}
    </button>
  );
}

function IncomingList({
  onApprove,
  onLogs,
  onToken,
}: {
  onApprove: (request: IncomingShareRequest) => void;
  onLogs: (grantId: string) => void;
  onToken: (panel: TokenPanelState) => void;
}) {
  const [page, setPage] = useState(1);
  const { data, error, isPending, isFetching, refetch } = useIncomingShares(page, PAGE_SIZE);

  const items = data?.items ?? [];
  const total = data?.meta.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  if (isPending) {
    return (
      <p role="status" className="text-muted-foreground text-sm">
        Memuat permintaan masuk…
      </p>
    );
  }

  if (error) {
    return <LoadError message={friendlyMessage(error)} onRetry={() => refetch()} />;
  }

  if (total === 0) {
    return (
      <div className="flex flex-col items-start gap-2 rounded-xl border border-dashed p-6">
        <p className="font-medium">Belum ada permintaan masuk.</p>
        <p className="text-muted-foreground text-sm">
          Permintaan dari akun lain akan muncul di sini untuk Anda setujui atau tolak.
        </p>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-3">
      <ul className="flex flex-col gap-3">
        {items.map((request) => (
          <IncomingCard
            key={request.id}
            request={request}
            onApprove={() => onApprove(request)}
            onLogs={onLogs}
            onToken={onToken}
          />
        ))}
      </ul>
      <Pagination
        page={page}
        totalPages={totalPages}
        total={total}
        unit="permintaan"
        isFetching={isFetching}
        onPage={setPage}
      />
    </div>
  );
}

function IncomingCard({
  request,
  onApprove,
  onLogs,
  onToken,
}: {
  request: IncomingShareRequest;
  onApprove: () => void;
  onLogs: (grantId: string) => void;
  onToken: (panel: TokenPanelState) => void;
}) {
  const reject = useRejectShareRequest();
  const revoke = useRevokeShareGrant();
  const reissue = useReissueShareToken();
  const [confirming, setConfirming] = useState<"reject" | "revoke" | null>(null);
  const [error, setError] = useState<string | null>(null);

  const grant = request.grant;
  const canApprove =
    !grant?.active && ["pending", "locked", "expired"].includes(request.status);

  async function doReject() {
    setError(null);
    try {
      await reject.mutateAsync(request.id);
      toast.success("Permintaan ditolak.");
      setConfirming(null);
    } catch (err) {
      setError(friendlyMessage(err));
    }
  }

  async function doRevoke() {
    if (!grant) return;
    setError(null);
    try {
      await revoke.mutateAsync(grant.id);
      toast.success("Akses dicabut dan kunci berbagi dihapus.");
      setConfirming(null);
    } catch (err) {
      setError(friendlyMessage(err));
    }
  }

  async function doReissue() {
    if (!grant) return;
    setError(null);
    try {
      const body = await reissue.mutateAsync(grant.id);
      onToken({
        token: body.token,
        expiresAt: body.expires_at,
        fingerprint: body.fingerprint,
        note: "Token baru untuk akses yang sama. Token sebelumnya tetap dapat membuka kunci berbagi yang sama selama akses aktif.",
      });
    } catch (err) {
      setError(friendlyMessage(err));
    }
  }

  return (
    <li className="flex flex-col gap-3 rounded-xl border p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex min-w-0 flex-col gap-0.5">
          <p className="font-medium">
            {request.requester_name}{" "}
            <span className="text-muted-foreground font-normal">({request.requester_email})</span>
          </p>
          <p className="text-muted-foreground text-xs">
            Diminta {formatDateTime(request.created_at)}
          </p>
        </div>
        <Badge variant={statusVariant(request.status)}>{STATUS_LABELS[request.status]}</Badge>
      </div>

      <p className="text-sm">
        <span className="text-muted-foreground">Alasan: </span>
        {request.reason}
      </p>

      <div className="flex flex-col gap-0.5">
        <span className="text-muted-foreground text-xs">Fingerprint perangkat peminta</span>
        <code className="font-mono text-xs break-all">
          {formatFingerprint(request.pubkey_fingerprint)}
        </code>
      </div>

      {grant && (
        <div className="bg-muted/40 flex flex-col gap-1 rounded-lg border p-3 text-sm">
          <p>
            Akses untuk <span className="font-medium">{grant.patient_name}</span> ·{" "}
            {grant.file_count} file
          </p>
          <p className="text-muted-foreground">
            Berlaku sampai {formatDateTime(grant.expires_at)}
          </p>
          {grant.revoked_at && (
            <p className="text-muted-foreground">Dicabut {formatDateTime(grant.revoked_at)}</p>
          )}
          {grant.failed_attempts > 0 && (
            <p className={grant.active ? "text-destructive" : "text-muted-foreground"}>
              Percobaan kunci gagal: {grant.failed_attempts}/5
            </p>
          )}
        </div>
      )}

      {request.status === "locked" && (
        <p className="text-destructive text-sm">
          Akses terkunci setelah 5 percobaan kunci yang salah. Setujui ulang untuk membuat
          akses baru; kunci lama sudah dihapus.
        </p>
      )}

      {error && (
        <p role="alert" className="text-destructive text-sm">
          {error}
        </p>
      )}

      {confirming === "reject" && (
        <div role="alertdialog" className="border-destructive/40 bg-destructive/5 rounded-lg border p-3">
          <p className="text-sm">Tolak permintaan dari {request.requester_email}?</p>
          <div className="mt-2 flex gap-2">
            <Button
              variant="destructive"
              size="sm"
              disabled={reject.isPending}
              onClick={doReject}
            >
              {reject.isPending ? "Menolak…" : "Ya, tolak"}
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={reject.isPending}
              onClick={() => setConfirming(null)}
            >
              Batal
            </Button>
          </div>
        </div>
      )}

      {confirming === "revoke" && (
        <div role="alertdialog" className="border-destructive/40 bg-destructive/5 rounded-lg border p-3">
          <p className="text-sm">
            Cabut akses ini? Kunci berbagi dan salinan kunci file akan dihapus, sehingga
            token yang sudah dikirim tidak dapat dipakai lagi.
          </p>
          <div className="mt-2 flex gap-2">
            <Button
              variant="destructive"
              size="sm"
              disabled={revoke.isPending}
              onClick={doRevoke}
            >
              {revoke.isPending ? "Mencabut…" : "Ya, cabut"}
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={revoke.isPending}
              onClick={() => setConfirming(null)}
            >
              Batal
            </Button>
          </div>
        </div>
      )}

      <div className="flex flex-wrap gap-2">
        {canApprove && (
          <Button size="sm" onClick={onApprove}>
            {request.status === "pending" ? "Setujui" : "Setujui ulang"}
          </Button>
        )}
        {request.status === "pending" && (
          <Button
            variant="destructive"
            size="sm"
            disabled={reject.isPending}
            onClick={() => setConfirming("reject")}
          >
            Tolak
          </Button>
        )}
        {grant?.active && (
          <>
            <Button
              variant="outline"
              size="sm"
              disabled={reissue.isPending}
              onClick={doReissue}
            >
              {reissue.isPending ? "Membuat token…" : "Kirim ulang token"}
            </Button>
            <Button
              variant="destructive"
              size="sm"
              disabled={revoke.isPending}
              onClick={() => setConfirming("revoke")}
            >
              Cabut akses
            </Button>
          </>
        )}
        {grant && (
          <Button variant="ghost" size="sm" onClick={() => onLogs(grant.id)}>
            Riwayat
          </Button>
        )}
      </div>
    </li>
  );
}

function OutgoingList({
  onRequest,
  onUnlock,
}: {
  onRequest: () => void;
  onUnlock: () => void;
}) {
  const [page, setPage] = useState(1);
  const { data, error, isPending, isFetching, refetch } = useOutgoingShares(page, PAGE_SIZE);

  const items = data?.items ?? [];
  const total = data?.meta.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  if (isPending) {
    return (
      <p role="status" className="text-muted-foreground text-sm">
        Memuat permintaan Anda…
      </p>
    );
  }

  if (error) {
    return <LoadError message={friendlyMessage(error)} onRetry={() => refetch()} />;
  }

  if (total === 0) {
    return (
      <div className="flex flex-col items-start gap-3 rounded-xl border border-dashed p-6">
        <div>
          <p className="font-medium">Anda belum meminta akses.</p>
          <p className="text-muted-foreground text-sm">
            Buat permintaan ke pemilik data, lalu buka akses dengan token yang mereka kirim.
          </p>
        </div>
        <Button size="sm" onClick={onRequest}>
          Minta akses
        </Button>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-3">
      <ul className="flex flex-col gap-3">
        {items.map((request) => (
          <OutgoingCard key={request.id} request={request} onUnlock={onUnlock} />
        ))}
      </ul>
      <Pagination
        page={page}
        totalPages={totalPages}
        total={total}
        unit="permintaan"
        isFetching={isFetching}
        onPage={setPage}
      />
    </div>
  );
}

function OutgoingCard({
  request,
  onUnlock,
}: {
  request: OutgoingShareRequest;
  onUnlock: () => void;
}) {
  const grant = request.grant;

  return (
    <li className="flex flex-col gap-3 rounded-xl border p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex min-w-0 flex-col gap-0.5">
          <p className="font-medium break-all">{request.owner_email}</p>
          <p className="text-muted-foreground text-xs">
            Diminta {formatDateTime(request.created_at)}
          </p>
        </div>
        <Badge variant={statusVariant(request.status)}>{STATUS_LABELS[request.status]}</Badge>
      </div>

      <p className="text-sm">
        <span className="text-muted-foreground">Alasan: </span>
        {request.reason}
      </p>

      <div className="flex flex-col gap-0.5">
        <span className="text-muted-foreground text-xs">Fingerprint perangkat ini</span>
        <code className="font-mono text-xs break-all">
          {formatFingerprint(request.pubkey_fingerprint)}
        </code>
      </div>

      {grant && (
        <div className="bg-muted/40 flex flex-col gap-1 rounded-lg border p-3 text-sm">
          <p>{grant.file_count} file dibagikan</p>
          <p className="text-muted-foreground">
            Berlaku sampai {formatDateTime(grant.expires_at)}
          </p>
          {grant.failed_attempts > 0 && (
            <p className={grant.active ? "text-destructive" : "text-muted-foreground"}>
              Percobaan kunci gagal: {grant.failed_attempts}/5
            </p>
          )}
        </div>
      )}

      {request.status === "pending" && (
        <p className="text-muted-foreground text-sm">
          Menunggu pemilik data menyetujui. Anda akan menerima token melalui saluran yang
          mereka pilih.
        </p>
      )}

      {request.status === "rejected" && (
        <p className="text-muted-foreground text-sm">Permintaan ini ditolak oleh pemilik data.</p>
      )}

      {request.status === "locked" && (
        <p className="text-destructive text-sm">
          Akses terkunci setelah 5 percobaan kunci yang salah. Minta pemilik menyetujui ulang.
        </p>
      )}

      {grant?.active && (
        <div>
          <Button size="sm" onClick={onUnlock}>
            Buka akses dengan token
          </Button>
        </div>
      )}
    </li>
  );
}

function Pagination({
  page,
  totalPages,
  total,
  unit,
  isFetching,
  onPage,
}: {
  page: number;
  totalPages: number;
  total: number;
  unit: string;
  isFetching: boolean;
  onPage: (page: number) => void;
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
      <p className="text-muted-foreground" aria-live="polite">
        Halaman {page} dari {totalPages} · {total} {unit}
      </p>
      <div className="flex gap-2">
        <Button
          variant="outline"
          size="sm"
          disabled={page <= 1 || isFetching}
          onClick={() => onPage(page - 1)}
        >
          Sebelumnya
        </Button>
        <Button
          variant="outline"
          size="sm"
          disabled={page >= totalPages || isFetching}
          onClick={() => onPage(page + 1)}
        >
          Berikutnya
        </Button>
      </div>
    </div>
  );
}

function LoadError({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div role="alert" className="flex flex-col items-start gap-3 rounded-lg border p-4">
      <p className="text-destructive text-sm">{message}</p>
      <Button variant="outline" size="sm" onClick={onRetry}>
        Coba lagi
      </Button>
    </div>
  );
}
