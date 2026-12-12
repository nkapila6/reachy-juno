# Quiet web search via ddgs, with a few ideas borrowed from mcpsurfr.
import json
import logging
import re

from ddgs import DDGS

log = logging.getLogger(__name__)

# tried in order until one answers; brave is left out because its links come back relative
BACKENDS = ["google", "yahoo", "mojeek", "duckduckgo"]
MAX_CHARS = 4000  # keep tool results small so Haiku stays fast

SCHEMAS = [
    {"type": "function", "function": {
        "name": "search",
        "description": "Quiet web search the audience doesn't see. Returns titles, links and short snippets.",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string"},
        }, "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "read_url",
        "description": "Read one web page you already have the link for. Pass a query to get only the relevant parts.",
        "parameters": {"type": "object", "properties": {
            "url": {"type": "string"},
            "query": {"type": "string"},
        }, "required": ["url"]}}},
]


def search(query: str) -> str:
    for backend in BACKENDS:
        try:
            results = DDGS().text(query, backend=backend, max_results=5)
        except Exception as e:  # ddgs raises when an engine blocks us or finds nothing
            log.info("search via %s failed: %s", backend, e)
            continue
        hits = [{"title": r["title"], "url": r["href"], "snippet": r["body"]}
                for r in results if r.get("href", "").startswith("http")]
        if hits:
            return json.dumps(hits)[:MAX_CHARS]
    return json.dumps({"error": "search engines aren't answering right now"})


def read_url(url: str, query: str = "") -> str:
    try:
        text = DDGS().extract(url)["content"]
    except Exception as e:
        return json.dumps({"error": str(e)})
    if query:
        text = _best_paragraphs(text, query)
    return text[:MAX_CHARS]


def _best_paragraphs(text: str, query: str, keep: int = 6) -> str:
    # mcpsurfr ranks passages with an embedder; shared words are close enough here
    words = set(re.findall(r"\w+", query.lower()))
    paras = [p.strip() for p in text.split("\n\n") if len(p.strip()) > 40]
    ranked = sorted(paras, key=lambda p: -len(words & set(re.findall(r"\w+", p.lower()))))
    top = set(ranked[:keep])
    return "\n\n".join(p for p in paras if p in top)  # back in page order so it reads naturally


TOOLS = {"search": search, "read_url": read_url}
