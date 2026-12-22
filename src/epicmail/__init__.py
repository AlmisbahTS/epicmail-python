"""Python client for the EpicMail Sending API."""
from ._client import EpicMail, EpicMailError, __version__
from .webhooks import WebhookVerificationError, verify_webhook

__all__ = ["EpicMail", "EpicMailError", "WebhookVerificationError", "verify_webhook", "__version__"]
