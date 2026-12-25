"""
llm.py - a small Gemini client using only Python's standard library.

The key is read from the GEMINI_API_KEY environment variable, or from a .env
file in the project folder (one line: GEMINI_API_KEY=your-key). Never commit
.env to GitHub; it's in .gitignore.

Check which model names your key can use:
    python -m src.llm --list-models
"""

import json
import os
import sys
import urllib.error
import urllib.request

from src.common import ROOT

API = "https://generativelanguage.googleapis.com/v1beta"


class LLMError(Exception):
    """The model call failed (network, quota, bad model name...)."""


def _read_env_text(path):
    """Read a .env file however Windows saved it: UTF-8, UTF-8 with a BOM (Notepad),
    or UTF-16 (PowerShell's `>`)."""
    raw = path.read_bytes()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", "replace")
    return raw.decode("utf-8-sig", "replace")


def api_key(env_name="GEMINI_API_KEY"):
    if os.environ.get(env_name, "").strip():
        return os.environ[env_name].strip()
    env_file = ROOT / ".env"
    if env_file.exists():
        for line in _read_env_text(env_file).splitlines():
            line = line.strip()
            if line.startswith("export "):
                line = line[len("export "):].strip()
            name, sep, value = line.partition("=")
            if sep and name.strip() == env_name:
                value = value.strip().strip('"').strip("'").strip()
                if value:
                    return value
    if (ROOT / ".env.txt").exists():
        raise LLMError("Found .env.txt instead of .env (Notepad added .txt). Rename it to .env: "
                       "in File Explorer turn on View > File name extensions, then rename.")
    raise LLMError(f"No {env_name} found. Add it to a .env file in the project folder.")


def _request(url, key, body=None, timeout=40):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if body is not None else "GET",
                                 headers={"Content-Type": "application/json", "x-goog-api-key": key})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        raise LLMError(f"HTTP {e.code}: {detail}") from e
    except (urllib.error.URLError, OSError) as e:  # includes timeouts and dropped connections
        raise LLMError(f"Network problem: {e}") from e
    except ValueError as e:  # the reply wasn't JSON
        raise LLMError(f"Reply was not JSON: {e}") from e


def generate_json(model, system_text, user_text, key, timeout=40):
    """Ask the model for a JSON answer. Returns (text, input_tokens, output_tokens)."""
    body = {
        "systemInstruction": {"parts": [{"text": system_text}]},
        "contents": [{"role": "user", "parts": [{"text": user_text}]}],
        "generationConfig": {"responseMimeType": "application/json"},
    }
    data = _request(f"{API}/models/{model}:generateContent", key, body, timeout)
    try:
        parts = data["candidates"][0]["content"]["parts"]
    except (KeyError, IndexError) as e:
        raise LLMError(f"Unexpected reply shape: {str(data)[:300]}") from e
    text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
    usage = data.get("usageMetadata", {})
    return text, usage.get("promptTokenCount", 0), usage.get("candidatesTokenCount", 0)


def list_models(key):
    data = _request(f"{API}/models?pageSize=200", key)
    return [m["name"].replace("models/", "") for m in data.get("models", [])
            if "generateContent" in m.get("supportedGenerationMethods", [])]


if __name__ == "__main__":
    if "--list-models" in sys.argv:
        for name in list_models(api_key()):
            print(name)
    else:
        print(__doc__)
