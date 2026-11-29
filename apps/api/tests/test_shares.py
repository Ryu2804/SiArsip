"""Tests for cross-account sharing (Tugas 2).

The object store is an in-memory fake; the database runs inside the rollback
transaction from ``conftest.client``. RSA keypairs are generated per test module
so the token round-trip exercises the same 3072-bit OAEP parameters as the
browser.
"""

import base64
import hashlib
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from sqlalchemy import select

from app.models.activity_logs import ActivityLogs
from app.models.enums import ActivityAction, ShareRequestStatus
from app.models.shares import ShareGrant, ShareGrantFile, ShareRequest
from app.services import share_crypto, storage
from tests.test_files import FakeBucket, jpeg_bytes, upload
from tests.test_patients import _auth, _create, _make_user

pytestmark = pytest.mark.usefixtures("client")


@pytest.fixture
def bucket(monkeypatch) -> FakeBucket:
    """In-memory object store; share downloads use the same storage helpers."""
    fake = FakeBucket()
    monkeypatch.setattr(storage, "put_object", fake.put_object)
    monkeypatch.setattr(storage, "get_object", fake.get_object)
    monkeypatch.setattr(storage, "delete_objects", fake.delete_objects)
    return fake


# ---------------------------------------------------------------------------
# Keys and token helpers
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def requester_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=3072)


@pytest.fixture(scope="module")
def requester_spki(requester_key) -> bytes:
    return requester_key.public_key().public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )


def _request_body(owner_email: str, spki_der: bytes, reason: str = "Konsultasi luka kaki") -> dict:
    return {
        "owner_email": owner_email,
        "reason": reason,
        "requester_public_key": base64.b64encode(spki_der).decode("ascii"),
    }


def _request(client, requester, owner_email, spki_der, reason="Konsultasi luka kaki"):
    return client.post(
        "/share-requests",
        json=_request_body(owner_email, spki_der, reason),
        headers=_auth(requester),
    )


def _approve(client, owner, request_id, patient_id, file_ids, days=7):
    return client.post(
        f"/share-requests/{request_id}/approve",
        json={
            "patient_id": patient_id,
            "file_ids": file_ids,
            "expires_in_days": days,
            "fingerprint_confirmed": True,
        },
        headers=_auth(owner),
    )


def _token_key(token: str, private_key: rsa.RSAPrivateKey) -> bytes:
    grant_id, ciphertext = share_crypto.parse_token(token)
    return private_key.decrypt(
        ciphertext,
        padding.OAEP(
            mgf=padding.MGF1(algorithm=hashes.SHA256()),
            algorithm=hashes.SHA256(),
            label=str(grant_id).encode("ascii"),
        ),
    )


def _unlock(client, requester, grant_id, key: bytes):
    return client.post(
        f"/share-grants/{grant_id}/unlock",
        json={"share_key": base64.b64encode(key).decode("ascii")},
        headers=_auth(requester),
    )


def _download(client, requester, grant_id, file_id, key: bytes):
    return client.post(
        f"/share-grants/{grant_id}/files/{file_id}/download",
        json={"share_key": base64.b64encode(key).decode("ascii")},
        headers=_auth(requester),
    )


# ---------------------------------------------------------------------------
# Request creation and visibility
# ---------------------------------------------------------------------------


def test_create_request_always_202_and_does_not_reveal_accounts(
    client, db_session, requester_key, requester_spki
):
    owner = _make_user(db_session, "Pemilik")
    requester = _make_user(db_session, "Peminta")

    known = _request(client, requester, owner.email.upper(), requester_spki)
    unknown = _request(
        client, requester, f"tidak-ada-{uuid.uuid4().hex}@example.com", requester_spki
    )

    assert known.status_code == 202
    assert unknown.status_code == 202
    assert known.json() == unknown.json()
    assert known.json()["data"] == {"status": "accepted"}

    rows = list(
        db_session.scalars(
            select(ShareRequest).where(ShareRequest.requester_id == requester.id)
        )
    )
    assert len(rows) == 2
    known_row = next(row for row in rows if row.owner_id == owner.id)
    assert known_row.owner_email_lower == owner.email.lower()
    assert known_row.status is ShareRequestStatus.PENDING
    assert len(known_row.pubkey_fingerprint) == 32
    assert known_row.reason_encrypted != b"Konsultasi luka kaki"
    assert b"Konsultasi" not in known_row.reason_encrypted


def test_incoming_outgoing_and_scope(
    client, db_session, requester_key, requester_spki
):
    owner = _make_user(db_session, "Pemilik")
    requester = _make_user(db_session, "Peminta")
    stranger = _make_user(db_session, "Orang Lain")

    _request(client, requester, owner.email, requester_spki, "Alasan yang sangat privat")

    incoming = client.get("/share-requests/incoming", headers=_auth(owner)).json()
    assert incoming["meta"]["total"] == 1
    item = incoming["data"][0]
    assert item["requester_email"] == requester.email
    assert item["reason"] == "Alasan yang sangat privat"
    assert len(item["pubkey_fingerprint"]) == 32
    assert item["status"] == "pending"

    outgoing = client.get("/share-requests/outgoing", headers=_auth(requester)).json()
    assert outgoing["meta"]["total"] == 1
    assert outgoing["data"][0]["owner_email"] == owner.email.lower()
    assert outgoing["data"][0]["reason"] == "Alasan yang sangat privat"

    # A third account sees neither side and cannot decide the request.
    assert client.get("/share-requests/incoming", headers=_auth(stranger)).json()["data"] == []
    assert client.get("/share-requests/outgoing", headers=_auth(stranger)).json()["data"] == []
    request_id = item["id"]
    assert (
        client.post(
            f"/share-requests/{request_id}/approve",
            json={
                "patient_id": str(uuid.uuid4()),
                "file_ids": [str(uuid.uuid4())],
                "expires_in_days": 7,
                "fingerprint_confirmed": True,
            },
            headers=_auth(stranger),
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/share-requests/{request_id}/reject", headers=_auth(stranger)
        ).status_code
        == 404
    )


def test_unauthenticated_sharing_is_401(client):
    assert client.get("/share-requests/incoming").status_code == 401
    assert client.post("/share-requests", json={}).status_code == 401


def test_approve_requires_fingerprint_confirmation(
    client, db_session, requester_key, requester_spki, bucket
):
    owner = _make_user(db_session, "Pemilik")
    requester = _make_user(db_session, "Peminta")
    patient = _create(client, owner).json()["data"]
    file = upload(client, owner, patient["id"], jpeg_bytes()).json()["data"]
    _request(client, requester, owner.email, requester_spki)
    request_id = client.get("/share-requests/incoming", headers=_auth(owner)).json()["data"][0][
        "id"
    ]

    response = client.post(
        f"/share-requests/{request_id}/approve",
        json={
            "patient_id": patient["id"],
            "file_ids": [file["id"]],
            "expires_in_days": 7,
            "fingerprint_confirmed": False,
        },
        headers=_auth(owner),
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "share_not_allowed"


# ---------------------------------------------------------------------------
# Approval, token, unlock and download
# ---------------------------------------------------------------------------


def test_approve_token_roundtrip_unlock_and_download(
    client, db_session, requester_key, requester_spki, bucket
):
    owner = _make_user(db_session, "Pemilik")
    requester = _make_user(db_session, "Peminta")

    patient = _create(client, owner).json()["data"]
    content = jpeg_bytes()
    file = upload(client, owner, patient["id"], content).json()["data"]

    _request(client, requester, owner.email, requester_spki)
    request_id = client.get("/share-requests/incoming", headers=_auth(owner)).json()["data"][0][
        "id"
    ]
    approved = _approve(client, owner, request_id, patient["id"], [file["id"]])
    assert approved.status_code == 200, approved.text
    body = approved.json()["data"]

    assert body["token"].startswith("SIA-SHARE-1.")
    assert len(body["fingerprint"]) == 32
    assert body["patient"]["name"] == patient["name"]
    assert [item["id"] for item in body["files"]] == [file["id"]]

    share_key = _token_key(body["token"], requester_key)
    assert len(share_key) == 32

    grant = db_session.get(ShareGrant, uuid.UUID(body["grant_id"]))
    assert grant is not None
    assert grant.share_key_wrapped is not None
    assert grant.patient_snapshot_encrypted is not None
    assert b"luka" not in grant.patient_snapshot_encrypted.lower()
    assert grant.failed_attempts == 0

    grant_file = db_session.get(
        ShareGrantFile, (grant.id, uuid.UUID(file["id"]))
    )
    assert grant_file is not None
    assert grant_file.dek_wrapped_by_share is not None

    unlocked = _unlock(client, requester, body["grant_id"], share_key)
    assert unlocked.status_code == 200, unlocked.text
    data = unlocked.json()["data"]
    assert data["patient"]["name"] == patient["name"]
    assert data["patient"]["mrn"] == patient["mrn"]
    assert [item["id"] for item in data["files"]] == [file["id"]]

    downloaded = _download(client, requester, body["grant_id"], file["id"], share_key)
    assert downloaded.status_code == 200, downloaded.text
    assert downloaded.content == content
    assert hashlib.sha256(downloaded.content).hexdigest() == file["sha256"]

    # A successful unlock resets the failure counter.
    db_session.refresh(grant)
    assert grant.failed_attempts == 0


def test_owner_can_reissue_but_requester_cannot(
    client, db_session, requester_key, requester_spki, bucket
):
    owner = _make_user(db_session, "Pemilik")
    requester = _make_user(db_session, "Peminta")
    patient = _create(client, owner).json()["data"]
    file = upload(client, owner, patient["id"], jpeg_bytes()).json()["data"]
    _request(client, requester, owner.email, requester_spki)
    request_id = client.get("/share-requests/incoming", headers=_auth(owner)).json()["data"][0][
        "id"
    ]
    body = _approve(client, owner, request_id, patient["id"], [file["id"]]).json()["data"]

    reissued = client.post(
        f"/share-grants/{body['grant_id']}/reissue-token", headers=_auth(owner)
    )
    assert reissued.status_code == 200
    assert reissued.json()["data"]["token"].startswith("SIA-SHARE-1.")
    assert _token_key(reissued.json()["data"]["token"], requester_key) == _token_key(
        body["token"], requester_key
    )

    denied = client.post(
        f"/share-grants/{body['grant_id']}/reissue-token", headers=_auth(requester)
    )
    assert denied.status_code == 404

    denied_revoke = client.post(
        f"/share-grants/{body['grant_id']}/revoke", headers=_auth(requester)
    )
    assert denied_revoke.status_code == 404


def test_unselected_file_is_404_and_other_grants_are_404(
    client, db_session, requester_key, requester_spki, bucket
):
    owner = _make_user(db_session, "Pemilik")
    requester = _make_user(db_session, "Peminta")
    stranger = _make_user(db_session, "Orang Lain")
    patient = _create(client, owner).json()["data"]
    selected = upload(client, owner, patient["id"], jpeg_bytes()).json()["data"]
    other = upload(client, owner, patient["id"], jpeg_bytes()).json()["data"]

    _request(client, requester, owner.email, requester_spki)
    request_id = client.get("/share-requests/incoming", headers=_auth(owner)).json()["data"][0][
        "id"
    ]
    body = _approve(client, owner, request_id, patient["id"], [selected["id"]]).json()["data"]
    key = _token_key(body["token"], requester_key)

    assert (
        _download(client, requester, body["grant_id"], other["id"], key).status_code == 404
    )
    assert (
        _download(client, stranger, body["grant_id"], selected["id"], key).status_code == 404
    )
    assert _unlock(client, stranger, body["grant_id"], key).status_code == 404
    assert _unlock(client, owner, body["grant_id"], key).status_code == 404


def test_approve_rejects_pin_protected_files(
    client, db_session, requester_key, requester_spki, bucket
):
    owner = _make_user(db_session, "Pemilik")
    requester = _make_user(db_session, "Peminta")
    patient = _create(client, owner).json()["data"]

    uploaded = client.post(
        f"/patients/{patient['id']}/files",
        files={"file": ("pin.jpg", jpeg_bytes(), "application/octet-stream")},
        data={"category": "clinical_image", "pin": "123456"},
        headers=_auth(owner),
    )
    assert uploaded.status_code == 201, uploaded.text
    file = uploaded.json()["data"]

    _request(client, requester, owner.email, requester_spki)
    request_id = client.get("/share-requests/incoming", headers=_auth(owner)).json()["data"][0][
        "id"
    ]
    response = _approve(client, owner, request_id, patient["id"], [file["id"]])
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "share_not_allowed"
    assert response.json()["error"]["details"]["reason"] == "pin"


def test_foreign_patient_or_file_is_404(
    client, db_session, requester_key, requester_spki, bucket
):
    owner = _make_user(db_session, "Pemilik")
    other_owner = _make_user(db_session, "Pemilik Lain")
    requester = _make_user(db_session, "Peminta")

    patient = _create(client, owner).json()["data"]
    file = upload(client, owner, patient["id"], jpeg_bytes()).json()["data"]
    foreign_patient = _create(client, other_owner).json()["data"]
    foreign_file = upload(client, other_owner, foreign_patient["id"], jpeg_bytes()).json()["data"]

    _request(client, requester, owner.email, requester_spki)
    request_id = client.get("/share-requests/incoming", headers=_auth(owner)).json()["data"][0][
        "id"
    ]

    assert (
        _approve(client, owner, request_id, foreign_patient["id"], [file["id"]]).status_code
        == 404
    )
    assert (
        _approve(client, owner, request_id, patient["id"], [foreign_file["id"]]).status_code
        == 404
    )
    # The request is still pending after the failed attempts.
    assert (
        client.get("/share-requests/incoming", headers=_auth(owner)).json()["data"][0][
            "status"
        ]
        == "pending"
    )


# ---------------------------------------------------------------------------
# Wrong key, lock, re-approval
# ---------------------------------------------------------------------------


def test_five_wrong_keys_lock_and_shred(
    client, db_session, requester_key, requester_spki, bucket
):
    owner = _make_user(db_session, "Pemilik")
    requester = _make_user(db_session, "Peminta")
    patient = _create(client, owner).json()["data"]
    file = upload(client, owner, patient["id"], jpeg_bytes()).json()["data"]
    _request(client, requester, owner.email, requester_spki)
    request_id = client.get("/share-requests/incoming", headers=_auth(owner)).json()["data"][0][
        "id"
    ]
    body = _approve(client, owner, request_id, patient["id"], [file["id"]]).json()["data"]
    grant_id = body["grant_id"]

    for attempt in range(1, 5):
        response = _unlock(client, requester, grant_id, b"\x00" * 32)
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "share_key_invalid"
        assert response.json()["error"]["details"]["attempts_remaining"] == 5 - attempt

    fifth = _unlock(client, requester, grant_id, b"\x00" * 32)
    assert fifth.status_code == 423
    assert fifth.json()["error"]["code"] == "share_locked"

    grant = db_session.get(ShareGrant, uuid.UUID(grant_id))
    db_session.refresh(grant)
    assert grant.failed_attempts == 5
    assert grant.share_key_wrapped is None
    assert grant.patient_snapshot_encrypted is None
    assert grant.revoked_at is not None
    assert db_session.scalars(
        select(ShareGrantFile).where(ShareGrantFile.grant_id == grant.id)
    ).all() == []
    db_session.refresh(grant.request)
    assert grant.request.status is ShareRequestStatus.LOCKED

    # Even the correct key cannot reopen a locked grant.
    correct = _token_key(body["token"], requester_key)
    assert _unlock(client, requester, grant_id, correct).status_code == 423

    # The owner can approve the locked request again, creating a fresh grant.
    reapproved = _approve(client, owner, request_id, patient["id"], [file["id"]])
    assert reapproved.status_code == 200, reapproved.text
    new_body = reapproved.json()["data"]
    assert new_body["grant_id"] != grant_id
    new_key = _token_key(new_body["token"], requester_key)
    assert _unlock(client, requester, new_body["grant_id"], new_key).status_code == 200


def test_invalid_key_shape_counts_as_an_attempt(
    client, db_session, requester_key, requester_spki, bucket
):
    owner = _make_user(db_session, "Pemilik")
    requester = _make_user(db_session, "Peminta")
    patient = _create(client, owner).json()["data"]
    file = upload(client, owner, patient["id"], jpeg_bytes()).json()["data"]
    _request(client, requester, owner.email, requester_spki)
    request_id = client.get("/share-requests/incoming", headers=_auth(owner)).json()["data"][0][
        "id"
    ]
    body = _approve(client, owner, request_id, patient["id"], [file["id"]]).json()["data"]

    response = client.post(
        f"/share-grants/{body['grant_id']}/unlock",
        json={"share_key": "not-base64"},
        headers=_auth(requester),
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "share_key_invalid"
    assert response.json()["error"]["details"]["attempts_remaining"] == 4


# ---------------------------------------------------------------------------
# Revoke and expiry
# ---------------------------------------------------------------------------


def test_revoke_shreds_and_blocks_everything(
    client, db_session, requester_key, requester_spki, bucket
):
    owner = _make_user(db_session, "Pemilik")
    requester = _make_user(db_session, "Peminta")
    patient = _create(client, owner).json()["data"]
    file = upload(client, owner, patient["id"], jpeg_bytes()).json()["data"]
    _request(client, requester, owner.email, requester_spki)
    request_id = client.get("/share-requests/incoming", headers=_auth(owner)).json()["data"][0][
        "id"
    ]
    body = _approve(client, owner, request_id, patient["id"], [file["id"]]).json()["data"]
    key = _token_key(body["token"], requester_key)

    revoked = client.post(f"/share-grants/{body['grant_id']}/revoke", headers=_auth(owner))
    assert revoked.status_code == 200
    assert revoked.json()["data"]["status"] == "revoked"

    grant = db_session.get(ShareGrant, uuid.UUID(body["grant_id"]))
    db_session.refresh(grant)
    assert grant.share_key_wrapped is None
    assert grant.patient_snapshot_encrypted is None
    assert db_session.scalars(
        select(ShareGrantFile).where(ShareGrantFile.grant_id == grant.id)
    ).all() == []

    assert _unlock(client, requester, body["grant_id"], key).status_code == 410
    assert (
        _download(client, requester, body["grant_id"], file["id"], key).status_code == 410
    )
    assert (
        client.post(
            f"/share-grants/{body['grant_id']}/reissue-token", headers=_auth(owner)
        ).status_code
        == 410
    )

    # A revoked request cannot be approved again.
    assert _approve(client, owner, request_id, patient["id"], [file["id"]]).status_code == 409


def test_expiry_is_checked_on_every_request_and_shreds(
    client, db_session, requester_key, requester_spki, bucket
):
    owner = _make_user(db_session, "Pemilik")
    requester = _make_user(db_session, "Peminta")
    patient = _create(client, owner).json()["data"]
    file = upload(client, owner, patient["id"], jpeg_bytes()).json()["data"]
    _request(client, requester, owner.email, requester_spki)
    request_id = client.get("/share-requests/incoming", headers=_auth(owner)).json()["data"][0][
        "id"
    ]
    body = _approve(client, owner, request_id, patient["id"], [file["id"]]).json()["data"]
    key = _token_key(body["token"], requester_key)

    grant = db_session.get(ShareGrant, uuid.UUID(body["grant_id"]))
    grant.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db_session.commit()

    response = _unlock(client, requester, body["grant_id"], key)
    assert response.status_code == 410
    assert response.json()["error"]["code"] == "share_expired"

    db_session.refresh(grant)
    assert grant.share_key_wrapped is None
    assert grant.patient_snapshot_encrypted is None
    assert db_session.scalars(
        select(ShareGrantFile).where(ShareGrantFile.grant_id == grant.id)
    ).all() == []
    db_session.refresh(grant.request)
    assert grant.request.status == ShareRequestStatus.EXPIRED


def test_expiry_job_is_idempotent(
    client, db_session, requester_key, requester_spki, bucket
):
    from app.services import share_service

    owner = _make_user(db_session, "Pemilik")
    requester = _make_user(db_session, "Peminta")
    patient = _create(client, owner).json()["data"]
    file = upload(client, owner, patient["id"], jpeg_bytes()).json()["data"]
    _request(client, requester, owner.email, requester_spki)
    request_id = client.get("/share-requests/incoming", headers=_auth(owner)).json()["data"][0][
        "id"
    ]
    body = _approve(client, owner, request_id, patient["id"], [file["id"]]).json()["data"]

    grant = db_session.get(ShareGrant, uuid.UUID(body["grant_id"]))
    grant.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db_session.commit()

    assert share_service.expire_overdue(db_session) == 1
    assert share_service.expire_overdue(db_session) == 0


# ---------------------------------------------------------------------------
# Audit trail
# ---------------------------------------------------------------------------


def test_grant_logs_record_both_sides_without_patient_identity(
    client, db_session, requester_key, requester_spki, bucket
):
    owner = _make_user(db_session, "Pemilik")
    requester = _make_user(db_session, "Peminta")
    patient = _create(client, owner).json()["data"]
    file = upload(client, owner, patient["id"], jpeg_bytes()).json()["data"]
    _request(client, requester, owner.email, requester_spki)
    request_id = client.get("/share-requests/incoming", headers=_auth(owner)).json()["data"][0][
        "id"
    ]
    body = _approve(client, owner, request_id, patient["id"], [file["id"]]).json()["data"]
    key = _token_key(body["token"], requester_key)
    _unlock(client, requester, body["grant_id"], key)

    logs = client.get(
        f"/share-grants/{body['grant_id']}/logs", headers=_auth(owner)
    )
    assert logs.status_code == 200
    actions = [item["action"] for item in logs.json()["data"]]
    assert "share_approve" in actions
    assert "share_open" in actions

    # The requester can read the same grant trail; an unrelated account cannot.
    assert (
        client.get(
            f"/share-grants/{body['grant_id']}/logs", headers=_auth(requester)
        ).status_code
        == 200
    )
    stranger = _make_user(db_session, "Orang Lain")
    assert (
        client.get(
            f"/share-grants/{body['grant_id']}/logs", headers=_auth(stranger)
        ).status_code
        == 404
    )

    rows = list(
        db_session.scalars(
            select(ActivityLogs).where(ActivityLogs.share_grant_id == uuid.UUID(body["grant_id"]))
        )
    )
    assert {row.action for row in rows} >= {
        ActivityAction.SHARE_APPROVE,
        ActivityAction.SHARE_OPEN,
    }
    # No patient identity is stored in the audit trail.
    assert all(patient["name"].encode() not in (row.action.value.encode()) for row in rows)
