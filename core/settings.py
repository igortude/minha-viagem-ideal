"""Configurações locais (IA, voz, Ollama) salvas em data/settings.json."""

from __future__ import annotations

import json
import os
import shutil
import stat
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SETTINGS_PATH = ROOT / "data" / "settings.json"

DEFAULTS = {
    "trip_origin": "",  # viagem do painel
    "trip_destination": "",
    "trip_depart": "",  # AAAA-MM-DD
    "trip_return": "",
    "trip_adults": "",
    "trip_children": "",
    "trip_infants": "",
    "trip_ages": "",
    "trip_period": "",
    "llm_provider": "auto",  # auto | openai | ollama | none
    "openai_api_key": "",
    "openai_model": "gpt-4o-mini",
    "stt_provider": "auto",  # auto | openai | local | none
    "stt_model": "whisper-1",
    "ollama_host": "http://127.0.0.1:11434",
    "ollama_model": "",
    "auto_start_ollama": True,
    "view": "chat",
    "geoapify_key": "",
    "openweather_key": "",
    "weather_provider": "open-meteo",  # open-meteo | openweather
    "language": "pt",
    "amadeus_client_id": "",
    "amadeus_client_secret": "",
}

OPENAI_CHAT_MODELS = ["gpt-4o-mini", "gpt-4o", "gpt-4.1-mini", "gpt-4.1", "o4-mini"]
STT_MODELS = ["whisper-1", "gpt-4o-mini-transcribe", "gpt-4o-transcribe"]
WEATHER_PROVIDERS = ["open-meteo", "openweather"]
LANGUAGES = {"pt": "Português", "en": "English", "es": "Español"}


def _read() -> dict:
    if not SETTINGS_PATH.exists():
        return {}
    try:
        return json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def load() -> dict:
    data = {**DEFAULTS, **_read()}
    if not data.get("openai_api_key"):
        data["openai_api_key"] = os.environ.get("OPENAI_API_KEY", "").strip()
    if not data.get("ollama_host"):
        data["ollama_host"] = DEFAULTS["ollama_host"]
    return data


def save(patch: dict) -> dict:
    current = _read()
    for key in DEFAULTS:
        if key not in patch:
            continue
        value = patch[key]
        if key in ("openai_api_key", "geoapify_key", "openweather_key", "amadeus_client_secret"):
            value = (value or "").strip()
            # campo em branco ou mascarado significa "manter a chave atual"
            if not value or "••" in value or value == "***":
                continue
        current[key] = value

    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_PATH.write_text(json.dumps(current, indent=2, ensure_ascii=False), encoding="utf-8")
    try:
        SETTINGS_PATH.chmod(stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass
    return load()


def mask(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 8:
        return "••••"
    return f"{key[:5]}••••{key[-4:]}"


def provider(settings: dict | None = None) -> str:
    """Resolve 'auto' para o provedor realmente disponível."""
    s = settings or load()
    choice = s.get("llm_provider", "auto")
    if choice in ("openai", "ollama", "none"):
        return choice
    if s.get("openai_api_key"):
        return "openai"
    return "ollama"


def stt_provider(settings: dict | None = None, ollama_ok: bool = False) -> str:
    s = settings or load()
    choice = s.get("stt_provider", "auto")
    if choice == "openai":
        return "openai" if s.get("openai_api_key") else "none"
    if choice == "local":
        return "local" if shutil.which("whisper") else "none"
    if choice == "none":
        return "none"
    if s.get("openai_api_key"):
        return "openai"
    if shutil.which("whisper"):
        return "local"
    return "none"


def local_stt_available() -> bool:
    return bool(shutil.which("whisper"))


def public(settings: dict | None = None) -> dict:
    s = settings or load()
    key = s.get("openai_api_key", "")
    ollama_model = s.get("ollama_model", "")
    if not ollama_model and provider(s) == "ollama":
        try:
            from . import ollama as ollama_mod

            ollama_model = ollama_mod.pick_model(s.get("ollama_host")) or ""
        except Exception:
            ollama_model = ""
    return {
        "llm_provider": s.get("llm_provider", "auto"),
        "openai_model": s.get("openai_model", DEFAULTS["openai_model"]),
        "openai_api_key_set": bool(key),
        "openai_api_key_hint": mask(key),
        "openai_api_key_from_env": bool(os.environ.get("OPENAI_API_KEY")) and not _read().get("openai_api_key"),
        "stt_provider": s.get("stt_provider", "auto"),
        "stt_model": s.get("stt_model", DEFAULTS["stt_model"]),
        "ollama_host": s.get("ollama_host", DEFAULTS["ollama_host"]),
        "ollama_model": ollama_model,
        "ollama_model_auto": not s.get("ollama_model") and bool(ollama_model),
        "auto_start_ollama": bool(s.get("auto_start_ollama", True)),
        "view": s.get("view", "chat"),
        "language": s.get("language", "pt"),
        "geoapify_key_set": bool(s.get("geoapify_key")),
        "geoapify_key_hint": mask(s.get("geoapify_key", "")),
        "openweather_key_set": bool(s.get("openweather_key")),
        "openweather_key_hint": mask(s.get("openweather_key", "")),
        "amadeus_client_id": s.get("amadeus_client_id", ""),
        "amadeus_client_secret_set": bool(s.get("amadeus_client_secret")),
        "amadeus_client_secret_hint": mask(s.get("amadeus_client_secret", "")),
        "weather_provider": s.get("weather_provider", "open-meteo"),
        "options": {
            "openai_models": OPENAI_CHAT_MODELS,
            "stt_models": STT_MODELS,
            "weather_providers": WEATHER_PROVIDERS,
            "languages": LANGUAGES,
        },
        "local_stt_available": local_stt_available(),
        "resolved_llm": provider(s),
        "resolved_stt": stt_provider(s),
    }
