"""relay: tiny authenticated webhook relay.

POST /r/<route> with `Authorization: Bearer <token>`.
Routes come from routes.json; secrets (tokens, destination URLs) come from env vars.
Route types:
  http     forward the raw body to the URL in `url_env`
  apprise  send a notification to the Apprise URL(s) in `url_env`
"""
import hmac
import json
import logging
import os
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

log = logging.getLogger("relay")
MAX_BODY = int(os.environ.get("RELAY_MAX_BODY", 1_000_000))
TIMEOUT = float(os.environ.get("RELAY_TIMEOUT", 15))


def load_routes(path):
    with open(path) as f:
        routes = json.load(f)
    for name, r in routes.items():
        if r.get("type") not in ("http", "apprise"):
            raise ValueError(f"route {name}: bad type")
        for k in ("token_env", "url_env"):
            if not r.get(k):
                raise ValueError(f"route {name}: missing {k}")
    return routes


def forward_http(url, body, content_type):
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": content_type})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return resp.status < 400


def forward_apprise(urls, body, content_type):
    import apprise  # lazy: keeps cold start and tests light
    ap = apprise.Apprise()
    for u in urls.split(","):
        if u.strip():
            ap.add(u.strip())
    title, text = "", body.decode("utf-8", "replace")
    if "json" in content_type:
        try:
            d = json.loads(text)
            if isinstance(d, dict) and ("body" in d or "title" in d):
                title, text = str(d.get("title", "")), str(d.get("body", ""))
        except ValueError:
            pass
    return bool(len(ap)) and ap.notify(body=text or "(empty)", title=title)


def make_handler(routes, senders=None):
    senders = senders or {"http": forward_http, "apprise": forward_apprise}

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
            if not self.path.startswith("/r/"):
                return self._send(404, "not found")
            route = routes.get(self.path[3:].split("?")[0])
            auth = self.headers.get("Authorization", "")
            token = os.environ.get(route["token_env"], "") if route else ""
            # same response for unknown route and bad token
            if not route or not token or not hmac.compare_digest(
                    auth.encode(), f"Bearer {token}".encode()):
                return self._send(401, "unauthorized")
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                return self._send(413, "too large")
            body = self.rfile.read(n)
            url = os.environ.get(route["url_env"], "")
            if not url:
                return self._send(500, "route not configured")
            ctype = self.headers.get("Content-Type", "application/octet-stream")
            try:
                ok = senders[route["type"]](url, body, ctype)
            except Exception as e:  # do not leak URL in message
                log.warning("send failed: %s", type(e).__name__)
                ok = False
            self._send(202 if ok else 502, "accepted" if ok else "delivery failed")

    return H


def main():
    logging.basicConfig(level=os.environ.get("RELAY_LOG_LEVEL", "INFO"),
                        format="level=%(levelname)s msg=%(message)s")
    routes = load_routes(os.environ.get("RELAY_ROUTES", "routes.json"))
    port = int(os.environ.get("PORT", 10000))
    log.info("routes=%s port=%d", ",".join(routes), port)
    ThreadingHTTPServer(("0.0.0.0", port), make_handler(routes)).serve_forever()


if __name__ == "__main__":
    main()
