/**
 * Requester key material lives only in this browser.
 *
 * One RSA-OAEP 3072-bit keypair is generated per access request. The private
 * key is non-extractable and stored as a structured-cloned CryptoKey in
 * IndexedDB, keyed by the public-key fingerprint. The server only ever sees the
 * SPKI public key, so it can seal K_share for this device but cannot read it.
 */

const DB_NAME = "siarsip-sharing";
const DB_VERSION = 1;
const STORE = "requester-keys";

export interface StoredRequesterKey {
  fingerprint: string;
  privateKey: CryptoKey;
  publicKeySpki: string;
  createdAt: string;
}

export interface GeneratedRequesterKey {
  fingerprint: string;
  publicKeySpki: string;
}

let databasePromise: Promise<IDBDatabase> | null = null;

function openDatabase(): Promise<IDBDatabase> {
  if (typeof indexedDB === "undefined") {
    return Promise.reject(
      new Error("Penyimpanan kunci browser tidak tersedia. Buka aplikasi di browser modern."),
    );
  }
  if (databasePromise) return databasePromise;

  databasePromise = new Promise((resolve, reject) => {
    const request = indexedDB.open(DB_NAME, DB_VERSION);
    request.onupgradeneeded = () => {
      const db = request.result;
      if (!db.objectStoreNames.contains(STORE)) {
        db.createObjectStore(STORE, { keyPath: "fingerprint" });
      }
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () =>
      reject(new Error("Gagal membuka penyimpanan kunci di browser ini."));
  });
  return databasePromise;
}

function requestResult<T>(request: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error ?? new Error("Operasi penyimpanan gagal."));
  });
}

async function withStore<T>(
  mode: IDBTransactionMode,
  operation: (store: IDBObjectStore) => Promise<T> | T,
): Promise<T> {
  const db = await openDatabase();
  const tx = db.transaction(STORE, mode);
  const result = await operation(tx.objectStore(STORE));
  await new Promise<void>((resolve, reject) => {
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error ?? new Error("Transaksi penyimpanan gagal."));
    tx.onabort = () => reject(tx.error ?? new Error("Transaksi penyimpanan dibatalkan."));
  });
  return result;
}

function bytesToHex(bytes: Uint8Array): string {
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

export function bytesToBase64(bytes: Uint8Array): string {
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary);
}

export function base64ToBytes(value: string): Uint8Array {
  const binary = atob(value);
  return Uint8Array.from(binary, (char) => char.charCodeAt(0));
}

/** SHA-256(SPKI)[:16] as 32 lowercase hex characters, matching the API. */
export async function fingerprintSpki(spki: ArrayBuffer): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", spki);
  return bytesToHex(new Uint8Array(digest).slice(0, 16));
}

/** 32 hex characters -> eight groups of four, the form people compare aloud. */
export function formatFingerprint(fingerprint: string): string {
  const clean = fingerprint.toLowerCase().replace(/[^0-9a-f]/g, "");
  return clean.match(/.{1,4}/g)?.join(" ") ?? clean;
}

function assertWebCrypto(): void {
  if (typeof window === "undefined" || !window.crypto?.subtle) {
    throw new Error(
      "WebCrypto tidak tersedia. Gunakan HTTPS atau localhost di browser modern.",
    );
  }
}

/**
 * Generate a fresh keypair, export only the public half, and store the
 * non-extractable private half under its fingerprint.
 */
export async function generateRequesterKey(): Promise<GeneratedRequesterKey> {
  assertWebCrypto();

  const pair = await crypto.subtle.generateKey(
    {
      name: "RSA-OAEP",
      modulusLength: 3072,
      publicExponent: new Uint8Array([1, 0, 1]),
      hash: "SHA-256",
    },
    false, // private key stays non-extractable; the public key remains exportable
    ["encrypt", "decrypt"],
  );

  const spki = await crypto.subtle.exportKey("spki", pair.publicKey);
  const fingerprint = await fingerprintSpki(spki);
  const record: StoredRequesterKey = {
    fingerprint,
    privateKey: pair.privateKey,
    publicKeySpki: bytesToBase64(new Uint8Array(spki)),
    createdAt: new Date().toISOString(),
  };
  await withStore("readwrite", (store) => requestResult(store.put(record)));

  return { fingerprint, publicKeySpki: record.publicKeySpki };
}

export async function getStoredKey(
  fingerprint: string,
): Promise<StoredRequesterKey | null> {
  if (typeof indexedDB === "undefined") return null;
  try {
    const record = await withStore("readonly", (store) =>
      requestResult<StoredRequesterKey | undefined>(store.get(fingerprint)),
    );
    return record ?? null;
  } catch {
    return null;
  }
}

export async function hasStoredKey(fingerprint: string): Promise<boolean> {
  return (await getStoredKey(fingerprint)) !== null;
}

/** Every key this browser has created, newest first. */
export async function listStoredKeys(): Promise<StoredRequesterKey[]> {
  if (typeof indexedDB === "undefined") return [];
  try {
    const records = await withStore("readonly", (store) =>
      requestResult<StoredRequesterKey[]>(store.getAll()),
    );
    return records.sort((a, b) => b.createdAt.localeCompare(a.createdAt));
  } catch {
    return [];
  }
}

export async function deleteStoredKey(fingerprint: string): Promise<void> {
  if (typeof indexedDB === "undefined") return;
  try {
    await withStore("readwrite", (store) => requestResult(store.delete(fingerprint)));
  } catch {
    // A key that cannot be deleted is still only useful on this device.
  }
}
