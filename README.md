# relay

Small authenticated webhook relay for Render's free tier (relay.jasonriddle.com).

`POST /r/<route>` with `Authorization: Bearer <token>`. Routes live in `routes.json`;
tokens and destination URLs are env vars (never committed).

- `http`: forwards the raw body to `url_env`.
- `apprise`: sends a notification to the Apprise URL(s) in `url_env` (comma separated).
  JSON bodies with `title`/`body` map to the notification; anything else is sent as text.

Free tier: sleeps after 15 idle minutes (~1 min wake), no disk, restarts anytime.
Callers must retry on timeout/5xx. Delivery is best effort, with no queue.

Test: `python3 -m unittest discover -s tests -t .`
