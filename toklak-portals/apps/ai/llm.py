"""Minimal OpenAI Chat Completions client (function calling) over HTTPS.

* The key never leaves the server; nothing is sent until OPENAI_API_KEY is set.
* OPENAI_MODEL picks the model (default below); change it without code edits.
* Only data the signed-in user is already allowed to see is ever sent, because
  the model can only read through permission-checked tools (see tools.py).
"""
import os

import requests

from apps.core.integrations import is_configured

API = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
DEFAULT_MODEL = "gpt-4o-mini"


class LLMError(Exception):
    pass


def enabled():
    return is_configured("openai")


def model_name():
    return os.environ.get("OPENAI_MODEL", "").strip() or DEFAULT_MODEL


VISION_DEFAULT = "gpt-4o"  # much better than gpt-4o-mini at handwriting and ticked boxes


def vision_model_name():
    return os.environ.get("OPENAI_VISION_MODEL", "").strip() or VISION_DEFAULT


def chat(messages, tools=None, model=None, timeout=60, json_mode=False):
    """Returns {"message": {...}, "usage": {...}, "model": str}."""
    if not enabled():
        raise LLMError("Omega isn't configured on this platform yet.")
    body = {"model": model or model_name(), "messages": messages, "temperature": 0.2}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "auto"
    try:
        r = requests.post(f"{API}/chat/completions", timeout=timeout, json=body,
                          headers={"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"})
        data = r.json()
    except (requests.RequestException, ValueError) as exc:
        raise LLMError("Omega couldn't reach its AI service. Please try again.") from exc
    if r.status_code >= 300 or "choices" not in data:
        msg = (data.get("error") or {}).get("message") if isinstance(data, dict) else None
        raise LLMError(f"The AI service refused the request{': ' + msg[:160] if msg else ''}.")
    return {"message": data["choices"][0]["message"], "usage": data.get("usage") or {},
            "model": data.get("model", body["model"])}
