"""Phone push notifications for UniMate (Web Push).

The first time the app starts, it makes two key files in this folder:
  vapid_private.pem   (secret, do not share or upload to GitHub)
  vapid_public.txt    (the browser needs this one)
"""
import base64
import json
import os

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
KEY_DIR = os.environ.get("UNIMATE_KEY_DIR", BASE_DIR)
PRIVATE_FILE = os.path.join(KEY_DIR, "vapid_private.pem")
PUBLIC_FILE = os.path.join(KEY_DIR, "vapid_public.txt")
CONTACT = "mailto:unimate.project@example.com"


def is_available():
    """True when the pywebpush library is installed."""
    try:
        import pywebpush  # noqa: F401
        return True
    except ImportError:
        return False


def public_key():
    """Returns the public key text for the browser. Makes the keys if missing."""
    if not (os.path.exists(PRIVATE_FILE) and os.path.exists(PUBLIC_FILE)):
        from cryptography.hazmat.primitives import serialization
        from py_vapid import Vapid

        vapid = Vapid()
        vapid.generate_keys()
        vapid.save_key(PRIVATE_FILE)
        raw = vapid.public_key.public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        )
        with open(PUBLIC_FILE, "w") as f:
            f.write(base64.urlsafe_b64encode(raw).rstrip(b"=").decode())
    with open(PUBLIC_FILE) as f:
        return f.read().strip()


def _do_send(info, payload):
    """Sends one push. Returns 'ok', 'dead' (subscription is gone) or 'error'."""
    from pywebpush import WebPushException, webpush

    try:
        webpush(
            subscription_info=info,
            data=payload,
            vapid_private_key=PRIVATE_FILE,
            vapid_claims={"sub": CONTACT},
            timeout=10,
        )
        return "ok"
    except WebPushException as error:
        status = getattr(getattr(error, "response", None), "status_code", None)
        print("Push failed:", error)
        return "dead" if status in (404, 410) else "error"
    except Exception as error:
        print("Push failed:", error)
        return "error"


def send_all(subscriptions, title, body, url="/notifications"):
    """subscriptions: list of dicts with id, endpoint, p256dh, auth.
    Returns the list of ids that are dead and should be deleted."""
    if not subscriptions or not is_available():
        return []
    public_key()  # makes sure the key files exist
    payload = json.dumps({"title": title, "body": body, "url": url})
    dead = []
    for sub in subscriptions:
        info = {"endpoint": sub["endpoint"], "keys": {"p256dh": sub["p256dh"], "auth": sub["auth"]}}
        if _do_send(info, payload) == "dead":
            dead.append(sub["id"])
    return dead
