import json
import os
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from epicmail import EpicMail, EpicMailError


def client(status=200, body=None, seen=None):
    """A client whose transport records the request and answers with status and body."""
    def transport(method, url, headers, data, timeout):
        if seen is not None:
            seen.append((method, url, headers, json.loads(data) if data else None))
        return status, body if isinstance(body, str) else json.dumps(body if body is not None else {})
    return EpicMail("ek_test", base_url="https://mail.example.test/", transport=transport)


class Requests(unittest.TestCase):
    def test_send_converts_datetime_and_bytes_without_changing_the_input(self):
        seen = []
        email = {
            "from": "App <noreply@example.test>", "to": "ada@example.test", "subject": "Hi", "text": "Hello", "unsubscribe": True,
            "scheduled_at": datetime(2026, 12, 24, 14, 0, tzinfo=timezone(timedelta(hours=5))),
            "attachments": [{"filename": "a.txt", "content": b"hello"}, {"filename": "b.txt", "content": "aGk="}],
        }
        self.assertEqual(client(body={"id": "abc"}, seen=seen).emails.send(email, idempotency_key="order-1"), {"id": "abc"})
        method, url, headers, body = seen[0]
        self.assertEqual((method, url), ("POST", "https://mail.example.test/api/v1/emails"))
        self.assertEqual((headers["Authorization"], headers["Idempotency-Key"]), ("Bearer ek_test", "order-1"))
        self.assertEqual(body["scheduled_at"], "2026-12-24T09:00:00Z")
        self.assertEqual([file["content"] for file in body["attachments"]], ["aGVsbG8=", "aGk="])
        self.assertIs(body["unsubscribe"], True)
        self.assertEqual(email["attachments"][0]["content"], b"hello")

    def test_every_method_hits_its_documented_route(self):
        seen = []
        mail = client(seen=seen)
        mail.emails.batch([{"to": "a@example.test"}], idempotency_key="b1")
        mail.emails.list(limit=50)
        mail.emails.get("a/b")
        mail.emails.reschedule("e1", datetime(2026, 12, 25))
        mail.emails.cancel("e1")
        for resource, path in ((mail.templates, "templates"), (mail.webhooks, "webhooks")):
            resource.create({"name": "x"}); resource.list(); resource.get("1"); resource.update("1", {"name": "y"}); resource.remove("1")
        mail.webhooks.roll_secret("1")
        mail.domains.create("x.test"); mail.domains.list(); mail.domains.get("1"); mail.domains.verify("1"); mail.domains.remove("1")
        base = "https://mail.example.test/api/v1"
        crud = lambda path: [f"POST {path}", f"GET {path}", f"GET {path}/1", f"PATCH {path}/1", f"DELETE {path}/1"]
        self.assertEqual([f"{method} {url[len(base):]}" for method, url, _, _ in seen], [
            "POST /emails/batch", "GET /emails?limit=50", "GET /emails/a%2Fb", "PATCH /emails/e1", "POST /emails/e1/cancel",
            *crud("/templates"), *crud("/webhooks"), "POST /webhooks/1/secret",
            "POST /domains", "GET /domains", "GET /domains/1", "POST /domains/1/verify", "DELETE /domains/1",
        ])
        self.assertEqual(seen[3][3], {"scheduled_at": "2026-12-25T00:00:00Z"})  # naive means UTC

    def test_api_errors_carry_name_status_and_body(self):
        body = {"statusCode": 400, "name": "validation_error", "message": "[2]: bad", "failed_index": 2, "data": [{"id": "x"}]}
        with self.assertRaises(EpicMailError) as caught:
            client(400, body).emails.batch([])
        self.assertEqual((caught.exception.status_code, caught.exception.code, str(caught.exception), caught.exception.body), (400, "validation_error", "[2]: bad", body))

    def test_key_and_base_url_come_from_the_environment(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(ValueError, "EPICMAIL_API_KEY"):
                EpicMail()
        seen = []
        with mock.patch.dict(os.environ, {"EPICMAIL_API_KEY": "ek_env", "EPICMAIL_BASE_URL": "https://self.example.test"}):
            EpicMail(transport=lambda method, url, headers, data, timeout: (seen.append((url, headers["Authorization"])), (200, "{}"))[1]).templates.list()
        self.assertEqual(seen, [("https://self.example.test/api/v1/templates", "Bearer ek_env")])


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.answer(200, json.dumps({"got": json.loads(body), "key": self.headers["Authorization"]}))

    def do_GET(self):
        self.server.paths.append(self.path)
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/elsewhere")
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif self.path == "/slow":
            time.sleep(0.5)
        elif self.path == "/cut":
            self.answer(200, "{}", length=100)
        else:
            self.answer(502, "<html>Bad gateway</html>")

    def answer(self, status, text, length=None):
        self.send_response(status)
        self.send_header("Content-Length", str(length or len(text)))
        self.end_headers()
        self.wfile.write(text.encode())

    def log_message(self, *args):
        pass


class RealHttp(unittest.TestCase):
    """The default transport, against a local server."""

    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.paths = []
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.mail = EpicMail("ek_test", base_url=f"http://127.0.0.1:{self.server.server_port}", timeout=0.2)

    def fails(self, path, status, code):
        with self.assertRaises(EpicMailError) as caught:
            self.mail.request("GET", path)
        self.assertEqual((caught.exception.status_code, caught.exception.code), (status, code))
        return str(caught.exception)

    def test_post_reaches_the_server(self):
        self.assertEqual(self.mail.request("POST", "/", body={"subject": "Grüße"}), {"got": {"subject": "Grüße"}, "key": "Bearer ek_test"})

    def test_failures_are_all_epicmail_errors(self):
        self.assertIn("Bad gateway", self.fails("/html", 502, "application_error"))
        self.fails("/slow", 0, "timeout")
        self.fails("/cut", 0, "network_error")

    def test_a_redirect_is_an_error_and_never_followed_with_the_key(self):
        self.fails("/redirect", 302, "application_error")
        self.assertEqual(self.server.paths, ["/redirect"])

    def test_an_unreachable_server_is_a_network_error(self):
        self.mail = EpicMail("ek_test", base_url="http://127.0.0.1:1")
        self.fails("/", 0, "network_error")


if __name__ == "__main__":
    unittest.main()
