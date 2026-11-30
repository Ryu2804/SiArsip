"""Hand-written digital-signature engine for Tugas 3.

Layers:

* ``rsa``     EMSA-PKCS1-v1_5, blinding, sign/verify
* ``x509``    Root CA and per-user certificate construction/chain checks
* ``cms``     detached CMS SignedData assembly and verification
* ``pdf``     incremental PDF updates, ByteRange, visible appearance, tamper checks
* ``ca``      encrypted Root CA key store
* ``keys``    Argon2id + AES-GCM sealing of the user's private key

Only key generation, hashing, encryption, PDF structure and DER encoding are
delegated to libraries; every step that creates or checks a signature is here.
"""
