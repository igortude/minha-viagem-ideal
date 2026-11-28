"""Previsão do tempo por dia via Open-Meteo (gratuito, sem chave)."""

from __future__ import annotations

import json
import urllib.parse

from . import places

API = "https://api.open-meteo.com/v1/forecast"
OWM = "https://api.openweathermap.org/data/2.5/forecast"

# código WMO -> (pt, en, es, emoji)
CODES = {
    0: ("Céu limpo", "Clear sky", "Cielo despejado", "☀️"),
    1: ("Predomínio de sol", "Mostly clear", "Mayormente despejado", "🌤️"),
    2: ("Parcialmente nublado", "Partly cloudy", "Parcialmente nublado", "⛅"),
    3: ("Nublado", "Overcast", "Nublado", "☁️"),
    45: ("Neblina", "Fog", "Niebla", "🌫️"),
    48: ("Neblina com geada", "Rime fog", "Niebla helada", "🌫️"),
    51: ("Garoa fraca", "Light drizzle", "Llovizna débil", "🌦️"),
    53: ("Garoa", "Drizzle", "Llovizna", "🌦️"),
    55: ("Garoa forte", "Dense drizzle", "Llovizna intensa", "🌧️"),
    61: ("Chuva fraca", "Light rain", "Lluvia débil", "🌦️"),
    63: ("Chuva", "Rain", "Lluvia", "🌧️"),
    65: ("Chuva forte", "Heavy rain", "Lluvia fuerte", "🌧️"),
    66: ("Chuva congelante", "Freezing rain", "Lluvia helada", "🌧️"),
    67: ("Chuva congelante forte", "Heavy freezing rain", "Lluvia helada fuerte", "🌧️"),
    71: ("Neve fraca", "Light snow", "Nieve débil", "🌨️"),
    73: ("Neve", "Snow", "Nieve", "🌨️"),
    75: ("Neve forte", "Heavy snow", "Nieve fuerte", "❄️"),
    80: ("Pancadas de chuva", "Rain showers", "Chubascos", "🌦️"),
    81: ("Pancadas moderadas", "Moderate showers", "Chubascos moderados", "🌧️"),
    82: ("Pancadas fortes", "Violent showers", "Chubascos fuertes", "⛈️"),
    95: ("Trovoada", "Thunderstorm", "Tormenta", "⛈️"),
    96: ("Trovoada com granizo", "Thunderstorm with hail", "Tormenta con granizo", "⛈️"),
    99: ("Trovoada forte com granizo", "Severe thunderstorm", "Tormenta fuerte con granizo", "⛈️"),
}


def describe(code: int | None, lang: str = "pt") -> dict:
    entry = CODES.get(int(code or 0), CODES[999] if 999 in CODES else ("—", "—", "—", "🌡️"))
    index = {"pt": 0, "en": 1, "es": 2}.get(lang, 0)
    return {"label": entry[index], "emoji": entry[3]}


def forecast(lat: float, lon: float, provider: str = "open-meteo", key: str = "") -> dict[str, dict]:
    """Devolve {data: {code, tmax, tmin, rain, ...}} para os próximos 16 dias."""
    if provider == "openweather" and key:
        data = _openweather(lat, lon, key)
        if data:
            return data
    return _open_meteo(lat, lon)


def _open_meteo(lat: float, lon: float) -> dict[str, dict]:
    params = {
        "latitude": f"{lat:.4f}",
        "longitude": f"{lon:.4f}",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        "timezone": "auto",
        "forecast_days": 16,
    }
    try:
        raw = places._fetch(f"{API}?{urllib.parse.urlencode(params)}", timeout=20)
        payload = json.loads(raw.decode("utf-8"))
    except Exception:
        return {}

    daily = payload.get("daily") or {}
    dates = daily.get("time") or []
    out: dict[str, dict] = {}
    for index, day in enumerate(dates):
        try:
            out[day] = {
                "code": daily["weather_code"][index],
                "tmax": daily["temperature_2m_max"][index],
                "tmin": daily["temperature_2m_min"][index],
                "rain": daily["precipitation_probability_max"][index],
                "source": "Open-Meteo",
            }
        except (KeyError, IndexError, TypeError):
            continue
    return out


def _openweather(lat: float, lon: float, key: str) -> dict[str, dict]:
    """Plano gratuito da OpenWeather (5 dias, intervalos de 3 h)."""
    params = {"lat": f"{lat:.4f}", "lon": f"{lon:.4f}", "appid": key, "units": "metric", "lang": "pt_br"}
    try:
        raw = places._fetch(f"{OWM}?{urllib.parse.urlencode(params)}", timeout=20)
        payload = json.loads(raw.decode("utf-8"))
    except Exception:
        return {}
    days: dict[str, dict] = {}
    for item in payload.get("list", []):
        day = (item.get("dt_txt") or "")[:10]
        if not day:
            continue
        code = ((item.get("weather") or [{}])[0].get("id")) or 800
        temp = (item.get("main") or {}).get("temp")
        pop = round((item.get("pop") or 0) * 100)
        current = days.get(day)
        if not current:
            days[day] = {"code": _owm_to_wmo(code), "tmax": temp, "tmin": temp, "rain": pop,
                         "source": "OpenWeather"}
        else:
            current["tmax"] = max(current["tmax"] or temp, temp)
            current["tmin"] = min(current["tmin"] or temp, temp)
            current["rain"] = max(current["rain"], pop)
    return days


def _owm_to_wmo(code: int) -> int:
    if code == 800:
        return 0
    if code in (801, 802):
        return 1
    if code == 803:
        return 2
    if code == 804:
        return 3
    if 300 <= code < 400:
        return 53
    if 500 <= code < 505:
        return 63
    if 505 <= code < 600:
        return 82
    if 600 <= code < 700:
        return 73
    if 700 <= code < 800:
        return 45
    if 200 <= code < 300:
        return 95
    return 3


def verify_links(city: str) -> list[dict]:
    """Links para o usuário conferir a previsão em outros serviços."""
    from urllib.parse import quote_plus

    q = quote_plus(city)
    return [
        {
            "name": "Climatempo",
            "url": f"https://www.google.com/search?q={quote_plus('climatempo previsão ' + city)}",
            "note": "não tem API gratuita; abre a previsão no Google",
        },
        {"name": "INMET", "url": "https://portal.inmet.gov.br/", "note": "previsão oficial do governo"},
        {"name": "wttr.in", "url": f"https://wttr.in/{q}?lang=pt", "note": "previsão em texto"},
    ]

