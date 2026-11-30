"""Create the SiArsip Root CA files before first use.

Run with the same environment as the API (MASTER_KEY and optional
SIGNING_CA_DIR)::

    venv\\Scripts\\python.exe scripts/setup_signing_ca.py

The script is idempotent: existing files are never overwritten.
"""

from app.services.signing import ca, x509

if __name__ == "__main__":
    certificate_der, _ = ca.ensure_ca()
    print("Root CA berhasil dibuat di", ca.ca_directory())
    print("Subjek:", x509.certificate_subject(certificate_der))
    print("Sidik jari SHA-256:", x509.certificate_fingerprint(certificate_der).hex())
