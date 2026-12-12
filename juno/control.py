# Phone remote: a tiny page served from the laptop to shush, mute and type lines for Juno.
import hmac
import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from juno import config

log = logging.getLogger(__name__)

PAGE = r"""<!doctype html>
<html><head>
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Juno</title>
<style>
  body { font: 16px system-ui; margin: 0; padding: 12px; background: #111; color: #eee; }
  button { width: 100%; padding: 18px; margin: 6px 0; font-size: 20px; border: 0; border-radius: 10px; }
  #shush { background: #d33; color: #fff; }
  #mute { background: #444; color: #fff; }
  #mute.on { background: #e90; color: #000; }
  form { display: flex; gap: 6px; }
  input { flex: 1; padding: 14px; font-size: 16px; border: 0; border-radius: 10px; }
  form button { width: auto; margin: 0; }
  #status { opacity: .7; margin: 8px 0; }
  #feed div { padding: 6px 0; border-bottom: 1px solid #333; }
  .juno { color: #7cf; } .mute { color: #e90; }
</style>
</head><body>
<button id="shush">Shush</button>
<button id="mute">Mic on</button>
<form id="say"><input id="text" placeholder="Make Juno say..." autocomplete="off"><button>Say</button></form>
<div id="status">connecting...</div>
<div id="feed"></div>
<script>
const $ = id => document.getElementById(id);
const key = new URLSearchParams(location.search).get("key") || "";
const call = (path, body) => fetch(path, {
  method: body ? "POST" : "GET",
  headers: {"X-Key": key, "Content-Type": "application/json"},
  body: body && JSON.stringify(body),
});
let muted = false;

$("shush").onclick = () => call("/shush", {});
$("mute").onclick = () => call("/mute", {on: !muted}).then(poll);
$("say").onsubmit = e => {
  e.preventDefault();
  if ($("text").value.trim()) call("/say", {text: $("text").value});
  $("text").value = "";
};

async function poll() {
  try {
    const r = await call("/state");
    if (!r.ok) { $("status").textContent = r.status === 403 ? "wrong key" : "error " + r.status; return; }
    const s = await r.json();
    muted = s.muted;
    $("mute").textContent = muted ? "Mic muted (tap to unmute)" : "Mic on (tap to mute)";
    $("mute").className = muted ? "on" : "";
    $("status").textContent = muted ? "muted" : s.busy ? "Juno is busy" : "listening";
    // newest first; textContent so a weird transcript can never inject HTML
    $("feed").replaceChildren(...s.feed.slice().reverse().map(([kind, text]) => {
      const d = document.createElement("div");
      d.className = kind;
      d.textContent = kind + ": " + text;
      return d;
    }));
  } catch { $("status").textContent = "can't reach the laptop"; }
}
poll();
setInterval(poll, 1000);
</script>
</body></html>"""


def serve(agent):
    """Starts the page on a background thread and returns the server."""

    class Handler(BaseHTTPRequestHandler):
        def _authorized(self):
            if not config.CONTROL_KEY:
                return True
            key = self.headers.get("X-Key", "")
            return hmac.compare_digest(key, config.CONTROL_KEY)

        def _send(self, code, body, ctype="application/json"):
            data = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            path = urlparse(self.path).path
            if path == "/":
                return self._send(200, PAGE, "text/html; charset=utf-8")  # the page holds no secrets
            if not self._authorized():
                return self._send(403, '{"error": "bad key"}')
            if path == "/state":
                state = {"busy": agent.busy, "muted": agent.muted, "feed": list(agent.feed)}
                return self._send(200, json.dumps(state))
            self._send(404, "{}")

        def do_POST(self):
            if not self._authorized():
                return self._send(403, '{"error": "bad key"}')
            path = urlparse(self.path).path
            length = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                return self._send(400, '{"error": "bad json"}')
            text = str(body.get("text", "")).strip()[:500]
            if path == "/shush":
                agent.shush()
            elif path == "/mute":
                agent.mute(bool(body.get("on")))
            elif path == "/say" and text:
                agent.say(text)
            else:
                return self._send(404, "{}")
            self._send(200, '{"ok": true}')

        def log_message(self, *args):
            pass  # the page polls every second, keep the console readable

    server = ThreadingHTTPServer(("0.0.0.0", config.CONTROL_PORT), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    if not config.CONTROL_KEY:
        log.warning("JUNO_CONTROL_KEY not set: anyone on this wifi can drive Juno")
    log.info("control page on port %d", config.CONTROL_PORT)
    return server
