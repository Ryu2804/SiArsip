// Mirrors apps/api/app/schemas. Hand-written for now; replace with types
// generated from the FastAPI OpenAPI schema once the contract settles.

export interface Meta {
  page: number;
  size: number;
  total: number;
}

export interface ApiSuccess<T> {
  success: true;
  message: string;
  data: T | null;
  meta: Meta | null;
}

export interface ApiErrorBody {
  success: false;
  error: {
    code: string;
    message: string;
    details: Record<string, unknown>;
  };
}

// ---------- Auth ----------

export interface User {
  id: string;
  name: string;
  email: string;
  created_at: string;
}

export interface LoginResponse extends User {
  jwt_token: string;
}

export interface LoginRequest {
  email: string;
  password: string;
}

export interface RegisterRequest extends LoginRequest {
  name: string;
}

// ---------- Patients ----------

export interface Patient {
  id: string;
  name: string;
  mrn: string;
  nik: string | null;
  birth_date: string | null;
  diagnosis: string | null;
  created_at: string;
  updated_at: string;
}

export interface PatientListItem {
  id: string;
  name: string;
  mrn: string;
  nik_masked: string | null;
  birth_date: string | null;
  created_at: string;
  updated_at: string;
}

export interface PatientInput {
  name: string;
  mrn: string;
  nik?: string | null;
  birth_date?: string | null;
  diagnosis?: string | null;
}

export interface PatientDeleteResponse {
  id: string;
  deleted_files: number;
}

// ---------- Files ----------

export type FileCategory =
  | "identity_scan"
  | "office_document"
  | "video"
  | "clinical_image";

export type PdpClass = "specific" | "general";

export type CipherAlgorithm = "aes-gcm" | "des-cbc" | "rc4";

/** Short names accepted by the upload form (`cipher` field). */
export type CipherChoice = "aes" | "des" | "rc4";

export interface FileRecord {
  id: string;
  patient_id: string;
  original_name: string;
  category: FileCategory;
  pdp_class: PdpClass;
  mime_type: string;
  size_bytes: number;
  sha256: string;
  algorithm: CipherAlgorithm;
  shareable: boolean;
  has_pin: boolean;
  created_at: string;
}

// ---------- Activity log ----------

export type ActivityAction =
  | "upload"
  | "download"
  | "view"
  | "update"
  | "delete"
  | "login"
  | "logout"
  | "share_image"
  | "share_request"
  | "share_approve"
  | "share_reject"
  | "share_open"
  | "share_key_failed"
  | "share_revoke";

export interface ActivityLog {
  id: number;
  action: ActivityAction;
  file_id: string | null;
  created_at: string;
}

// ---------- Sharing (Tugas 2) ----------

export type ShareRequestStatus =
  | "pending"
  | "approved"
  | "rejected"
  | "revoked"
  | "expired"
  | "locked";

export interface SharePatientSnapshot {
  name: string;
  mrn: string;
  nik: string | null;
  birth_date: string | null;
  diagnosis: string | null;
}

export interface ShareFile {
  id: string;
  original_name: string;
  category: FileCategory;
  pdp_class: PdpClass;
  mime_type: string;
  size_bytes: number;
  sha256: string;
  algorithm: CipherAlgorithm;
}

export interface ShareGrantIncomingSummary {
  id: string;
  patient_id: string;
  patient_name: string;
  expires_at: string;
  revoked_at: string | null;
  failed_attempts: number;
  file_count: number;
  active: boolean;
}

export interface ShareGrantOutgoingSummary {
  id: string;
  expires_at: string;
  revoked_at: string | null;
  failed_attempts: number;
  file_count: number;
  active: boolean;
}

export interface IncomingShareRequest {
  id: string;
  requester_email: string;
  requester_name: string;
  reason: string;
  pubkey_fingerprint: string;
  status: ShareRequestStatus;
  created_at: string;
  decided_at: string | null;
  grant: ShareGrantIncomingSummary | null;
}

export interface OutgoingShareRequest {
  id: string;
  owner_email: string;
  reason: string;
  pubkey_fingerprint: string;
  status: ShareRequestStatus;
  created_at: string;
  decided_at: string | null;
  grant: ShareGrantOutgoingSummary | null;
}

export interface ShareRequestInput {
  owner_email: string;
  reason: string;
  requester_public_key: string;
}

export interface ShareApproveInput {
  patient_id: string;
  file_ids: string[];
  expires_in_days: 1 | 7 | 30;
  fingerprint_confirmed: boolean;
}

export interface ShareApproveResult {
  grant_id: string;
  token: string;
  expires_at: string;
  fingerprint: string;
  patient: SharePatientSnapshot;
  files: ShareFile[];
}

export interface ShareTokenResult {
  grant_id: string;
  token: string;
  expires_at: string;
  fingerprint: string;
}

export interface ShareUnlockResult {
  grant_id: string;
  expires_at: string;
  patient: SharePatientSnapshot;
  files: ShareFile[];
}

export interface ShareGrantAction {
  grant_id: string | null;
  request_id: string;
  status: ShareRequestStatus;
}

export interface ShareGrantLog {
  id: number;
  action: ActivityAction;
  file_id: string | null;
  actor_email: string | null;
  created_at: string;
}

// ---------- Stego reveal ----------

export interface RevealedIdentity {
  patient_id: string;
  name: string;
  mrn: string;
  birth_date: string | null;
  diagnosis: string | null;
}

// ---------- Benchmark ----------

export interface BenchmarkRequest {
  size_bytes: number;
  iterations: number;
}

export interface CipherBenchmark {
  algorithm: CipherAlgorithm;
  size_bytes: number;
  iterations: number;
  /** Average per single operation. */
  encrypt_ms: number;
  decrypt_ms: number;
  encrypt_total_ms: number;
  decrypt_total_ms: number;
  total_ms: number;
  encrypt_mb_s: number;
  decrypt_mb_s: number;
  overhead_bytes: number;
  overhead_percent: number;
  verified: boolean;
  tamper_detected: boolean;
}

export interface BenchmarkResult {
  size_bytes: number;
  iterations: number;
  results: CipherBenchmark[];
}
