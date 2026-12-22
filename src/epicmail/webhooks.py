"""Checks the ``EpicMail-Signature`` header on webhook events."""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import time
from typing import Any, Dict, Optional, Union


class WebhookVerificationError(Exception):
    pass


def verify_webhook(payload: Union[str, bytes], signature: Optional[str], secret: str, *, tolerance_seconds: int = 300, now: Optional[int] = None) -> Dict[str, Any]:
    """Checks ``signature`` (``t=<unix seconds>,v1=<hex HMAC-SHA256 of "t.body">``) and returns the parsed event.

    Pass the raw request body exactly as received: JSON that was parsed and serialised again won't match.
    Events signed more than ``tolerance_seconds`` ago (default 300) are refused, so a captured request
    can't be replayed later.
    """
    if not secret:
        raise WebhookVerificationError("Pass the webhook signing secret (whsec_...).")
    if not signature:
        raise WebhookVerificationError("The request has no EpicMail-Signature header.")
    body = payload.encode("utf-8") if isinstance(payload, str) else payload
    parts = {}
    for part in signature.split(","):
        name, _, value = part.partition("=")
        parts[name.strip()] = value.strip()
    timestamp, given = parts.get("t", ""), parts.get("v1", "")
    if not re.fullmatch(r"[0-9]+", timestamp) or not re.fullmatch(r"[0-9a-fA-F]{64}", given):
        raise WebhookVerificationError("The EpicMail-Signature header is malformed.")
    current = int(time.time()) if now is None else now
    if abs(current - int(timestamp)) > tolerance_seconds:
        raise WebhookVerificationError("The event is too old or its clock is off. Check your server time.")
    expected = hmac.new(secret.encode("utf-8"), timestamp.encode("ascii") + b"." + body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, given.lower()):
        raise WebhookVerificationError("The signature does not match. Check the secret, and pass the raw request body.")
    return json.loads(body)
