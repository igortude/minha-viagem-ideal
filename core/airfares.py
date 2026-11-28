"""Voos reais via Google Voos (sem chave de API).

A página pública de resultados do Google Voos traz, para cada itinerário, um
`aria-label` com companhia, horários, duração, paradas e preço. Lemos esse HTML
e normalizamos. Nada de navegador: uma requisição HTTP comum basta.
"""

from __future__ import annotations

import base64
import json
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

from . import pricing

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"
)
BASE = "https://www.google.com/travel/flights"

MONTHS = {
    "janeiro": 1, "fevereiro": 2, "março": 3, "marco": 3, "abril": 4,
    "maio": 5, "junho": 6, "julho": 7, "agosto": 8, "setembro": 9,
    "outubro": 10, "novembro": 11, "dezembro": 12,
}

_ITEM_RE = re.compile(r'<li class="pIav2d".*?(?=<li class="pIav2d"|</ul>)', re.S)
_LABEL_RE = re.compile(r'role="link" aria-label="([^"]+)"')
_PRICE_RE = re.compile(r"(?:Preço total a partir de|A partir de)\s*([\d.]+)\s*Reais")
_AIRLINE_RE = re.compile(r"Voo (?:da|do|de)\s+(.+?)\s+(?:com|sem)\s+(\d+)?\s*parada")
_AIRLINE_DIRECT_RE = re.compile(r"Voo direto (?:da|do|de)\s+(.+?)\.")
_DEP_RE = re.compile(r"Sai do aeroporto .+? às (\d{2}:\d{2}) do dia [\w-]+, (\w+) (\d{1,2})")
_ARR_RE = re.compile(r"chega no aeroporto .+? às (\d{2}:\d{2}) do dia [\w-]+, (\w+) (\d{1,2})")
_DUR_RE = re.compile(r"Duração total:\s*(?:(\d+)\s*h)?\s*(?:(\d+)\s*min)?")

CACHE_TTL = 900
_cache: dict[str, tuple[float, list[dict]]] = {}


class FlightError(RuntimeError):
    pass


def _query(origin: str, destination: str, day: str, ret: str | None) -> str:
    text = f"Flights from {origin} to {destination} on {day}"
    if ret:
        text += f" through {ret}"
    else:
        text += " one way"
    return text


def _query_variants(origin: str, destination: str, day: str, ret: str | None) -> list[str]:
    """Frases alternativas: o Google muda o resultado conforme a redação."""
    base = _query(origin, destination, day, ret)
    variants = [base]
    if ret:
        variants.append(f"Flights from {origin} to {destination} on {day} returning {ret}")
        variants.append(f"Flights {origin} to {destination} {day} to {ret}")
    else:
        variants.append(f"Flights from {origin} to {destination} on {day} one-way")
        variants.append(f"Flights {origin} to {destination} {day}")
    return variants


def _fetch(origin: str, destination: str, day: str, ret: str | None, variant: int = 0) -> str:
    queries = _query_variants(origin, destination, day, ret)
    query = urllib.parse.quote(queries[variant % len(queries)])
    url = f"{BASE}?hl=pt-BR&curr=BRL&q={query}"
    req = urllib.request.Request(url)
    req.add_header("User-Agent", USER_AGENT)
    req.add_header("Accept-Language", "pt-BR,pt;q=0.9")
    req.add_header("Accept", "text/html,application/xhtml+xml")
    with urllib.request.urlopen(req, timeout=25) as resp:
        return resp.read().decode("utf-8", "ignore")


def _iso(day: str, month_name: str, day_number: str, clock: str) -> str:
    month = MONTHS.get(month_name.lower())
    if not month:
        return f"{day}T{clock}"
    year = int(day[:4])
    # virada de ano (busca em dezembro, chegada em janeiro)
    if month < int(day[5:7]) - 6:
        year += 1
    return f"{year:04d}-{month:02d}-{int(day_number):02d}T{clock}"


def _parse_item(label: str, origin: str, destination: str, day: str) -> dict | None:
    price_match = _PRICE_RE.search(label)
    airline_match = _AIRLINE_RE.search(label)
    direct_match = _AIRLINE_DIRECT_RE.search(label)
    if not price_match or not (airline_match or direct_match):
        return None

    price = float(price_match.group(1).replace(".", ""))
    if airline_match:
        airline = airline_match.group(1).strip().rstrip(".")
        stops = int(airline_match.group(2) or 0)
    else:
        airline = direct_match.group(1).strip().rstrip(".")
        stops = 0

    dep_match = _DEP_RE.search(label)
    arr_match = _ARR_RE.search(label)
    if not dep_match or not arr_match:
        return None
    departure = _iso(day, dep_match.group(2), dep_match.group(3), dep_match.group(1))
    arrival = _iso(day, arr_match.group(2), arr_match.group(3), arr_match.group(1))

    duration_match = _DUR_RE.search(label)
    hours = int(duration_match.group(1) or 0) if duration_match else 0
    minutes = int(duration_match.group(2) or 0) if duration_match else 0
    duration_min = hours * 60 + minutes
    if not duration_min:
        try:
            a = datetime.fromisoformat(departure)
            b = datetime.fromisoformat(arrival)
            if b < a:
                b += timedelta(days=1)
            duration_min = int((b - a).total_seconds() // 60)
        except ValueError:
            duration_min = 0

    return {
        "mode": "air",
        "company": airline,
        "origin": origin,
        "destination": destination,
        "depart_at": departure,
        "arrive_at": arrival,
        "duration_min": duration_min,
        "stops": stops,
        "price": round(price, 2),
        "live": True,
        "service": "voo",
    }


def search_leg(origin: str, destination: str, day: str, ret: str | None = None) -> list[dict]:
    """Itinerários de um sentido (ou ida+volta) saindo de `origin`."""
    key = f"{origin}|{destination}|{day}|{ret or ''}"
    cached = _cache.get(key)
    if cached and time.time() - cached[0] < CACHE_TTL:
        return [dict(item) for item in cached[1]]

    items: list[dict] = []
    last_error: Exception | None = None
    # o Google alterna entre entregar os resultados no HTML e devolver só o
    # esqueleto da página; alternar a frase e esperar um pouco resolve quase
    # sempre (a primeira tentativa já custa ~1,5 s).
    for attempt in range(4):
        try:
            html = _fetch(origin, destination, day, ret, variant=attempt)
        except Exception as exc:
            last_error = exc
            time.sleep(0.6 + attempt * 1.2)
            continue

        seen: set[tuple] = set()
        items = []
        for block in _ITEM_RE.findall(html):
            label_match = _LABEL_RE.search(block)
            if not label_match:
                continue
            parsed = _parse_item(label_match.group(1), origin, destination, day)
            if not parsed:
                continue
            signature = (parsed["company"], parsed["depart_at"], parsed["arrive_at"], parsed["price"])
            if signature in seen:
                continue
            seen.add(signature)
            items.append(parsed)
        if items:
            break
        time.sleep(0.6 + attempt * 1.2)

    if not items:
        reason = f" ({last_error})" if last_error else ""
        raise FlightError(f"O Google Voos não retornou itinerários para esta data{reason}.")

    items.sort(key=lambda item: item["price"])
    _cache[key] = (time.time(), items)
    return [dict(item) for item in items]


# --------------------------------------------------------------------------- #
# link de compra: o Google Voos aceita rota, datas e passageiros num parâmetro
# `tfs` (base64 de um protobuf). Sem ele o site sempre abre com 1 passageiro.
# --------------------------------------------------------------------------- #
def _varint(value: int) -> bytes:
    value &= (1 << 64) - 1
    out = bytearray()
    while True:
        piece = value & 0x7F
        value >>= 7
        if value:
            out.append(piece | 0x80)
        else:
            out.append(piece)
            return bytes(out)


def _tag(field: int, wire: int) -> bytes:
    return _varint((field << 3) | wire)


def _vi(field: int, value: int) -> bytes:
    return _tag(field, 0) + _varint(value)


def _ld(field: int, payload: bytes) -> bytes:
    return _tag(field, 2) + _varint(len(payload)) + payload


def _airport(code: str) -> bytes:
    return _vi(1, 1) + _ld(2, code.upper().encode())


def _tfs(
    origin: str,
    destination: str,
    day: str,
    ret: str | None,
    adults: int,
    children: int,
    infants: int,
) -> str | None:
    codes = (origin or "", destination or "")
    if not all(len(code) == 3 and code.isalpha() for code in codes):
        return None
    pax = [1] * max(1, adults) + [2] * max(0, children) + [3] * max(0, infants)
    if len(pax) > 9:
        pax = pax[:9]
    payload = _vi(1, 28) + _vi(2, 2)
    payload += _ld(3, _ld(2, day.encode()) + _ld(13, _airport(origin)) + _ld(14, _airport(destination)))
    if ret:
        payload += _ld(3, _ld(2, ret.encode()) + _ld(13, _airport(destination)) + _ld(14, _airport(origin)))
    for pax_type in pax:
        payload += _vi(8, pax_type)
    payload += _vi(9, 1) + _vi(14, 1) + _ld(16, _vi(1, (1 << 64) - 1))
    payload += _vi(19, 1 if ret else 2)  # 1 = ida e volta, 2 = só ida
    return base64.urlsafe_b64encode(payload).decode().rstrip("=")


def booking_url(
    origin: str,
    destination: str,
    day: str,
    ret: str | None,
    adults: int = 1,
    children: int = 0,
    infants: int = 0,
) -> str:
    tfs = _tfs(origin, destination, day, ret, adults, children, infants)
    if tfs:
        return (
            f"{BASE}/search?tfs={urllib.parse.quote(tfs)}"
            f"&tfu=EgYIABAAGAA&hl=pt-BR&curr=BRL"
        )
    query = urllib.parse.quote(_query(origin, destination, day, ret))
    return f"{BASE}?hl=pt-BR&curr=BRL&q={query}"


def _family_total(price: float, adults: int, children: int, infants: int) -> float:
    return pricing.family_total("air", price, adults, children, infants)
