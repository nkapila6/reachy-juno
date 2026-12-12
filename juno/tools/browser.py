# Visible browser for the audience, driven through PinchTab's HTTP API.
# Client adapted from reachy-11labs-agent/pinchtab_tools.py.
import logging
import time
from urllib.parse import quote_plus

import requests

from juno import config

log = logging.getLogger(__name__)

MAX_CHARS = 8000  # snapshots carry the element refs, so allow more than search does

_http = requests.Session()
_instance = None  # id of the visible Chrome the audience sees
_tab = None       # reuse one tab instead of opening a new one per call


def connect():
    """Find the visible Chrome. Call once at startup."""
    global _instance
    if config.PINCHTAB_TOKEN:
        _http.headers["Authorization"] = f"Bearer {config.PINCHTAB_TOKEN}"
    for _ in range(15):  # pinchtab may still be starting
        try:
            r = _http.get(f"{config.PINCHTAB_URL}/instances", timeout=5)
            if r.status_code == 401:
                log.error("pinchtab rejected the token; check PINCHTAB_TOKEN")
                return
            for inst in r.json():
                if inst.get("headless") is False and inst.get("status") == "running":
                    _instance = inst["id"]
                    return
        except requests.RequestException as e:
            log.info("waiting for pinchtab: %s", e)
        time.sleep(1)
    log.error("no visible pinchtab browser found; tool calls will go to a hidden one")


def _call(method, path, **kw):
    headers = {"X-Instance-Id": _instance} if _instance else {}
    r = _http.request(method, config.PINCHTAB_URL + path, headers=headers, timeout=30, **kw)
    if not r.ok:  # pinchtab's message ("browser did not open a new tab") beats a bare 500
        raise RuntimeError(f"pinchtab {r.status_code}: {r.text[:300]}")
    return r


def _snapshot():
    return _call("GET", "/snapshot", params={"filter": "interactive", "tabId": _tab}).text[:MAX_CHARS]


def _act(**body):
    body["tabId"] = _tab
    _call("POST", "/action", json={k: v for k, v in body.items() if v is not None})
    return _snapshot()  # show the model what changed


def open_page(url: str) -> str:
    global _tab
    body = {"url": url, "tabId": _tab} if _tab else {"url": url}
    _tab = _call("POST", "/navigate", json=body).json().get("tabId", _tab)
    return _snapshot()


def browser_search(query: str) -> str:
    open_page("https://www.google.com/search?q=" + quote_plus(query))
    return page_text()


def page_text() -> str:
    return _call("GET", "/text", params={"tabId": _tab}).text[:MAX_CHARS]


def look() -> str:
    return _snapshot()


def click(ref: str) -> str:
    return _act(kind="click", ref=ref)


def fill(ref: str, text: str) -> str:
    return _act(kind="fill", ref=ref, text=text)


def press_key(key: str) -> str:
    return _act(kind="press", key=key)


def _fn(name, desc, **props):
    # small helper so each schema fits on a few lines; every listed arg is required
    return {"type": "function", "function": {
        "name": name, "description": desc,
        "parameters": {"type": "object",
                       "properties": {k: {"type": "string", "description": v} for k, v in props.items()},
                       "required": list(props)}}}


SCHEMAS = [
    _fn("browser_search", "Google something in the browser the audience sees. Returns the results page text.",
        query="what to search for"),
    _fn("open_page", "Open a URL in the visible browser. Returns the page's clickable elements with refs like e12.",
        url="full URL"),
    _fn("look", "See the current page's clickable elements and their refs again."),
    _fn("page_text", "Read the text of the current page."),
    _fn("click", "Click an element on the current page.", ref="element ref from the page, like e12"),
    _fn("fill", "Type into a field on the current page.", ref="element ref, like e12", text="what to type"),
    _fn("press_key", "Press a key on the current page.", key="key name, like Enter or Tab"),
]

TOOLS = {"browser_search": browser_search, "open_page": open_page, "look": look,
         "page_text": page_text, "click": click, "fill": fill, "press_key": press_key}
