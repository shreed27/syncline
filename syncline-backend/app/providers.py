"""AI providers a workspace can connect. Any key and any model: the known ones only save people typing a URL.

`format` is the wire format: "anthropic" (Messages API) or "openai" (chat completions, which nearly every other
provider speaks). "custom" takes any https base URL in either format.
"""
import re
from dataclasses import dataclass, field

import httpx
from fastapi import HTTPException

from . import netsafe
from .webdocs import _safe_host, urlparse


@dataclass(frozen=True)
class Conn:
    """Where one workspace's AI calls go. The key stays out of repr so it can't end up in a log."""
    provider: str
    label: str
    model: str
    format: str
    base_url: str | None
    key: str = field(repr=False)


# id: (label, format, base URL). None means the Anthropic SDK's own default.
PROVIDERS: dict[str, tuple[str, str, str | None]] = {
    "anthropic": ("Anthropic", "anthropic", None),
    "openai": ("OpenAI", "openai", "https://api.openai.com/v1"),
    "google": ("Google Gemini", "openai", "https://generativelanguage.googleapis.com/v1beta/openai"),
    "groq": ("Groq", "openai", "https://api.groq.com/openai/v1"),
    "openrouter": ("OpenRouter", "openai", "https://openrouter.ai/api/v1"),
    "mistral": ("Mistral", "openai", "https://api.mistral.ai/v1"),
    "deepseek": ("DeepSeek", "openai", "https://api.deepseek.com/v1"),
    "xai": ("xAI", "openai", "https://api.x.ai/v1"),
    "together": ("Together AI", "openai", "https://api.together.xyz/v1"),
    "fireworks": ("Fireworks", "openai", "https://api.fireworks.ai/inference/v1"),
}
# Listed by providers next to chat models, but can't review text.
NOT_CHAT = re.compile(r"embed|whisper|tts|speech|dall-e|image|imagen|moderation|transcri|rerank|guard|audio|realtime|sora|veo|ocr", re.I)


def check_custom_url(url: str) -> str:
    """Custom URLs come from users: https only, and never a private or local address."""
    url = (url or "").strip().rstrip("/")
    u = urlparse(url)
    if u.scheme != "https" or not u.hostname or u.username or u.query or u.fragment:
        raise HTTPException(400, "The API URL should look like https://api.example.com/v1")
    try:
        _safe_host(u.hostname)
    except HTTPException:
        raise HTTPException(400, f"Syncline can't reach {u.hostname}. Use a public https address.")
    return re.sub(r"/(chat/completions|messages)$", "", url)


def connection(data: dict) -> Conn:
    """A Conn from what the user entered (or what's stored). Raises HTTPException with a plain message."""
    pid = str(data.get("provider") or "").strip()
    key, model = str(data.get("key") or "").strip(), str(data.get("model") or "").strip()[:200]
    if not key or len(key) > 1000 or not key.isascii() or any(c.isspace() for c in key):
        raise HTTPException(400, "Enter your API key.")
    if pid == "custom":
        fmt = "anthropic" if data.get("format") == "anthropic" else "openai"
        base = check_custom_url(str(data.get("baseUrl") or ""))
        if fmt == "anthropic":
            base = base.removesuffix("/v1")  # the SDK adds /v1 itself
        return Conn("custom", urlparse(base).hostname or "your AI service", model, fmt, base, key)
    if pid not in PROVIDERS:
        raise HTTPException(400, "Pick an AI provider.")
    label, fmt, base = PROVIDERS[pid]
    return Conn(pid, label, model, fmt, base, key)


def list_models(c: Conn) -> list[str]:
    """Model ids this key can use. Empty when the service has no model list (the user types the name instead)."""
    base = c.base_url or "https://api.anthropic.com"
    if c.format == "anthropic":
        url, headers = f"{base}/v1/models", {"x-api-key": c.key, "anthropic-version": "2023-06-01"}
        params = {"limit": "1000"}
    else:
        url, headers, params = f"{base}/models", {"Authorization": f"Bearer {c.key}"}, None
    try:
        r = (netsafe.client() if c.provider == "custom" else httpx).get(url, headers=headers, params=params, timeout=30)
    except httpx.HTTPError:
        raise HTTPException(400, f"Couldn't reach {c.label}. Try again.")
    # Google answers 400 for a bad key.
    if r.status_code in (401, 403) or (r.status_code == 400 and c.provider == "google"):
        raise HTTPException(400, f"{c.label} didn't accept that key.")
    if r.status_code >= 400:
        return []
    try:
        data = r.json()
    except ValueError:
        return []
    rows = data.get("data") or data.get("models") or [] if isinstance(data, dict) else data  # Together returns a bare list
    ids = [str(m.get("id") or "").removeprefix("models/") for m in rows if isinstance(m, dict)]
    return sorted({i for i in ids if i and not NOT_CHAT.search(i)}, key=str.lower)[:1000]
