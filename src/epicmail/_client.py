"""The EpicMail Sending API client. Standard library only."""
from __future__ import annotations

import base64
import http.client
import json
import os
import socket
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple, Union

__version__ = "0.1.0"

DEFAULT_BASE_URL = "https://webmail.epickod.com"

# (method, url, headers, body bytes or None, timeout seconds) -> (status, response text)
Transport = Callable[[str, str, Dict[str, str], Optional[bytes], float], Tuple[int, str]]


class EpicMailError(Exception):
    """An error answer from the API, or a request that never got one (``status_code`` 0)."""

    def __init__(self, status_code: int, code: str, message: str, body: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.status_code = status_code
        #: The API's error name, such as ``validation_error``, or ``network_error`` and ``timeout``.
        self.code = code
        self.message = message
        #: The whole error answer. A failed batch adds ``failed_index`` and the ``data`` already queued.
        self.body = body

    def __repr__(self) -> str:
        return f"EpicMailError({self.status_code}, {self.code!r}, {self.message!r})"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    # urllib would resend the API key to whatever host a redirect names, and turn a POST into a GET.
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def _urllib_transport(method: str, url: str, headers: Dict[str, str], body: Optional[bytes], timeout: float) -> Tuple[int, str]:
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with _opener.open(request, timeout=timeout) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        with error:
            return error.code, error.read().decode("utf-8", "replace")


def _timestamp(value: Union[str, datetime]) -> str:
    if isinstance(value, str):
        return value
    # A naive datetime is taken as UTC, as the API's examples are.
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _email_body(email: Mapping[str, Any]) -> Dict[str, Any]:
    """Turns the SDK's conveniences (datetime, bytes) into the JSON the API expects."""
    body = dict(email)
    if body.get("scheduled_at") is not None:
        body["scheduled_at"] = _timestamp(body["scheduled_at"])
    if body.get("attachments"):
        body["attachments"] = [
            {**file, "content": base64.b64encode(file["content"]).decode("ascii") if isinstance(file["content"], (bytes, bytearray)) else file["content"]}
            for file in body["attachments"]
        ]
    return body


def _id(value: str) -> str:
    return urllib.parse.quote(value, safe="")


class _Resource:
    def __init__(self, client: "EpicMail"):
        self._client = client


class Emails(_Resource):
    def send(self, email: Mapping[str, Any], *, idempotency_key: Optional[str] = None) -> Dict[str, Any]:
        """POST /api/v1/emails. Retrying with the same ``idempotency_key`` never sends twice."""
        return self._client.request("POST", "/api/v1/emails", body=_email_body(email), idempotency_key=idempotency_key)

    def batch(self, emails: Sequence[Mapping[str, Any]], *, idempotency_key: Optional[str] = None) -> Dict[str, Any]:
        """Up to 100 emails, queued in order. If one fails, the error's ``body`` has ``failed_index`` and the ids already queued."""
        return self._client.request("POST", "/api/v1/emails/batch", body=[_email_body(email) for email in emails], idempotency_key=idempotency_key)

    def get(self, email_id: str) -> Dict[str, Any]:
        return self._client.request("GET", f"/api/v1/emails/{_id(email_id)}")

    def list(self, *, limit: Optional[int] = None, after: Optional[str] = None) -> Dict[str, Any]:
        return self._client.request("GET", "/api/v1/emails", query={"limit": limit, "after": after})

    def reschedule(self, email_id: str, scheduled_at: Union[str, datetime]) -> Dict[str, Any]:
        return self._client.request("PATCH", f"/api/v1/emails/{_id(email_id)}", body={"scheduled_at": _timestamp(scheduled_at)})

    def cancel(self, email_id: str) -> Dict[str, Any]:
        return self._client.request("POST", f"/api/v1/emails/{_id(email_id)}/cancel")


class Templates(_Resource):
    def create(self, template: Mapping[str, Any]) -> Dict[str, Any]:
        return self._client.request("POST", "/api/v1/templates", body=dict(template))

    def list(self) -> Dict[str, Any]:
        return self._client.request("GET", "/api/v1/templates")

    def get(self, template_id: str) -> Dict[str, Any]:
        return self._client.request("GET", f"/api/v1/templates/{_id(template_id)}")

    def update(self, template_id: str, changes: Mapping[str, Any]) -> Dict[str, Any]:
        return self._client.request("PATCH", f"/api/v1/templates/{_id(template_id)}", body=dict(changes))

    def remove(self, template_id: str) -> Dict[str, Any]:
        return self._client.request("DELETE", f"/api/v1/templates/{_id(template_id)}")


class Domains(_Resource):
    """Needs a full access key."""

    def create(self, domain: str) -> Dict[str, Any]:
        return self._client.request("POST", "/api/v1/domains", body={"domain": domain})

    def list(self) -> List[Dict[str, Any]]:
        return self._client.request("GET", "/api/v1/domains")

    def get(self, domain_id: str) -> Dict[str, Any]:
        return self._client.request("GET", f"/api/v1/domains/{_id(domain_id)}")

    def action(self, domain_id: str, action: str) -> Dict[str, Any]:
        """``submit``, ``verify``, ``enable-receiving``, ``activate``, ``suspend`` or ``resume``."""
        return self._client.request("POST", f"/api/v1/domains/{_id(domain_id)}/{_id(action)}")

    def verify(self, domain_id: str) -> Dict[str, Any]:
        return self.action(domain_id, "verify")

    def remove(self, domain_id: str) -> Dict[str, Any]:
        return self._client.request("DELETE", f"/api/v1/domains/{_id(domain_id)}")


class Webhooks(_Resource):
    """Needs a full access key."""

    def create(self, webhook: Mapping[str, Any]) -> Dict[str, Any]:
        """The answer holds the signing ``secret``, once."""
        return self._client.request("POST", "/api/v1/webhooks", body=dict(webhook))

    def list(self) -> Dict[str, Any]:
        return self._client.request("GET", "/api/v1/webhooks")

    def get(self, webhook_id: str) -> Dict[str, Any]:
        return self._client.request("GET", f"/api/v1/webhooks/{_id(webhook_id)}")

    def update(self, webhook_id: str, changes: Mapping[str, Any]) -> Dict[str, Any]:
        return self._client.request("PATCH", f"/api/v1/webhooks/{_id(webhook_id)}", body=dict(changes))

    def roll_secret(self, webhook_id: str) -> Dict[str, Any]:
        return self._client.request("POST", f"/api/v1/webhooks/{_id(webhook_id)}/secret")

    def remove(self, webhook_id: str) -> Dict[str, Any]:
        return self._client.request("DELETE", f"/api/v1/webhooks/{_id(webhook_id)}")


class EpicMail:
    """A client for one API key.

    ``api_key`` defaults to ``EPICMAIL_API_KEY``; ``base_url`` to ``EPICMAIL_BASE_URL``, then
    https://webmail.epickod.com. ``timeout`` is in seconds.
    """

    def __init__(self, api_key: Optional[str] = None, *, base_url: Optional[str] = None, timeout: float = 30.0, transport: Optional[Transport] = None):
        key = api_key or os.environ.get("EPICMAIL_API_KEY")
        if not key:
            raise ValueError("Pass an EpicMail API key, or set EPICMAIL_API_KEY.")
        self._key = key
        self._base_url = (base_url or os.environ.get("EPICMAIL_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        self._timeout = timeout
        self._transport = transport or _urllib_transport
        self.emails = Emails(self)
        self.templates = Templates(self)
        self.domains = Domains(self)
        self.webhooks = Webhooks(self)

    def request(self, method: str, path: str, *, query: Optional[Mapping[str, Any]] = None, body: Any = None, idempotency_key: Optional[str] = None) -> Any:
        """Any endpoint, for ones this version of the SDK doesn't wrap yet."""
        url = self._base_url + path
        params = {name: str(value) for name, value in (query or {}).items() if value is not None}
        if params:
            url += "?" + urllib.parse.urlencode(params)
        headers = {"Authorization": f"Bearer {self._key}", "User-Agent": f"epicmail-python/{__version__}", "Accept": "application/json"}
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode("utf-8")
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key

        try:
            status, text = self._transport(method, url, headers, data, self._timeout)
        except (socket.timeout, TimeoutError) as error:
            raise EpicMailError(0, "timeout", f"EpicMail did not answer within {self._timeout:g} seconds.") from error
        except (OSError, http.client.HTTPException) as error:
            reason = getattr(error, "reason", error)
            if isinstance(reason, (socket.timeout, TimeoutError)):
                raise EpicMailError(0, "timeout", f"EpicMail did not answer within {self._timeout:g} seconds.") from error
            raise EpicMailError(0, "network_error", f"Could not reach EpicMail: {reason}") from error

        try:
            parsed = json.loads(text) if text else None
        except ValueError:
            parsed = None  # a proxy's HTML error page
        if 200 <= status < 300:
            return parsed
        error_body = parsed if isinstance(parsed, dict) else None
        name = error_body.get("name") if error_body else None
        message = error_body.get("message") if error_body else None
        raise EpicMailError(
            status,
            name if isinstance(name, str) else "application_error",
            message if isinstance(message, str) else f"EpicMail answered {status}" + (f": {text[:200]}" if text else ""),
            error_body,
        )
