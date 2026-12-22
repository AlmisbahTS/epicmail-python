import hashlib
import hmac
import json
import unittest

from epicmail import WebhookVerificationError, verify_webhook

SECRET = "whsec_test"
NOW = 1_800_000_000
BODY = json.dumps({"id": "evt_1", "type": "email.delivered", "data": {"id": "e1", "subject": "Grüße"}}, ensure_ascii=False)


def sign(body, timestamp=NOW, secret=SECRET):
    """The server's signatureHeader (epickod-mail lib/mail-webhooks.ts), copied so a format change fails here."""
    raw = body.encode() if isinstance(body, str) else body
    return f"t={timestamp},v1={hmac.new(secret.encode(), f'{timestamp}.'.encode() + raw, hashlib.sha256).hexdigest()}"


class VerifyWebhook(unittest.TestCase):
    def test_a_signed_event_is_returned_parsed_from_text_or_bytes(self):
        self.assertEqual(verify_webhook(BODY, sign(BODY), SECRET, now=NOW)["type"], "email.delivered")
        self.assertEqual(verify_webhook(BODY.encode(), sign(BODY, NOW - 299), SECRET, now=NOW)["id"], "evt_1")

    def test_anything_else_is_refused(self):
        for body, signature, secret, why in [
            (BODY, sign(BODY, secret="whsec_other"), SECRET, "does not match"),
            (BODY.replace("e1", "e2"), sign(BODY), SECRET, "does not match"),
            (b"\xff\xfe", sign(BODY), SECRET, "does not match"),
            (BODY, sign(BODY, NOW - 301), SECRET, "too old"),
            (BODY, sign(BODY, NOW + 301), SECRET, "too old"),
            (BODY, "t=abc,v1=00", SECRET, "malformed"),
            (BODY, None, SECRET, "no EpicMail-Signature"),
            (BODY, sign(BODY), "", "signing secret"),
        ]:
            with self.subTest(why=why), self.assertRaisesRegex(WebhookVerificationError, why):
                verify_webhook(body, signature, secret, now=NOW)


if __name__ == "__main__":
    unittest.main()
