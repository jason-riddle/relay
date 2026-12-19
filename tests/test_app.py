import os, threading, urllib.request, urllib.error, unittest
from http.server import ThreadingHTTPServer
from relay.app import make_handler

ROUTES = {"a": {"type": "http", "token_env": "T_A", "url_env": "U_A"}}
sent = []

def fake(url, body, ct):
    sent.append((url, body, ct)); return True

class T(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        os.environ.update(T_A="tok", U_A="http://dest/x")
        c.s = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(ROUTES, {"http": fake}))
        c.p = c.s.server_address[1]
        threading.Thread(target=c.s.serve_forever, daemon=True).start()
    @classmethod
    def tearDownClass(c): c.s.shutdown()
    def post(self, path, tok=None, body=b"hi"):
        r = urllib.request.Request(f"http://127.0.0.1:{self.p}{path}", data=body, method="POST",
                                   headers={"Content-Type": "text/plain", **({"Authorization": f"Bearer {tok}"} if tok else {})})
        try: return urllib.request.urlopen(r).status
        except urllib.error.HTTPError as e: return e.code
    def test_ok(self):
        sent.clear(); self.assertEqual(self.post("/r/a", "tok"), 202)
        self.assertEqual(sent, [("http://dest/x", b"hi", "text/plain")])
    def test_bad_token(self): self.assertEqual(self.post("/r/a", "no"), 401)
    def test_no_token(self): self.assertEqual(self.post("/r/a"), 401)
    def test_unknown_route(self): self.assertEqual(self.post("/r/zz", "tok"), 401)
    def test_health(self):
        self.assertEqual(urllib.request.urlopen(f"http://127.0.0.1:{self.p}/healthz").status, 200)

if __name__ == "__main__": unittest.main()
