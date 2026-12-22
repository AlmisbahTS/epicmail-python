# epicmail

The Python client for the [EpicMail Sending API](https://webmail.epickod.com/docs/api). It has no dependencies and needs Python 3.9 or newer.

```bash
pip install epicmail
```

## Send an email

```python
from epicmail import EpicMail

epicmail = EpicMail()  # reads EPICMAIL_API_KEY

sent = epicmail.emails.send({
    "from": "My App <noreply@yourdomain.com>",
    "to": "ada@example.com",
    "subject": "Reset your password",
    "html": '<p>Click <a href="https://myapp.example/reset">here</a> to reset it.</p>',
}, idempotency_key="reset-8812")

print(sent["id"])
```

Create an API key in the EpicMail admin console under **API keys**. You can also pass it: `EpicMail("ek_...")`.

If you run your own EpicMail installation, pass `base_url="https://mail.yourcompany.com"` or set `EPICMAIL_BASE_URL`. Otherwise requests go to `https://webmail.epickod.com`.

Emails are plain dictionaries whose fields match the [API reference](https://webmail.epickod.com/docs/api). Answers are the API's JSON as dictionaries. The SDK adds two shortcuts: `scheduled_at` accepts a `datetime` (one without a time zone is taken as UTC), and attachment `content` accepts `bytes`.

## Methods

| Resource | Methods |
|---|---|
| `epicmail.emails` | `send(email, idempotency_key=)`, `batch(emails, idempotency_key=)`, `get(id)`, `list(limit=, after=)`, `reschedule(id, when)`, `cancel(id)` |
| `epicmail.templates` | `create(template)`, `list()`, `get(id)`, `update(id, changes)`, `remove(id)` |
| `epicmail.domains` | `create(domain)`, `list()`, `get(id)`, `action(id, action)`, `verify(id)`, `remove(id)` |
| `epicmail.webhooks` | `create(webhook)`, `list()`, `get(id)`, `update(id, changes)`, `roll_secret(id)`, `remove(id)` |

Domains and webhooks need a full access key. `epicmail.request(method, path, query=, body=, idempotency_key=)` calls any other endpoint.

## Verify webhook events

Pass the raw request body. A body that was parsed and serialised again won't match the signature.

```python
from epicmail import WebhookVerificationError, verify_webhook

@app.post("/epicmail-events")  # Flask
def epicmail_events():
    try:
        event = verify_webhook(request.get_data(), request.headers.get("EpicMail-Signature"), os.environ["EPICMAIL_WEBHOOK_SECRET"])
    except WebhookVerificationError:
        return "", 400
    if event["type"] == "email.bounced":
        mark_bounced(event["data"])
    return "", 200
```

Events signed more than five minutes ago are refused. Change the window with `tolerance_seconds=`.

## Errors

A failed request raises `EpicMailError`:

| Attribute | Meaning |
|---|---|
| `status_code` | The HTTP status, or `0` when EpicMail could not be reached or did not answer in time |
| `code` | The API's error name, such as `validation_error`, or `network_error` and `timeout` |
| `message` | What went wrong |
| `body` | The full error answer. A failed batch includes `failed_index` and the `data` already queued |

The timeout is 30 seconds; change it with `EpicMail(timeout=10)`. The SDK does not retry on its own. Send an `idempotency_key` and you can retry safely.

## Development

```bash
PYTHONPATH=src python3 -m unittest discover -s tests
```
