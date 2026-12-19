"""relay: tiny authenticated notification relay.

POST /r/apprise/<target>[,<target>...] with `Authorization: Bearer <token>`.

Config is all env vars (nothing secret is committed):
  RELAY_TARGET_<NAME>  Apprise URL(s) for target <name>, comma separated
  RELAY_TOKEN_<CLIENT> bearer token for client <client>
  RELAY_ALLOW_<CLIENT> comma list of targets that client may use
Unknown target, disallowed target and bad token all return the same 401.
"""
import hmac
import json
import logging
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

log = logging.getLogger("relay")
MAX_BODY = int(os.environ.get("RELAY_MAX_BODY", 1_000_000))
NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")


def client_for(auth):
    """Return the client name whose token matches the Authorization header."""
    found = None
    for key, token in os.environ.items():  # no early exit: constant-ish time
        if key.startswith("RELAY_TOKEN_") and token and hmac.compare_digest(
                auth.encode(), f"Bearer {token}".encode()):
            found = key[len("RELAY_TOKEN_"):]
    return found


def allowed_targets(client):
    raw = os.environ.get(f"RELAY_ALLOW_{client}", "")
    return {t.strip().lower() for t in raw.split(",") if t.strip()}


def parse_message(body, content_type):
    title, text = "", body.decode("utf-8", "replace")
    if "json" in content_type:
        try:
            d = json.loads(text)
            if isinstance(d, dict) and ("body" in d or "title" in d):
                title, text = str(d.get("title", "")), str(d.get("body", ""))
        except ValueError:
            pass
    return title, text or "(empty)"


def notify(urls, title, text):
    import apprise  # lazy: keeps cold start and tests light
    ap = apprise.Apprise()
    for u in urls.split(","):
        if u.strip():
            ap.add(u.strip())
    return bool(len(ap)) and bool(ap.notify(body=text, title=title))


def make_handler(sender=notify):
    class H(BaseHTTPRequestHandler):
        server_version = "relay"

        def log_message(self, fmt, *a):  # never log headers/bodies/URLs
            log.info("%s %s", self.address_string(), fmt % a)

        def _send(self, code, msg=""):
            data = msg.encode()
            self.send_response(code)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == "/healthz":
                return self._send(200, "ok")
            self._send(404, "not found")

        def do_POST(self):
            parts = self.path.split("?")[0].strip("/").split("/")
            if len(parts) != 3 or parts[0] != "r" or parts[1] != "apprise":
                return self._send(404, "not found")
            targets = [t for t in parts[2].lower().split(",") if t]
            client = client_for(self.headers.get("Authorization", ""))
            if (not client or not targets
                    or not all(NAME.match(t) for t in targets)
                    or not set(targets) <= allowed_targets(client)):
                return self._send(401, "unauthorized")
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                return self._send(413, "too large")
            title, text = parse_message(
                self.rfile.read(n),
                self.headers.get("Content-Type", "application/octet-stream"))
            results = {}
            for t in dict.fromkeys(targets):  # dedupe, keep order
                urls = os.environ.get(f"RELAY_TARGET_{t.upper()}", "")
                try:
                    results[t] = bool(urls) and sender(urls, title, text)
                except Exception as e:  # do not leak URL in message
                    log.warning("send failed target=%s: %s", t, type(e).__name__)
                    results[t] = False
            body = "\n".join(f"{t}: {'ok' if ok else 'failed'}"
                             for t, ok in results.items())
            if all(results.values()):
                self._send(202, body)
            elif any(results.values()):
                self._send(207, body)
            else:
                self._send(502, body)

    return H


def main():
    logging.basicConfig(level=os.environ.get("RELAY_LOG_LEVEL", "INFO"),
                        format="level=%(levelname)s msg=%(message)s")
    port = int(os.environ.get("PORT", 10000))
    targets = sorted(k[13:].lower() for k in os.environ
                     if k.startswith("RELAY_TARGET_"))
    log.info("targets=%s port=%d", ",".join(targets), port)
    ThreadingHTTPServer(("0.0.0.0", port), make_handler()).serve_forever()


if __name__ == "__main__":
    main()
