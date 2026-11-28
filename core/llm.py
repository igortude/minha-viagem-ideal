"""Clientes de LLM (OpenAI e Ollama) e transcrição de áudio."""

from __future__ import annotations

import json
import mimetypes
import os
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
import uuid
from pathlib import Path

USER_AGENT = "MinhaViagemIdeal/1.0"
OPENAI_BASE = "https://api.openai.com/v1"
REASONING_PREFIXES = ("o1", "o3", "o4", "gpt-5")


class LLMError(RuntimeError):
    pass


def _request(url: str, data: bytes, headers: dict, timeout: float) -> dict:
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("User-Agent", USER_AGENT)
    for key, value in headers.items():
        req.add_header(key, value)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            payload = json.loads(exc.read().decode("utf-8"))
            detail = payload.get("error", {}).get("message") or payload.get("error") or ""
        except Exception:
            pass
        raise LLMError(f"HTTP {exc.code}: {detail}".strip()) from exc
    except urllib.error.URLError as exc:
        raise LLMError(f"Sem conexão com {url.split('/')[2]}: {exc.reason}") from exc
    except TimeoutError as exc:
        raise LLMError("A IA demorou demais para responder.") from exc


# --------------------------------------------------------------------------
# OpenAI
# --------------------------------------------------------------------------
def openai_chat(
    settings: dict,
    messages: list[dict],
    json_mode: bool = False,
    temperature: float = 0.2,
    max_tokens: int = 700,
) -> str:
    key = settings.get("openai_api_key")
    if not key:
        raise LLMError("Nenhuma chave da OpenAI configurada.")
    model = settings.get("openai_model") or "gpt-4o-mini"

    body: dict = {"model": model, "messages": messages}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    if model.startswith(REASONING_PREFIXES):
        body["max_completion_tokens"] = max_tokens
    else:
        body["temperature"] = temperature
        body["max_tokens"] = max_tokens

    payload = _request(
        f"{OPENAI_BASE}/chat/completions",
        json.dumps(body).encode("utf-8"),
        {"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        timeout=90,
    )
    try:
        return payload["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError) as exc:
        raise LLMError("Resposta inesperada da OpenAI.") from exc


def openai_ping(settings: dict) -> dict:
    key = settings.get("openai_api_key")
    if not key:
        return {"ok": False, "message": "Informe a chave da OpenAI."}
    req = urllib.request.Request(f"{OPENAI_BASE}/models", method="GET")
    req.add_header("Authorization", f"Bearer {key}")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        names = [m.get("id") for m in data.get("data", [])]
        return {"ok": True, "message": f"Chave válida · {len(names)} modelos disponíveis."}
    except urllib.error.HTTPError as exc:
        return {"ok": False, "message": f"Chave recusada (HTTP {exc.code})."}
    except Exception as exc:
        return {"ok": False, "message": f"Falha ao conectar: {exc}"}


# --------------------------------------------------------------------------
# Ollama
# --------------------------------------------------------------------------
def ollama_chat(
    settings: dict,
    messages: list[dict],
    json_mode: bool = False,
    temperature: float = 0.2,
    max_tokens: int = 700,
) -> str:
    from . import ollama as ollama_mod

    host = (settings.get("ollama_host") or "http://127.0.0.1:11434").rstrip("/")
    preferred = settings.get("ollama_model")
    candidates: list[str] = []
    if preferred:
        candidates.append(preferred)
    auto = ollama_mod.pick_model(host)
    if auto and auto not in candidates:
        candidates.append(auto)
    if not candidates:
        raise LLMError("Nenhum modelo no Ollama. Baixe um com 'ollama pull qwen3:4b'.")

    last_error: Exception | None = None
    for model in candidates[:3]:
        body: dict = {
            "model": model,
            "messages": messages,
            "stream": False,
            "think": False,
            "options": {"temperature": temperature, "num_predict": max_tokens},
        }
        if json_mode:
            body["format"] = "json"

        try:
            payload = _request(
                f"{host}/api/chat",
                json.dumps(body).encode("utf-8"),
                {"Content-Type": "application/json"},
                timeout=240,
            )
        except LLMError as exc:
            if "think" not in str(exc).lower():
                raise
            body.pop("think", None)
            payload = _request(
                f"{host}/api/chat",
                json.dumps(body).encode("utf-8"),
                {"Content-Type": "application/json"},
                timeout=240,
            )
        content = (payload.get("message", {}).get("content") or "").strip()
        if content:
            return content
        last_error = LLMError(
            f"O modelo local \"{model}\" não devolveu texto. Tente outro modelo nas configurações."
        )
    raise last_error or LLMError("O modelo local não retornou texto.")


# --------------------------------------------------------------------------
# Chat com o provedor escolhido
# --------------------------------------------------------------------------
def chat(settings: dict, messages: list[dict], provider: str, json_mode: bool = False) -> str:
    if provider == "openai":
        return openai_chat(settings, messages, json_mode=json_mode)
    if provider == "ollama":
        return ollama_chat(settings, messages, json_mode=json_mode)
    raise LLMError("IA não configurada. Abra as configurações e escolha OpenAI ou Ollama.")


# --------------------------------------------------------------------------
# Transcrição de áudio (Whisper)
# --------------------------------------------------------------------------
def _multipart(fields: dict, file_field: str, filename: str, content: bytes, content_type: str):
    boundary = "----meuspasseios" + uuid.uuid4().hex
    chunks: list[bytes] = []
    for name, value in fields.items():
        chunks.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode()
        )
    chunks.append(
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"{file_field}\"; filename=\"{filename}\"\r\n"
        f"Content-Type: {content_type}\r\n\r\n".encode()
    )
    chunks.append(content)
    chunks.append(f"\r\n--{boundary}--\r\n".encode())
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def transcribe_openai(settings: dict, audio: bytes, filename: str, content_type: str) -> str:
    key = settings.get("openai_api_key")
    if not key:
        raise LLMError("Transcrição precisa de uma chave da OpenAI.")
    model = settings.get("stt_model") or "whisper-1"
    content_type = content_type or mimetypes.guess_type(filename)[0] or "audio/webm"

    body, ctype = _multipart(
        {"model": model, "language": "pt", "response_format": "json"},
        "file",
        filename,
        audio,
        content_type,
    )
    payload = _request(
        f"{OPENAI_BASE}/audio/transcriptions",
        body,
        {"Authorization": f"Bearer {key}", "Content-Type": ctype},
        timeout=180,
    )
    text = (payload.get("text") or "").strip()
    if not text:
        raise LLMError("O áudio não gerou texto. Tente falar mais perto do microfone.")
    return text


def transcribe_local(audio: bytes, filename: str) -> str:
    """Usa o CLI local do Whisper (openai-whisper)."""
    binary = shutil.which("whisper")
    if not binary:
        raise LLMError("Whisper local não encontrado.")

    suffix = Path(filename).suffix or ".webm"
    with tempfile.TemporaryDirectory(prefix="meuspasseios-whisper-") as tmp:
        audio_path = Path(tmp) / f"audio{suffix}"
        audio_path.write_bytes(audio)
        cmd = [
            binary,
            str(audio_path),
            "--model", os.environ.get("LOCAL_WHISPER_MODEL", "base"),
            "--language", "pt",
            "--task", "transcribe",
            "--output_format", "txt",
            "--output_dir", tmp,
            "--fp16", "False",
            "--verbose", "False",
        ]
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        except subprocess.TimeoutExpired as exc:
            raise LLMError("A transcrição local demorou demais.") from exc
        if result.returncode != 0:
            raise LLMError(f"Whisper local falhou: {result.stderr.strip()[:200]}")

        txt = Path(tmp) / "audio.txt"
        if not txt.exists():
            candidates = list(Path(tmp).glob("*.txt"))
            if not candidates:
                raise LLMError("Whisper local não gerou texto.")
            txt = candidates[0]
        text = txt.read_text(encoding="utf-8").strip()
        if not text:
            raise LLMError("O áudio não gerou texto.")
        return text


def transcribe(settings: dict, provider: str, audio: bytes, filename: str, content_type: str) -> str:
    if provider == "openai":
        return transcribe_openai(settings, audio, filename, content_type)
    if provider == "local":
        return transcribe_local(audio, filename)
    raise LLMError(
        "Transcrição não configurada. Adicione uma chave da OpenAI ou instale o Whisper local."
    )


def chat_auto(settings: dict, messages: list[dict], json_mode: bool = False) -> tuple[str, str]:
    """Usa o provedor resolvido; se a OpenAI falhar no modo automático, tenta o Ollama."""
    from . import ollama as ollama_mod
    from . import settings as settings_store

    provider = settings_store.provider(settings)
    try:
        return chat(settings, messages, provider, json_mode=json_mode), provider
    except LLMError:
        auto = settings.get("llm_provider", "auto") == "auto"
        if provider == "openai" and auto and ollama_mod.is_running(settings.get("ollama_host")):
            return chat(settings, messages, "ollama", json_mode=json_mode), "ollama"
        raise
