"""Rotas e tempos reais de deslocamento via OSRM (gratuito, sem chave)."""

from __future__ import annotations

import json
import urllib.parse

from . import places, storage

OSRM = "https://router.project-osrm.org/route/v1"
TTL = 60 * 60 * 24 * 30
PROFILES = {"walk": "foot", "foot": "foot", "car": "driving", "driving": "driving", "bike": "bike"}
FALLBACK_KMH = {"foot": 4.5, "driving": 32.0, "bike": 14.0}


def leg(a: tuple[float, float], b: tuple[float, float], mode: str = "foot") -> dict:
    """Distância e tempo entre dois pontos. Sempre devolve algo utilizável."""
    profile = PROFILES.get(mode, "foot")
    key = f"{profile}:{a[0]:.4f},{a[1]:.4f};{b[0]:.4f},{b[1]:.4f}"
    cached = storage.cache_get("route", key, TTL)
    if cached:
        return cached

    straight = places.haversine_km(a, b)
    estimate = {
        "km": round(straight * (1.3 if profile == "foot" else 1.25), 2),
        "minutes": max(1, round(straight / FALLBACK_KMH[profile] * 60)),
        "mode": "walk" if profile == "foot" else "drive",
        "source": "estimativa",
    }
    if straight < 0.05:
        return {**estimate, "km": 0.0, "minutes": 0}

    # o servidor público do OSRM só calcula rotas de carro; a pé usamos a estimativa
    if profile == "foot":
        storage.cache_put("route", key, estimate)
        return estimate

    url = (
        f"{OSRM}/{profile}/{a[1]:.5f},{a[0]:.5f};{b[1]:.5f},{b[0]:.5f}"
        "?overview=false&alternatives=false&steps=false"
    )
    try:
        raw = places._fetch(url, timeout=8)
        payload = json.loads(raw.decode("utf-8"))
        route = (payload.get("routes") or [])[0]
        result = {
            "km": round(route["distance"] / 1000, 2),
            "minutes": max(1, round(route["duration"] / 60)),
            "mode": "walk" if profile == "foot" else "drive",
            "source": "OSRM",
        }
    except Exception:
        return estimate

    storage.cache_put("route", key, result)
    return result
