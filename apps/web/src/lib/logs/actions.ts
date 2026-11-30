import type { ActivityAction } from "@/lib/api/types";

export const ACTION_LABELS: Record<ActivityAction, string> = {
  login: "Masuk",
  logout: "Keluar",
  upload: "Unggah file",
  download: "Unduh file",
  view: "Lihat file",
  update: "Ubah data",
  delete: "Hapus",
  share_image: "Unduh untuk konsultasi",
  share_request: "Minta akses",
  share_approve: "Setujui akses",
  share_reject: "Tolak akses",
  share_open: "Buka akses",
  share_key_failed: "Kunci berbagi gagal",
  share_revoke: "Cabut akses",
  sign_keygen: "Buat kunci tanda tangan",
  sign_document: "Tandatangani PDF",
  sign_pin_failed: "PIN tanda tangan salah",
  sign_verify: "Verifikasi tanda tangan",
  sign_key_revoke: "Cabut kunci tanda tangan",
};

export const ACTIONS = Object.keys(ACTION_LABELS) as ActivityAction[];
