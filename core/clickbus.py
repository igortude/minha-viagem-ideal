"""Preços reais de ônibus na ClickBus (sem navegador, só HTTP).

A ClickBus protege o BFF com um token calculado no navegador: SHA-256 de
`{"s": segredo, "u": caminho, "e": {headers}}`. O segredo vem de uma feature
flag pública (Unleash) que a própria página consulta. Replicamos esse cálculo
aqui, com cache do segredo e nova tentativa quando ele muda.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
import uuid
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"
)
BFF = "https://bff.clickbus.com"
FRONT = "https://www.clickbus.com.br"

# valores públicos lidos da própria aplicação (renovados automaticamente)
UNLEASH_URL = "https://clickbus-unleash-edge.live.clickbus.net/api/frontend"
UNLEASH_TOKEN = "*:production.e43e91fa212460cb714c54d65e9369a163db0ec19dd3dfb65bf3c34d"
FLAG_NAME = "SRT-2025-enable"
DEFAULT_SECRET = "2a8e4222-9c42-342e-efa5-9132c8ode00e"
DEFAULT_HEADERS = ["fp-cb", "user-agent"]

_SECRET_TTL = 1800
_secret_cache: dict = {"value": None, "headers": DEFAULT_HEADERS, "at": 0.0}

_PLACE_TTL = 86400
_place_cache: dict[str, tuple[float, str]] = {}


class ClickBusError(RuntimeError):
    pass


def _http_json(url: str, headers: dict, timeout: int = 20):
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _load_secret(force: bool = False) -> tuple[str, list[str]]:
    """Lê o segredo atual da feature flag (cache de 30 min)."""
    now = time.time()
    if not force and _secret_cache["value"] and now - _secret_cache["at"] < _SECRET_TTL:
        return _secret_cache["value"], _secret_cache["headers"]

    params = {
        "sessionId": "SEARCH-MFE-SID-00000000-0000-4000-8000-000000000000",
        "appName": "search-microfrontend",
        "environment": "production",
        "properties[platform]": "web",
        "properties[clientId]": "2",
        "properties[page]": "search",
    }
    try:
        payload = _http_json(
            f"{UNLEASH_URL}?{urllib.parse.urlencode(params)}",
            {
                "User-Agent": USER_AGENT,
                "Accept": "application/json",
                "Authorization": UNLEASH_TOKEN,
                "unleash-appname": "search-microfrontend",
            },
        )
        for toggle in payload.get("toggles", []):
            if toggle.get("name") != FLAG_NAME:
                continue
            raw = (toggle.get("variant") or {}).get("payload") or {}
            config = json.loads(raw.get("value") or "{}")
            if config.get("s"):
                _secret_cache.update(
                    value=config["s"],
                    headers=config.get("h") or DEFAULT_HEADERS,
                    at=now,
                )
                return config["s"], _secret_cache["headers"]
    except Exception:
        pass

    return _secret_cache["value"] or DEFAULT_SECRET, _secret_cache["headers"]


def _token(path: str, fingerprint: str, secret: str, header_names: list[str]) -> str:
    headers = {}
    for name in header_names:
        headers[name] = fingerprint if name == "fp-cb" else USER_AGENT
    raw = json.dumps(
        {"s": secret, "u": path, "e": headers},
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class ClickBus:
    """Cliente do BFF de busca de passagens."""

    def __init__(self) -> None:
        self.last_error: str | None = None
        self.fingerprint = "SEARCH-MFE-SID-" + uuid.uuid4().hex[:32]
        self.calls = 0

    def _get(self, path: str, retry: bool = True):
        secret, header_names = _load_secret()
        req = urllib.request.Request(BFF + path)
        req.add_header("User-Agent", USER_AGENT)
        req.add_header("Accept", "*/*")
        req.add_header("Accept-Language", "pt-BR")
        req.add_header("Content-Type", "application/json")
        req.add_header("Origin", FRONT)
        req.add_header("Referer", FRONT + "/")
        req.add_header("cb-front-version", "0.17.32")
        req.add_header("fp-cb", self.fingerprint)
        req.add_header("x-transaction-id", self.fingerprint)
        req.add_header("st-cb-px", _token(path, self.fingerprint, secret, header_names))
        self.calls += 1
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403) and retry:
                # segredo/fingerprint mudou: renova e tenta mais uma vez
                _load_secret(force=True)
                self.fingerprint = "SEARCH-MFE-SID-" + hashlib.sha1(
                    f"{time.time()}-{exc.code}".encode()
                ).hexdigest()[:32]
                return self._get(path, retry=False)
            detail = ""
            try:
                detail = json.loads(exc.read().decode()).get("error", "")
            except Exception:
                pass
            raise ClickBusError(f"ClickBus respondeu HTTP {exc.code} {detail}".strip())
        except Exception as exc:
            raise ClickBusError(f"Falha ao consultar a ClickBus: {exc}")

    def place_slug(self, city: dict) -> str:
        """Descobre o slug de praça que a ClickBus usa nas buscas.

        Cidades grandes têm várias rodoviárias; o slug com `-todos` representa a
        cidade inteira. Sem ele a busca devolve 404 para praças como São Paulo.
        """
        key = city.get("id") or city.get("name") or ""
        cached = _place_cache.get(key)
        if cached and time.time() - cached[0] < _PLACE_TTL:
            return cached[1]

        slug = key
        query = _no_accent(city.get("name") or "")
        if query:
            path = "/web/api/v4/places?" + urllib.parse.urlencode(
                {
                    "clientId": 2,
                    "limit": 8,
                    "name": query,
                    "fields": "id,name,slug,useGroupByCity,city,isNotPlace,distanceKm",
                }
            )
            try:
                places = self._get(path)
            except Exception:
                places = []
            best = _pick_place(places, query)
            if best:
                slug = best

        _place_cache[key] = (time.time(), slug)
        return slug

    def search(self, origin: dict, destination: dict, day: date) -> list[dict]:
        """Viagens de um sentido, já normalizadas."""
        candidates = [
            (self.place_slug(origin), self.place_slug(destination)),
            (origin["id"], destination["id"]),
            (_slug(origin["name"]), _slug(destination["name"])),
        ]
        seen: set[tuple[str, str]] = set()
        trips: list[dict] = []
        last_error: Exception | None = None
        for from_slug, to_slug in candidates:
            if (from_slug, to_slug) in seen:
                continue
            seen.add((from_slug, to_slug))
            path = "/web/api/v6/trips?" + urllib.parse.urlencode(
                {
                    "from": from_slug,
                    "to": to_slug,
                    "departureDate": day.isoformat(),
                    "clientId": 2,
                }
            )
            try:
                trips = self._get(path).get("trips") or []
            except Exception as exc:
                last_error = exc
                trips = []
            if trips:
                break
        if not trips and last_error is not None:
            raise last_error
        self.last_error = None
        return [trip for trip in (_normalize(item, origin, destination) for item in trips) if trip]


def _no_accent(name: str) -> str:
    return (
        name.lower()
        .replace("á", "a").replace("à", "a").replace("ã", "a").replace("â", "a")
        .replace("é", "e").replace("ê", "e").replace("í", "i")
        .replace("ó", "o").replace("ô", "o").replace("õ", "o")
        .replace("ú", "u").replace("ç", "c")
    )


def _pick_place(places: list[dict], query: str) -> str | None:
    """Escolhe o slug da cidade inteira; cai na primeira praça conhecida."""
    if not isinstance(places, list) or not places:
        return None
    wanted = _no_accent(query).strip()

    def score(place: dict) -> tuple:
        city_name = _no_accent(((place.get("city") or {}).get("name") or "")).strip()
        name = _no_accent(place.get("name") or "")
        return (
            0 if city_name == wanted else 1,
            0 if place.get("useGroupByCity") else 1,
            0 if name.startswith(wanted) else 1,
            0 if not (place.get("isNotPlace")) else 1,
        )

    best = sorted(places, key=score)[0]
    return best.get("slug")


def _slug(name: str) -> str:
    text = (
        name.lower()
        .replace("á", "a").replace("à", "a").replace("ã", "a").replace("â", "a")
        .replace("é", "e").replace("ê", "e").replace("í", "i")
        .replace("ó", "o").replace("ô", "o").replace("õ", "o")
        .replace("ú", "u").replace("ç", "c")
    )
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def _minutes(raw: str) -> int:
    """'21h 45m' -> 1305"""
    hours = re.search(r"(\d+)\s*h", raw or "")
    mins = re.search(r"(\d+)\s*m", raw or "")
    return int(hours.group(1)) * 60 + int(mins.group(1)) if hours and mins else (
        int(hours.group(1)) * 60 if hours else int(mins.group(1)) if mins else 0
    )


def _iso(part_date: str, part_time: str) -> str:
    return f"{part_date}T{(part_time or '00:00:00')[:5]}"


def _normalize(item: dict, origin: dict, destination: dict) -> dict | None:
    parts = item.get("parts") or []
    if not parts:
        return None
    first, last = parts[0], parts[-1]
    companies: list[str] = []
    for part in parts:
        name = ((part.get("travelCompany") or {}).get("name") or "").strip()
        if name and name not in companies:
            companies.append(name)
    price = item.get("price")
    if price is None:
        price = sum(float(part.get("price") or 0) for part in parts)
    try:
        price = round(float(price), 2)
    except (TypeError, ValueError):
        return None

    classes = []
    for part in parts:
        name = ((part.get("serviceClass") or {}).get("name") or "").strip()
        if name and name not in classes:
            classes.append(name)

    departure = first.get("departure") or {}
    arrival = last.get("arrival") or {}
    duration = _minutes((item.get("duration") or {}).get("hours", ""))
    if not duration:
        duration = _minutes(first.get("duration", "")) + sum(
            _minutes(part.get("duration", "")) + _minutes(part.get("waitingTime", "") or "")
            for part in parts[1:]
        )
    seats = min(
        (part.get("availableSeats") for part in parts if part.get("availableSeats") is not None),
        default=None,
    )
    logo = (first.get("travelCompany") or {}).get("logo")

    return {
        "mode": "bus",
        "provider": "ClickBus",
        "live": True,
        "company": " + ".join(companies) or "Ônibus",
        "company_slug": (first.get("travelCompany") or {}).get("slug") or "",
        "logo": logo,
        "service": " / ".join(classes),
        "depart_at": _iso(departure.get("date", ""), departure.get("time", "")),
        "arrive_at": _iso(arrival.get("date", ""), arrival.get("time", "")),
        "duration_min": duration,
        "price": price,
        "seats_left": seats,
        "stops": max(0, len(parts) - 1),
        "connections": [
            {
                "company": (part.get("travelCompany") or {}).get("name") or "",
                "depart_city": (part.get("departure") or {}).get("city") or "",
                "arrive_city": (part.get("arrival") or {}).get("city") or "",
                "depart_at": _iso(
                    (part.get("departure") or {}).get("date", ""),
                    (part.get("departure") or {}).get("time", ""),
                ),
                "waiting": part.get("waitingTime") or "",
            }
            for part in parts
        ]
        if len(parts) > 1
        else [],
        "trip_ids": [part.get("tripId") for part in parts if part.get("tripId")],
        "departure_station": departure.get("name") or "",
        "arrival_station": arrival.get("name") or "",
        "origin": origin["id"],
        "destination": destination["id"],
        "date": (departure.get("date") or "")[:10],
    }


def booking_url(origin: dict, destination: dict, depart: str, ret: str | None = None) -> str:
    query = {"departureDate": depart}
    if ret:
        query["returnDate"] = ret
    return f"{FRONT}/onibus/{origin['id']}/{destination['id']}?{urllib.parse.urlencode(query)}"


def iso_now() -> str:
    return datetime.now().strftime("%H:%M")
