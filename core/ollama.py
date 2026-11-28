"""Controle do Ollama local: status, modelos e inicialização."""

from __future__ import annotations

import json
import shutil
import subprocess
import time
import urllib.error
import urllib.request

DEFAULT_HOST = "http://127.0.0.1:11434"


def _base(host: str | None) -> str:
    return (host or DEFAULT_HOST).rstrip("/")


def installed() -> bool:
    return bool(shutil.which("ollama"))


def tags(host: str | None = None, timeout: float = 2.0) -> list[dict] | None:
    """Lista modelos. Retorna None se o servidor não estiver acessível."""
    try:
        with urllib.request.urlopen(f"{_base(host)}/api/tags", timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None
    models = []
    for item in payload.get("models", []):
        models.append(
            {
                "name": item.get("name") or item.get("model"),
                "size_gb": round((item.get("size") or 0) / 1e9, 1),
                "modified": item.get("modified_at"),
            }
        )
    models.sort(key=lambda m: m["name"] or "")
    return models


def is_running(host: str | None = None) -> bool:
    return tags(host, timeout=1.2) is not None


def pick_model(host: str | None = None) -> str | None:
    """Escolhe um modelo padrão: o menor disponível (mais rápido de carregar)."""
    models = tags(host) or []
    if not models:
        return None
    ordered = sorted(models, key=lambda m: (m.get("size_gb") or 99, m.get("name") or ""))
    return ordered[0].get("name")


def start(host: str | None = None, wait_seconds: float = 20.0) -> dict:
    """Sobe `ollama serve` em segundo plano (se necessário)."""
    models = tags(host, timeout=1.2)
    if models is not None:
        return {"ok": True, "running": True, "started": False, "models": models,
                "message": "Ollama já estava em execução."}

    if not installed():
        return {
            "ok": False,
            "running": False,
            "started": False,
            "models": [],
            "message": "Ollama não está instalado. Instale em https://ollama.com/download",
        }

    try:
        subprocess.Popen(
            ["ollama", "serve"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except Exception as exc:
        return {"ok": False, "running": False, "started": False, "models": [],
                "message": f"Não foi possível iniciar o Ollama: {exc}"}

    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        models = tags(host, timeout=1.0)
        if models is not None:
            return {"ok": True, "running": True, "started": True, "models": models,
                    "message": "Ollama iniciado."}
        time.sleep(0.6)

    return {
        "ok": False,
        "running": False,
        "started": True,
        "models": [],
        "message": "O Ollama demorou para responder. Rode 'ollama serve' no terminal e tente de novo.",
    }


def status(host: str | None = None) -> dict:
    models = tags(host, timeout=1.5)
    return {
        "installed": installed(),
        "running": models is not None,
        "host": _base(host),
        "models": models or [],
    }
