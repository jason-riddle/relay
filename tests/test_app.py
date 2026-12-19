import http.client
import os
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest import mock

from relay import app

ENV = {
    "RELAY_TOKEN_CI": "tok-ci", "RELAY_ALLOW_CI": "ntfy,pover",
    "RELAY_TOKEN_MON": "tok-mon", "RELAY_ALLOW_MON": "ntfy",
    "RELAY_TARGET_NTFY": "ntfy://t", "RELAY_TARGET_POVER": "pover://u@a",
    "RELAY_TARGET_SNS": "sns://x",
}


class T(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(os.environ, ENV)
        p.start()
        self.addCleanup(p.stop)
        self.calls = []
        self.fail = set()

        def sender(urls, title, text):
            self.calls.append((urls, title, text))
            return urls not in self.fail
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), app.make_handler(sender))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.shutdown)

    def post(self, path, token="tok-ci", body=b"hi", ctype="text/plain"):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port)
        h = {"Content-Type": ctype}
        if token:
            h["Authorization"] = f"Bearer {token}"
        c.request("POST", path, body, h)
        r = c.getresponse()
        return r.status, r.read().decode()

    def test_health(self):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port)
        c.request("GET", "/healthz")
        self.assertEqual(c.getresponse().status, 200)

    def test_single_and_fanout(self):
        self.assertEqual(self.post("/r/apprise/ntfy")[0], 202)
        self.assertEqual(self.post("/r/apprise/ntfy,pover")[0], 202)
        self.assertEqual(len(self.calls), 3)

    def test_json_title_body(self):
        self.post("/r/apprise/ntfy", body=b'{"title":"T","body":"B"}',
                  ctype="application/json")
        self.assertEqual(self.calls[0][1:], ("T", "B"))

    def test_auth_failures_identical(self):
        for path, tok in [("/r/apprise/ntfy", "bad"), ("/r/apprise/ntfy", None),
                          ("/r/apprise/sns", "tok-ci"),      # not allowed
                          ("/r/apprise/nope", "tok-ci"),     # unknown
                          ("/r/apprise/pover", "tok-mon"),   # other's target
                          ("/r/apprise/ntfy,sns", "tok-ci")]:
            self.assertEqual(self.post(path, tok), (401, "unauthorized"))
        self.assertEqual(self.calls, [])

    def test_no_allowlist_means_nothing(self):
        with mock.patch.dict(os.environ, {"RELAY_TOKEN_NEW": "tok-new"}):
            self.assertEqual(self.post("/r/apprise/ntfy", "tok-new")[0], 401)

    def test_partial_and_total_failure(self):
        self.fail = {"pover://u@a"}
        self.assertEqual(self.post("/r/apprise/ntfy,pover")[0], 207)
        self.fail = {"ntfy://t", "pover://u@a"}
        self.assertEqual(self.post("/r/apprise/ntfy,pover")[0], 502)

    def test_allowed_but_unconfigured(self):
        with mock.patch.dict(os.environ, {"RELAY_ALLOW_CI": "ntfy,ghost"}):
            code, body = self.post("/r/apprise/ghost")
        self.assertEqual(code, 502)

    def test_old_paths_gone(self):
        self.assertEqual(self.post("/r/notify")[0], 404)
        self.assertEqual(self.post("/r/http/x")[0], 404)


if __name__ == "__main__":
    unittest.main()
