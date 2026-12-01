"""Create the SiArsip Root CA and print Vercel-ready environment variables.

Local development (files under SIGNING_CA_DIR)::

    venv\\Scripts\\python.exe scripts/setup_signing_ca.py

Serverless: copy the two values printed by ``--env`` into the backend
project's Environment Variables in Vercel::

    SIGNING_CA_CERT_PEM=-----BEGIN CERTIFICATE-----...
    SIGNING_CA_KEY_ENC=<base64 of the encrypted PKCS#8 key>

MASTER_KEY must be the same in both places, otherwise the encrypted key cannot
be opened.
"""

import sys

from app.services.signing import ca, x509

if __name__ == "__main__":
    certificate_der, _ = ca.ensure_ca()
    print("Root CA berhasil dibuat di", ca.ca_directory())
    print("Subjek:", x509.certificate_subject(certificate_der))
    print("Sidik jari SHA-256:", x509.certificate_fingerprint(certificate_der).hex())

    certificate_pem, encrypted_key = ca.export_environment()
    print("\n--- Nilai untuk environment variable Vercel ---")
    print(f"{ca.ENV_CERTIFICATE}={certificate_pem}")
    print(f"{ca.ENV_KEY}={encrypted_key}")
    if "--env" not in sys.argv:
        print("\nJalankan dengan --env untuk hanya mencetak nilai environment variable.")
