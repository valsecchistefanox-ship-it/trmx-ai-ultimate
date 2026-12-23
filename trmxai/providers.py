"""Provider catalog and encrypted local credential storage when crypto support exists."""

from __future__ import annotations

import base64
import datetime as dt
import ipaddress
import json
import os
import secrets
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from .config import ensure_home


PROVIDERS = (
    ("openai", "OpenAI", "openai-compatible", "https://api.openai.com/v1"),
    ("anthropic", "Anthropic", "anthropic", "https://api.anthropic.com/v1"),
    ("gemini", "Google Gemini", "google", "https://generativelanguage.googleapis.com/v1beta"),
    ("openrouter", "OpenRouter", "openai-compatible", "https://openrouter.ai/api/v1"),
    ("deepseek", "DeepSeek", "openai-compatible", "https://api.deepseek.com/v1"),
    ("mistral", "Mistral", "openai-compatible", "https://api.mistral.ai/v1"),
    ("groq", "Groq", "openai-compatible", "https://api.groq.com/openai/v1"),
    ("together", "Together AI", "openai-compatible", "https://api.together.xyz/v1"),
    ("fireworks", "Fireworks AI", "openai-compatible", "https://api.fireworks.ai/inference/v1"),
    ("cerebras", "Cerebras", "openai-compatible", "https://api.cerebras.ai/v1"),
    ("nvidia", "NVIDIA", "openai-compatible", "https://integrate.api.nvidia.com/v1"),
    ("huggingface", "Hugging Face Inference", "openai-compatible", "https://router.huggingface.co/v1"),
    ("ollama", "Ollama", "local", "http://127.0.0.1:11434"),
    ("custom-openai", "Custom OpenAI-compatible", "openai-compatible", ""),
    ("custom-anthropic", "Custom Anthropic-compatible", "anthropic", ""),
)

PROVIDER_DATA = {
    item[0]: {"id": item[0], "name": item[1], "protocol": item[2], "default_endpoint": item[3]}
    for item in PROVIDERS
}


def list_providers() -> list[dict[str, str]]:
    return [dict(item) for item in PROVIDER_DATA.values()]


def _validate_endpoint(endpoint: str) -> str:
    parsed = urllib.parse.urlsplit(endpoint)
    if parsed.scheme not in {"https", "http"} or not parsed.hostname:
        raise ValueError("Endpoint must be an absolute HTTPS URL (HTTP is allowed only for localhost).")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("Endpoint URL cannot contain credentials, query strings, or fragments.")
    if parsed.scheme == "http" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
        try:
            is_loopback = ipaddress.ip_address(parsed.hostname).is_loopback
        except ValueError:
            is_loopback = False
        if not is_loopback:
            raise ValueError("Non-loopback HTTP endpoints are blocked; use HTTPS.")
    return endpoint.rstrip("/")


def set_endpoint(provider: str, endpoint: str) -> None:
    if provider not in PROVIDER_DATA:
        raise ValueError(f"Unknown provider: {provider}")
    validated = _validate_endpoint(endpoint)
    from .config import load_config, save_config

    config = load_config()
    custom = {item["id"]: item for item in config["providers"]}
    custom.setdefault(provider, {"id": provider})["endpoint"] = validated
    config["providers"] = list(custom.values())
    save_config(config)


def endpoint_for(provider: str) -> str:
    if provider not in PROVIDER_DATA:
        raise ValueError(f"Unknown provider: {provider}")
    from .config import load_config

    custom = {item["id"]: item for item in load_config()["providers"]}
    endpoint = custom.get(provider, {}).get("endpoint") or PROVIDER_DATA[provider]["default_endpoint"]
    if not endpoint:
        raise ValueError(f"Configure an endpoint for {provider} before connecting.")
    return _validate_endpoint(endpoint)


NODE_CRYPTO = """
const crypto = require('node:crypto');
let input = '';
process.stdin.setEncoding('utf8');
process.stdin.on('data', chunk => input += chunk);
process.stdin.on('end', () => {
  const data = JSON.parse(input);
  const key = Buffer.from(data.key, 'base64');
  const nonce = Buffer.from(data.nonce, 'base64');
  const aad = Buffer.from(data.aad, 'base64');
  if (data.op === 'encrypt') {
    const cipher = crypto.createCipheriv('aes-256-gcm', key, nonce);
    cipher.setAAD(aad);
    const body = Buffer.concat([cipher.update(Buffer.from(data.value, 'utf8')), cipher.final()]);
    process.stdout.write(Buffer.concat([body, cipher.getAuthTag()]).toString('base64'));
  } else {
    const body = Buffer.from(data.body, 'base64');
    const decipher = crypto.createDecipheriv('aes-256-gcm', key, nonce);
    decipher.setAAD(aad);
    decipher.setAuthTag(body.subarray(body.length - 16));
    process.stdout.write(Buffer.concat([decipher.update(body.subarray(0, -16)), decipher.final()]).toString('utf8'));
  }
});
"""


def _python_aesgcm():
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError:
        return None
    return AESGCM


def _node_crypto(payload: dict[str, str]) -> str:
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Secure API-key storage requires Python cryptography or Node.js; no plaintext fallback is used.")
    try:
        result = subprocess.run(
            [node, "-e", NODE_CRYPTO],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
            env={"PATH": os.environ.get("PATH", ""), "HOME": os.environ.get("HOME", "")},
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"Encrypted credential operation failed: {exc}") from exc
    if result.returncode:
        raise RuntimeError("Encrypted credential operation failed.")
    return result.stdout


def _encrypt(key: bytes, nonce: bytes, value: str, aad: bytes) -> bytes:
    aesgcm = _python_aesgcm()
    if aesgcm:
        return aesgcm(key).encrypt(nonce, value.encode(), aad)
    encoded = _node_crypto({
        "op": "encrypt",
        "key": base64.b64encode(key).decode(),
        "nonce": base64.b64encode(nonce).decode(),
        "aad": base64.b64encode(aad).decode(),
        "value": value,
    })
    return base64.b64decode(encoded)


def _decrypt(key: bytes, nonce: bytes, encrypted: bytes, aad: bytes) -> str:
    aesgcm = _python_aesgcm()
    if aesgcm:
        return aesgcm(key).decrypt(nonce, encrypted, aad).decode()
    return _node_crypto({
        "op": "decrypt",
        "key": base64.b64encode(key).decode(),
        "nonce": base64.b64encode(nonce).decode(),
        "aad": base64.b64encode(aad).decode(),
        "body": base64.b64encode(encrypted).decode(),
    })


def _key_path() -> Path:
    return ensure_home() / "credentials.key"


def _vault_path() -> Path:
    return ensure_home() / "credentials.enc"


def _get_key() -> bytes:
    path = _key_path()
    if not path.exists():
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(secrets.token_bytes(32))
        return path.read_bytes()
    if path.stat().st_mode & 0o077:
        raise PermissionError(f"Credential key permissions are too broad: {path}")
    key = path.read_bytes()
    if len(key) != 32:
        raise RuntimeError("Credential key file is invalid.")
    return key


def store_key(provider: str, credential: str) -> None:
    if not any(provider == item[0] for item in PROVIDERS):
        raise ValueError(f"Unknown provider: {provider}")
    if not credential.strip():
        raise ValueError("API key cannot be empty.")
    key = _get_key()
    path = _vault_path()
    entries: dict[str, str] = {}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            for name, encoded in data.items():
                raw = base64.b64decode(encoded)
                entries[name] = _decrypt(key, raw[:12], raw[12:], name.encode())
        except Exception as exc:
            raise RuntimeError("Credential vault could not be decrypted; existing data was not changed.") from exc
    entries[provider] = credential
    serialized = {}
    for name, value in entries.items():
        fresh_nonce = secrets.token_bytes(12)
        serialized[name] = base64.b64encode(
            fresh_nonce + _encrypt(key, fresh_nonce, value, name.encode())
        ).decode()
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(serialized, sort_keys=True), encoding="utf-8")
    temporary.chmod(0o600)
    os.replace(temporary, path)
    path.chmod(0o600)


def has_key(provider: str) -> bool:
    path = _vault_path()
    if not path.exists():
        return False
    try:
        return provider in json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False


def read_key(provider: str) -> str:
    key = _get_key()
    data: dict[str, Any] = json.loads(_vault_path().read_text(encoding="utf-8"))
    raw = base64.b64decode(data[provider])
    return _decrypt(key, raw[:12], raw[12:], provider.encode())


def remove_key(provider: str) -> bool:
    path = _vault_path()
    if not path.exists():
        return False
    data = json.loads(path.read_text(encoding="utf-8"))
    removed = data.pop(provider, None) is not None
    if removed:
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
        temporary.chmod(0o600)
        os.replace(temporary, path)
    return removed


class _SameOriginRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old = urllib.parse.urlsplit(req.full_url)
        new = urllib.parse.urlsplit(newurl)
        if (old.scheme, old.hostname, old.port) != (new.scheme, new.hostname, new.port):
            raise urllib.error.HTTPError(newurl, code, "Cross-origin redirect refused", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _request(
    provider: str,
    path: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    timeout: int = 20,
) -> dict[str, Any]:
    if provider not in PROVIDER_DATA:
        raise ValueError(f"Unknown provider: {provider}")
    base = endpoint_for(provider)
    if not path.startswith("/") or ".." in path.split("/"):
        raise ValueError("Invalid provider API path.")
    protocol = PROVIDER_DATA[provider]["protocol"]
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if provider != "ollama":
        if not has_key(provider):
            raise ValueError(f"No API key configured for {provider}.")
        credential = read_key(provider)
        if protocol == "anthropic":
            headers.update({"x-api-key": credential, "anthropic-version": "2023-06-01"})
        elif protocol == "google":
            headers["x-goog-api-key"] = credential
        else:
            headers["Authorization"] = f"Bearer {credential}"
    encoded = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(base + path, data=encoded, headers=headers, method=method)
    opener = urllib.request.build_opener(_SameOriginRedirectHandler())
    try:
        with opener.open(request, timeout=max(1, min(timeout, 60))) as response:
            raw = response.read(1_000_001)
            if len(raw) > 1_000_000:
                raise RuntimeError("Provider response exceeded the 1 MB safety limit.")
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Provider returned HTTP {exc.code}; response body was suppressed.") from None
    except urllib.error.URLError as exc:
        reason = exc.reason.__class__.__name__ if exc.reason else "connection failure"
        raise RuntimeError(f"Provider connection failed ({reason}); credentials and response body were suppressed.") from None
    try:
        result = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise RuntimeError("Provider returned invalid JSON.") from None
    if not isinstance(result, dict):
        raise RuntimeError("Provider response was not a JSON object.")
    return result


def discover_models(provider: str, *, timeout: int = 20) -> list[dict[str, str]]:
    protocol = PROVIDER_DATA.get(provider, {}).get("protocol")
    if protocol is None:
        raise ValueError(f"Unknown provider: {provider}")
    if protocol == "google":
        result = _request(provider, "/models?pageSize=100", timeout=timeout)
        items = result.get("models", [])
        return [
            {"id": item["name"].removeprefix("models/"), "name": item.get("displayName", item["name"]), "provider": provider}
            for item in items
            if isinstance(item, dict) and isinstance(item.get("name"), str)
        ]
    if provider == "ollama":
        result = _request(provider, "/api/tags", timeout=timeout)
        items = result.get("models", [])
        return [
            {"id": item["name"], "name": item.get("name", ""), "provider": provider}
            for item in items
            if isinstance(item, dict) and isinstance(item.get("name"), str)
        ]
    result = _request(provider, "/models", timeout=timeout)
    items = result.get("data", [])
    return [
        {"id": item["id"], "name": item.get("name", item["id"]), "provider": provider}
        for item in items
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    ]


def test_connection(provider: str, *, timeout: int = 20) -> dict[str, Any]:
    models = discover_models(provider, timeout=timeout)
    return {"provider": provider, "connected": True, "models_discovered": len(models)}


def chat(
    provider: str,
    model: str,
    prompt: str,
    *,
    timeout: int = 60,
) -> dict[str, Any]:
    if not model.strip() or not prompt.strip():
        raise ValueError("Model and prompt are required.")
    protocol = PROVIDER_DATA.get(provider, {}).get("protocol")
    if protocol is None:
        raise ValueError(f"Unknown provider: {provider}")
    if protocol in {"openai-compatible", "huggingface"}:
        result = _request(
            provider,
            "/chat/completions",
            method="POST",
            payload={"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": 512},
            timeout=timeout,
        )
        text = result.get("choices", [{}])[0].get("message", {}).get("content", "")
        usage = result.get("usage", {})
        input_tokens, output_tokens = usage.get("prompt_tokens"), usage.get("completion_tokens")
    elif protocol == "anthropic":
        result = _request(
            provider,
            "/messages",
            method="POST",
            payload={"model": model, "max_tokens": 512, "messages": [{"role": "user", "content": prompt}]},
            timeout=timeout,
        )
        content = result.get("content", [])
        text = "\n".join(item.get("text", "") for item in content if isinstance(item, dict))
        usage = result.get("usage", {})
        input_tokens, output_tokens = usage.get("input_tokens"), usage.get("output_tokens")
    elif protocol == "google":
        model_path = urllib.parse.quote(model.removeprefix("models/"), safe="-_.")
        result = _request(
            provider,
            f"/models/{model_path}:generateContent",
            method="POST",
            payload={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"maxOutputTokens": 512}},
            timeout=timeout,
        )
        candidates = result.get("candidates", [])
        text = "\n".join(
            part.get("text", "")
            for part in (candidates[0].get("content", {}).get("parts", []) if candidates else [])
            if isinstance(part, dict)
        )
        usage = result.get("usageMetadata", {})
        input_tokens, output_tokens = usage.get("promptTokenCount"), usage.get("candidatesTokenCount")
    elif provider == "ollama":
        result = _request(
            provider,
            "/api/chat",
            method="POST",
            payload={"model": model, "messages": [{"role": "user", "content": prompt}], "stream": False},
            timeout=timeout,
        )
        text = result.get("message", {}).get("content", "")
        input_tokens, output_tokens = result.get("prompt_eval_count"), result.get("eval_count")
    else:
        raise ValueError(f"Chat is not implemented for provider: {provider}")
    if not isinstance(text, str) or not text:
        raise RuntimeError("Provider response did not contain text.")
    return {
        "text": text,
        "input_tokens": input_tokens if isinstance(input_tokens, int) else None,
        "output_tokens": output_tokens if isinstance(output_tokens, int) else None,
        "provider": provider,
        "model": model,
    }
