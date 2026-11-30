"""End-to-end tests for the Tugas 3 endpoints."""

import base64
from io import BytesIO

import pytest
from pypdf import PdfWriter
from sqlalchemy import select

from app.models.enums import ActivityAction
from app.services import storage
from tests.test_files import _auth, bucket  # noqa: F401,F811 (shared fixtures)
from tests.test_patients import _make_user
from tests.test_shares import requester_key, requester_spki  # noqa: F401,F811

pytestmark = pytest.mark.usefixtures("bucket", "client")

SIGNING_PIN = "signature-pin-123"


@pytest.fixture
def alice(db_session):
    return _make_user(db_session, "Alice")


@pytest.fixture
def alice_patient(client, alice):
    from tests.test_patients import _create

    response = _create(client, alice)
    assert response.status_code == 201
    return response.json()["data"]


def db_scalar(db_session, file_id):
    from uuid import UUID

    from app.models.files import Files

    return db_session.scalar(select(Files).where(Files.id == UUID(file_id)))


def pdf_bytes() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def upload_pdf(client, alice, patient_id, content=None, filename="rujukan.pdf"):
    return client.post(
        f"/patients/{patient_id}/files",
        files={"file": (filename, content or pdf_bytes(), "application/pdf")},
        data={"category": "office_document"},
        headers=_auth(alice),
    )


def create_key(client, alice, pin=SIGNING_PIN):
    response = client.post("/signing/key", json={"pin": pin}, headers=_auth(alice))
    assert response.status_code == 201, response.text
    return response.json()["data"]


def sign_file(client, alice, file_id, pin=SIGNING_PIN, reason="Surat rujukan"):
    return client.post(
        f"/files/{file_id}/sign",
        json={"pin": pin, "reason": reason},
        headers=_auth(alice),
    )


class TestSigningKey:
    def test_keygen_status_and_ca(self, client, alice):
        assert client.get("/signing/key", headers=_auth(alice)).json()["data"]["has_key"] is False

        key = create_key(client, alice)
        assert len(key["fingerprint"]) == 64
        assert key["certificate_pem"].startswith("-----BEGIN CERTIFICATE-----")

        status = client.get("/signing/key", headers=_auth(alice)).json()["data"]
        assert status["has_key"] is True
        assert status["fingerprint"] == key["fingerprint"]

        conflict = client.post("/signing/key", json={"pin": SIGNING_PIN}, headers=_auth(alice))
        assert conflict.status_code == 409

        ca_response = client.get("/signing/ca.pem")
        assert ca_response.status_code == 200
        assert ca_response.text.startswith("-----BEGIN CERTIFICATE-----")

    def test_correct_password_revokes_even_with_wrong_pin(
        self, client, alice, db_session
    ):
        create_key(client, alice)
        # The login password is also accepted when the PIN is forgotten/wrong.
        response = client.post(
            "/signing/key/revoke",
            json={"pin": "wrong-pin", "password": "rahasia-kuat-123"},
            headers=_auth(alice),
        )
        assert response.status_code == 200, response.text
        assert client.get("/signing/key", headers=_auth(alice)).json()["data"]["has_key"] is False

        db_session.expire_all()
        from sqlalchemy import func, select

        from app.models.activity_logs import ActivityLogs

        pin_failures = db_session.scalar(
            select(func.count())
            .select_from(ActivityLogs)
            .where(
                ActivityLogs.action == ActivityAction.SIGN_PIN_FAILED,
                ActivityLogs.user_id == alice.id,
            )
        )
        assert pin_failures == 1  # the wrong PIN is still logged

    def test_five_wrong_pins_lock_the_key(self, client, alice, db_session):
        create_key(client, alice)
        from tests.test_patients import _create

        patient = _create(client, alice).json()["data"]
        file_id = upload_pdf(client, alice, patient["id"]).json()["data"]["id"]
        for expected in (422, 422, 422, 422, 423):
            response = sign_file(client, alice, file_id, pin="wrong-pin")
            assert response.status_code == expected, response.text

        db_session.expire_all()
        status = client.get("/signing/key", headers=_auth(alice)).json()["data"]
        assert status["failed_attempts"] == 5
        assert status["locked_until"] is not None

        from sqlalchemy import func, select

        from app.models.activity_logs import ActivityLogs

        count = db_session.scalar(
            select(func.count())
            .select_from(ActivityLogs)
            .where(
                ActivityLogs.action == ActivityAction.SIGN_PIN_FAILED,
                ActivityLogs.user_id == alice.id,
            )
        )
        assert count == 5


class TestSignAndVerify:
    def test_sign_stored_verify_upload_and_revoke(
        self, client, alice, alice_patient, bucket, db_session
    ):
        source_id = upload_pdf(client, alice, alice_patient["id"]).json()["data"]["id"]
        key = create_key(client, alice)

        result = sign_file(client, alice, source_id)
        assert result.status_code == 200, result.text
        payload = result.json()["data"]
        signed_id = payload["file_id"]
        assert signed_id != source_id
        assert payload["signature"]["status"] == "valid"
        assert payload["signature"]["fingerprint"] == key["fingerprint"]
        assert payload["signature"]["reason"] == "Surat rujukan"

        # The original is untouched and the signed copy is flagged in its metadata.
        listing = client.get(
            f"/patients/{alice_patient['id']}/files", headers=_auth(alice)
        ).json()["data"]
        rows = {row["id"]: row for row in listing}
        assert rows[source_id]["signature"] is None
        assert rows[signed_id]["signature"]["status"] == "valid"

        # Stored verification recomputes from the decrypted bytes.
        verified = client.get(
            f"/files/{signed_id}/signature", headers=_auth(alice)
        ).json()["data"]
        assert verified["status"] == "valid"
        assert verified["signer_name"] == "Alice"

        # Upload-only verification: plain PDF is unsigned, signed PDF is valid.
        # The uploaded file must be the decrypted PDF, not the SIA1 object.
        signed_blob = client.get(
            f"/files/{signed_id}/download", headers=_auth(alice)
        ).content
        upload_verify = client.post(
            "/signatures/verify",
            files={"file": ("cek.pdf", signed_blob, "application/pdf")},
            headers=_auth(alice),
        )
        assert upload_verify.status_code == 200
        assert upload_verify.json()["data"]["status"] == "valid"

        unsigned = client.post(
            "/signatures/verify",
            files={"file": ("polos.pdf", pdf_bytes(), "application/pdf")},
            headers=_auth(alice),
        )
        assert unsigned.json()["data"]["status"] == "unsigned"

        # Tamper with one byte inside the signed ranges, then re-encrypt it with
        # the row's own keys so the container still passes its integrity check.
        from app.services import file_crypto
        from app.services.crypto.envelope import unwrap_key

        row = db_scalar(db_session, signed_id)
        aad = file_crypto.build_aad(row.owner_id, row.id)
        dek = unwrap_key(row.dek_wrapped)
        mac_key = unwrap_key(row.mac_key_wrapped) if row.mac_key_wrapped else None
        plaintext = bytearray(signed_blob)
        plaintext[200] ^= 0xFF
        encrypted = file_crypto.encrypt(row.algorithm, bytes(plaintext), dek, aad, mac_key)
        key_name = storage.archive_key(signed_id)
        bucket.objects[key_name] = encrypted.blob
        row.iv = encrypted.iv
        row.auth_tag = encrypted.tag
        # Keep the container consistent so the signature layer is what fails.
        import hashlib

        row.sha256_plain = hashlib.sha256(bytes(plaintext)).digest()
        db_session.flush()

        tampered = client.get(
            f"/files/{signed_id}/signature", headers=_auth(alice)
        ).json()["data"]
        assert tampered["status"] == "invalid"

        # Restore, then revoke: old signatures keep their authenticity but gain
        # the "key revoked after signing" status (TT-07 / TT-10).
        restored = file_crypto.encrypt(row.algorithm, signed_blob, dek, aad, mac_key)
        bucket.objects[key_name] = restored.blob
        row.iv = restored.iv
        row.auth_tag = restored.tag
        row.sha256_plain = hashlib.sha256(signed_blob).digest()
        db_session.flush()
        revoked = client.post(
            "/signing/key/revoke", json={"pin": SIGNING_PIN}, headers=_auth(alice)
        )
        assert revoked.status_code == 200, revoked.text
        assert client.get("/signing/key", headers=_auth(alice)).json()["data"]["has_key"] is False
        after = client.get(
            f"/files/{signed_id}/signature", headers=_auth(alice)
        ).json()["data"]
        assert after["status"] == "valid_key_revoked"

    def test_rejects_non_pdf_and_second_signature(self, client, alice, alice_patient):
        from tests.test_files import jpeg_bytes

        jpeg = client.post(
            f"/patients/{alice_patient['id']}/files",
            files={"file": ("foto.jpg", jpeg_bytes(), "application/octet-stream")},
            data={"category": "clinical_image"},
            headers=_auth(alice),
        )
        assert jpeg.status_code == 201
        jpeg_id = jpeg.json()["data"]["id"]
        create_key(client, alice)
        rejected = sign_file(client, alice, jpeg_id)
        assert rejected.status_code == 422
        assert rejected.json()["error"]["code"] == "invalid_signing_document"

        source_id = upload_pdf(client, alice, alice_patient["id"]).json()["data"]["id"]
        first = sign_file(client, alice, source_id)
        assert first.status_code == 200
        signed_id = first.json()["data"]["file_id"]
        second = sign_file(client, alice, signed_id)
        assert second.status_code == 422
        assert second.json()["error"]["details"]["reason"] == "already_signed"

    def test_shared_file_signature(
        self, client, db_session, alice, alice_patient, requester_key, requester_spki
    ):
        from tests.test_patients import _make_user
        from tests.test_shares import _approve, _request, _token_key

        requester = _make_user(db_session, "Peminta")

        source_id = upload_pdf(client, alice, alice_patient["id"]).json()["data"]["id"]
        create_key(client, alice)
        signed_id = sign_file(client, alice, source_id).json()["data"]["file_id"]

        _request(client, requester, alice.email, requester_spki)
        request_id = client.get("/share-requests/incoming", headers=_auth(alice)).json()["data"][0][
            "id"
        ]
        approved = _approve(client, alice, request_id, alice_patient["id"], [signed_id])
        assert approved.status_code == 200, approved.text
        body = approved.json()["data"]
        share_key = _token_key(body["token"], requester_key)

        response = client.post(
            f"/share-grants/{body['grant_id']}/files/{signed_id}/signature",
            json={"share_key": base64.b64encode(share_key).decode("ascii")},
            headers=_auth(requester),
        )
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        assert data["status"] == "valid"
        assert data["signer_name"] == "Alice"
