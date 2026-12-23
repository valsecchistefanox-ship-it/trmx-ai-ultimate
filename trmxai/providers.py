"""Provider catalog and encrypted local credential storage when crypto support exists."""

from __future__ import annotations

import base64
import json
import os
import secrets
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .config import ensure_home


PROVIDERS = (
    ("openai", "OpenAI", "openai-compatible"),
    ("anthropic", "Anthropic", "anthropic"),
    ("gemini", "Google Gemini", "google"),
    ("openrouter", "OpenRouter", "openai-compatible"),
    ("deepseek", "DeepSeek", "openai-compatible"),
    ("mistral", "Mistral", "openai-compatible"),
    ("groq", "Groq", "openai-compatible"),
    ("together", "Together AI", "openai-compatible"),
    ("fireworks", "Fireworks AI", "openai-compatible"),
    ("cerebras", "Cerebras", "openai-compatible"),
    ("nvidia", "NVIDIA", "openai-compatible"),
    ("huggingface", "Hugging Face Inference", "huggingface"),
    ("ollama", "Ollama", "local"),
    ("custom-openai", "Custom OpenAI-compatible", "openai-compatible"),
    ("custom-anthropic", "Custom Anthropic-compatible", "anthropic"),
)


def list_providers() -> list[dict[str, str]]:
    return [{"id": item[0], "name": item[1], "protocol": item[2]} for item in PROVIDERS]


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
    nonce = secrets.token_bytes(12)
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
