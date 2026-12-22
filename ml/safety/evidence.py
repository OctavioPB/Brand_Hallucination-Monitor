"""Tamper-evident event logs and RFC 3161 timestamps for incident files.

The hash chain shows that events were not altered, reordered or removed *within* a file.
On its own it cannot show when the file was created, since whoever holds the database
could rebuild the whole chain; that is what the external timestamp is for.
"""
from __future__ import annotations

import hashlib
import json
import secrets
from collections.abc import Sequence
from typing import Any

import httpx

GENESIS = "0" * 64


def event_hash(prev_hash: str, seq: int, event_type: str, created_at: str, payload: Any) -> str:
    body = json.dumps(
        [prev_hash, seq, event_type, created_at, payload],
        sort_keys=True, separators=(",", ":"), ensure_ascii=False,
    )
    return hashlib.sha256(body.encode()).hexdigest()


def verify_chain(events: Sequence[dict[str, Any]]) -> bool:
    """Check events exported by the incident API, in order."""
    prev = GENESIS
    for seq, e in enumerate(events, start=1):
        expected = event_hash(prev, seq, e["event_type"], e["created_at"], e["payload"])
        if e["seq"] != seq or e["prev_hash"] != prev or e["hash"] != expected:
            return False
        prev = expected
    return True


def _der(tag: int, content: bytes) -> bytes:
    size = len(content)
    if size < 0x80:
        return bytes([tag, size]) + content
    length = size.to_bytes((size.bit_length() + 7) // 8, "big")
    return bytes([tag, 0x80 | len(length)]) + length + content


def _der_int(value: int) -> bytes:
    return _der(0x02, value.to_bytes(value.bit_length() // 8 + 1, "big"))


def timestamp_request(digest_hex: str) -> bytes:
    """Build an RFC 3161 TimeStampReq for a SHA-256 digest."""
    sha256 = _der(0x30, bytes.fromhex("0609608648016503040201") + b"\x05\x00")
    imprint = _der(0x30, sha256 + _der(0x04, bytes.fromhex(digest_hex)))
    nonce = _der_int(secrets.randbits(63))
    return _der(0x30, _der_int(1) + imprint + nonce + b"\x01\x01\xff")


def request_timestamp(tsa_url: str, digest_hex: str) -> bytes:
    """Ask a timestamp authority to sign a digest. Only the hash leaves the system.

    Returns the raw TimeStampResp. Check it with
    ``openssl ts -verify -digest <hash> -in token.tsr -CAfile <authority CA>``;
    this function only checks that the authority answered and echoed the digest.
    """
    response = httpx.post(
        tsa_url,
        content=timestamp_request(digest_hex),
        headers={"Content-Type": "application/timestamp-query"},
        timeout=20.0,
    )
    response.raise_for_status()
    if bytes.fromhex(digest_hex) not in response.content:
        raise ValueError("Timestamp authority did not sign this digest")
    return response.content
