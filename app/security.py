import base64
import binascii
import hashlib
import time
from fastapi import Depends, HTTPException, Request, status
from cryptography.exceptions import InvalidSignature
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import get_current_user, parse_public_key
from app.db import get_db
from app.model import userProfileList

# For now stores in local render memory, if scaled use redis
_USED_NONCES: dict[str, int] = {}


def _prune_nonces(now: int) -> None:
    if len(_USED_NONCES) > 1000:
        expired = [n for n, exp in _USED_NONCES.items() if exp <= now]
        for n in expired:
            del _USED_NONCES[n]


async def verify_signed_request(
    request: Request,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    user_id = current_user.get("id")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid session payload.",
        )

    ts_str = request.headers.get("X-Timestamp")
    nonce = request.headers.get("X-Nonce")
    sig_b64 = request.headers.get("X-Signature")

    if not all([ts_str, nonce, sig_b64]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing digital signature headers.",
        )

    try:
        ts = int(ts_str)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid timestamp header.",
        )

    if not nonce.strip() or len(nonce) > 128:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid nonce.",
        )
    now = int(time.time())
    if abs(now - ts) > 60:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Request timestamp expired.",
        )


    if nonce in _USED_NONCES and _USED_NONCES[nonce] > now:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Replay detected: nonce already used.",
        )

    user_row = db.execute(
        select(userProfileList).where(userProfileList.id == user_id)
    ).scalar_one_or_none()

    if user_row is None or not user_row.public_key:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No registered public key for this user.",
        )

    raw_body = await request.body()
    body_hash = hashlib.sha256(raw_body).hexdigest()
    canonical_msg = (
        f"{request.method}\n{request.url.path}\n{ts_str}\n{nonce}\n{body_hash}"
    ).encode("utf-8")

    try:
        public_key = parse_public_key(user_row.public_key)
        sig_bytes = base64.b64decode(sig_b64.strip(), validate=True)
        public_key.verify(sig_bytes, canonical_msg)
    except (InvalidSignature, ValueError, binascii.Error):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid digital signature.",
        )

    _prune_nonces(now)
    _USED_NONCES[nonce] = now + 120

    return current_user