"""Fontes de preço: estimativa local e Amadeus (voos reais)."""

from __future__ import annotations

import hashlib
import json
import os
import random
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta

from . import data, pricing

USER_AGENT = "MinhaViagemIdeal/1.0 (uso pessoal)"


# --------------------------------------------------------------------------
# Modelos
# --------------------------------------------------------------------------
@dataclass
class Leg:
    mode: str
    carrier: str
    origin_code: str
    destination_code: str
    origin_label: str
    destination_label: str
    depart_at: str
    arrive_at: str
    duration_min: int
    stops: int
    number: str | None = None


@dataclass
class Offer:
    mode: str
    provider: str
    is_estimate: bool
    currency: str
    price_adult: float
    total_family: float
    out: Leg
    ret: Leg | None
    booking_url: str
    fare_label: str = ""
    seats_left: int | None = None
    id: str = ""

    def to_dict(self) -> dict:
        d = asdict(self)
        if not d["id"]:
            raw = f"{self.mode}{self.out.carrier}{self.out.depart_at}{self.total_family}"
            d["id"] = hashlib.sha1(raw.encode()).hexdigest()[:12]
        d["duration_label"] = pricing.format_duration(self.out.duration_min)
        return d


@dataclass
class SearchContext:
    origin: dict
    destination: dict
    depart: date
    ret: date | None
    adults: int
    children: int
    infants: int
    cabin: str = "ECONOMY"
    window: int = 0


@dataclass
class ProviderOutput:
    offers: list[Offer] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    live: bool = False
    provider_name: str = ""


# --------------------------------------------------------------------------
# Links para conferir o preço real
# --------------------------------------------------------------------------
def _air_links(ctx: SearchContext, out_code: str, dest_code: str) -> str:
    dep = ctx.depart.isoformat()
    ret = ctx.ret.isoformat() if ctx.ret else ""
    q = f"Flights from {out_code} to {dest_code} on {dep}"
    if ret:
        q += f" through {ret}"
    return "https://www.google.com/travel/flights?hl=pt-BR&curr=BRL&q=" + urllib.parse.quote(q)


def _bus_links(ctx: SearchContext) -> str:
    return "https://www.clickbus.com.br/onibus/{}/{}".format(
        ctx.origin["id"], ctx.destination["id"]
    )


def _bus_alt_link(ctx: SearchContext) -> str:
    return "https://www.rome2rio.com/pt/s/{}/{}".format(
        urllib.parse.quote(ctx.origin["name"]), urllib.parse.quote(ctx.destination["name"])
    )


# --------------------------------------------------------------------------
# Motor de estimativa (funciona offline, sem chave)
# --------------------------------------------------------------------------
def _seed(*parts) -> int:
    digest = hashlib.sha256("|".join(str(p) for p in parts).encode()).digest()
    return int.from_bytes(digest[:8], "big")


AIR_PROFILES_DOMESTIC = [("Voo low-cost", 0.86), ("Voo tradicional", 1.00), ("Voo regional", 1.07)]
AIR_PROFILES_INTL = [("Voo low-cost", 0.90), ("Voo tradicional", 1.04), ("Voo premium", 1.38)]
BUS_PROFILES = [("Ônibus convencional", 1.00), ("Ônibus executivo", 1.24), ("Leito", 1.58)]

DEPARTURE_SLOTS = ["06:05", "09:40", "13:15", "18:30", "22:45"]
BUS_SLOTS = ["07:00", "10:30", "14:00", "19:15", "23:30"]


def _estimate_options(
    ctx: SearchContext, mode: str, day: date, origin: dict, destination: dict, slot_offset: int = 0
) -> list[dict]:
    km = pricing.haversine_km(origin["lat"], origin["lon"], destination["lat"], destination["lon"])
    international = origin["country"] != destination["country"]
    days_until = max(1, (day - date.today()).days)
    day_factor = pricing.weekday_factor(day) * pricing.advance_factor(days_until)

    if mode == "air":
        base = pricing.air_base_price(km, international)
        profiles = AIR_PROFILES_INTL if international else AIR_PROFILES_DOMESTIC
        slots = DEPARTURE_SLOTS
        if km < 1100:
            stop_choices = [0, 0, 0, 1, 0]
        elif km < 2400:
            stop_choices = [0, 1, 0, 1, 2]
        else:
            stop_choices = [0, 1, 1, 2, 1]
    else:
        base = pricing.bus_base_price(km)
        profiles = BUS_PROFILES
        slots = BUS_SLOTS
        stop_choices = [0, 0, 1, 0, 1]

    options = []
    for idx in range(5):
        rng = random.Random(_seed(origin["id"], destination["id"], day.isoformat(), mode, idx))
        carrier, carrier_factor = profiles[idx % len(profiles)]
        stops = stop_choices[idx]
        jitter = rng.uniform(0.93, 1.09)
        price = base * day_factor * carrier_factor * jitter
        if idx == 0:
            price *= 0.94  # assento promocional
        price = round(price, 2)

        duration = (
            pricing.air_duration_min(km, stops)
            if mode == "air"
            else pricing.bus_duration_min(km, stops)
        )
        hh, mm = map(int, slots[(idx + slot_offset) % len(slots)].split(":"))
        dep_dt = datetime.combine(day, datetime.min.time()).replace(hour=hh, minute=mm)
        arr_dt = dep_dt + timedelta(minutes=duration)
        options.append(
            {
                "carrier": carrier,
                "price": price,
                "stops": stops,
                "duration_min": duration,
                "depart_at": dep_dt.isoformat(timespec="minutes"),
                "arrive_at": arr_dt.isoformat(timespec="minutes"),
                "km": km,
            }
        )
    return options


def _leg_from(ctx: SearchContext, mode: str, opt: dict, origin: dict, destination: dict) -> Leg:
    if mode == "bus":
        origin_code, destination_code = origin["name"], destination["name"]
    else:
        origin_code = origin.get("air") or origin["name"]
        destination_code = destination.get("air") or destination["name"]
    return Leg(
        mode=mode,
        carrier=opt["carrier"],
        origin_code=origin_code,
        destination_code=destination_code,
        origin_label=origin["label"],
        destination_label=destination["label"],
        depart_at=opt["depart_at"],
        arrive_at=opt["arrive_at"],
        duration_min=opt["duration_min"],
        stops=opt["stops"],
    )


def search_estimate(ctx: SearchContext, mode: str) -> ProviderOutput:
    origin, destination = ctx.origin, ctx.destination
    out_opts = _estimate_options(ctx, mode, ctx.depart, origin, destination)

    if mode == "bus":
        km = pricing.haversine_km(origin["lat"], origin["lon"], destination["lat"], destination["lon"])
        if not (origin["bus"] and destination["bus"]):
            return ProviderOutput(notes=["Sem serviço rodoviário cadastrado para esta rota."], provider_name="Estimativa")
        if km > 3000:
            return ProviderOutput(notes=["Rota longa demais para ônibus — considere voo."], provider_name="Estimativa")

    ret_opts = None
    if ctx.ret:
        ret_opts = _estimate_options(ctx, mode, ctx.ret, destination, origin, slot_offset=2)

    offers: list[Offer] = []
    count = len(out_opts) if not ret_opts else min(len(out_opts), len(ret_opts))

    for i in range(count):
        out = out_opts[i]
        if ret_opts:
            back = ret_opts[i]
            price_adult = round(out["price"] + back["price"], 2)
            ret_leg = _leg_from(ctx, mode, back, destination, origin)
            fare = f"ida {pricing.format_duration(out['duration_min'])} · volta {pricing.format_duration(back['duration_min'])}"
        else:
            price_adult = out["price"]
            ret_leg = None
            fare = "somente ida"

        total = pricing.family_total(mode, price_adult, ctx.adults, ctx.children, ctx.infants)
        offers.append(
            Offer(
                mode=mode,
                provider="Estimativa",
                is_estimate=True,
                currency=pricing.CURRENCY,
                price_adult=price_adult,
                total_family=total,
                out=_leg_from(ctx, mode, out, origin, destination),
                ret=ret_leg,
                booking_url=_air_links(ctx, origin.get("air") or "", destination.get("air") or "")
                if mode == "air"
                else _bus_links(ctx),
                fare_label=fare,
                seats_left=None,
            )
        )

    # o combo mais barato sempre entra, mesmo que não esteja no zip
    return ProviderOutput(
        offers=offers,
        provider_name="Estimativa",
        notes=["Valores estimados por distância, antecedência e perfil de tarifa — não são cotações."],
    )


# --------------------------------------------------------------------------
# Amadeus Self-Service (voos reais)
# --------------------------------------------------------------------------
class AmadeusProvider:
    """Cliente mínimo da Flight Offers Search API.

    Credenciais gratuitas em https://developers.amadeus.com (Self-Service).
    """

    def __init__(self) -> None:
        from . import settings as settings_store

        saved = settings_store.load()
        self.client_id = (
            saved.get("amadeus_client_id", "").strip()
            or os.environ.get("AMADEUS_CLIENT_ID", "").strip()
        )
        self.client_secret = (
            saved.get("amadeus_client_secret", "").strip()
            or os.environ.get("AMADEUS_CLIENT_SECRET", "").strip()
        )
        self.hosts = []
        configured = os.environ.get("AMADEUS_HOST", "").strip().rstrip("/")
        if configured:
            self.hosts.append(configured)
        else:
            self.hosts.extend(["https://api.amadeus.com", "https://test.api.amadeus.com"])
        self._token: str | None = None
        self._token_expiry = 0.0
        self._active_host: str | None = None
        self.last_error: str | None = None

    @property
    def configured(self) -> bool:
        return bool(self.client_id and self.client_secret)

    # -- HTTP helpers ------------------------------------------------------
    def _request(self, method: str, url: str, data: bytes | None = None, headers: dict | None = None):
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("User-Agent", USER_AGENT)
        req.add_header("Accept", "application/json")
        for key, value in (headers or {}).items():
            req.add_header(key, value)
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _authenticate(self) -> bool:
        body = urllib.parse.urlencode(
            {
                "grant_type": "client_credentials",
                "client_id": self.client_id,
                "client_secret": self.client_secret,
            }
        ).encode()
        last_error = None
        for host in [self._active_host] if self._active_host else self.hosts:
            try:
                payload = self._request(
                    "POST",
                    f"{host}/v1/security/oauth2/token",
                    data=body,
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                )
                self._token = payload.get("access_token")
                self._token_expiry = time.time() + int(payload.get("expires_in", 1700)) - 60
                self._active_host = host
                self.last_error = None
                return bool(self._token)
            except urllib.error.HTTPError as exc:
                last_error = f"HTTP {exc.code} em {host}"
                if exc.code == 401:
                    # credenciais não batem com este host — tenta o outro
                    continue
                break
            except Exception as exc:  # rede/DNS
                last_error = f"{host}: {exc}"
                continue
        self.last_error = last_error
        return False

    def _ensure_token(self) -> bool:
        if self._token and time.time() < self._token_expiry:
            return True
        return self._authenticate()

    # -- Busca -------------------------------------------------------------
    def search(self, ctx: SearchContext) -> ProviderOutput:
        if not self.configured:
            return ProviderOutput(provider_name="Amadeus", notes=["Amadeus não configurado."])
        if not ctx.origin.get("air") or not ctx.destination.get("air"):
            return ProviderOutput(
                provider_name="Amadeus",
                notes=["Origem ou destino sem código IATA — não é possível cotar voo real."],
            )
        if not self._ensure_token():
            return ProviderOutput(
                provider_name="Amadeus",
                notes=[f"Falha ao autenticar na Amadeus ({self.last_error})."],
            )

        params = {
            "originLocationCode": ctx.origin["air"],
            "destinationLocationCode": ctx.destination["air"],
            "departureDate": ctx.depart.isoformat(),
            "adults": str(ctx.adults),
            "travelClass": ctx.cabin,
            "currencyCode": pricing.CURRENCY,
            "max": "15",
            "nonStop": "false",
        }
        if ctx.children:
            params["children"] = str(ctx.children)
        if ctx.infants:
            params["infants"] = str(ctx.infants)
        if ctx.ret:
            params["returnDate"] = ctx.ret.isoformat()

        url = f"{self._active_host}/v2/shopping/flight-offers?" + urllib.parse.urlencode(params)
        try:
            payload = self._request("GET", url, headers={"Authorization": f"Bearer {self._token}"})
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = json.loads(exc.read().decode()).get("errors", [{}])[0].get("detail", "")
            except Exception:
                pass
            return ProviderOutput(
                provider_name="Amadeus",
                notes=[f"Amadeus respondeu HTTP {exc.code}. {detail}".strip()],
            )
        except Exception as exc:
            return ProviderOutput(provider_name="Amadeus", notes=[f"Erro de rede: {exc}"])

        dictionary = payload.get("dictionaries", {}).get("carriers", {})
        offers = []
        for item in payload.get("data", []):
            try:
                itineraries = item.get("itineraries", [])
                out_leg = self._parse_itinerary(itineraries[0], dictionary, ctx.origin, ctx.destination, "air")
                ret_leg = None
                if len(itineraries) > 1:
                    ret_leg = self._parse_itinerary(itineraries[1], dictionary, ctx.destination, ctx.origin, "air")
                grand_total = float(item.get("price", {}).get("grandTotal", 0))
                equivalent = pricing.family_equivalent_adults("air", ctx.adults, ctx.children, ctx.infants)
                price_adult = round(grand_total / equivalent, 2) if equivalent else grand_total
                offers.append(
                    Offer(
                        mode="air",
                        provider="Amadeus",
                        is_estimate=False,
                        currency=item.get("price", {}).get("currency", pricing.CURRENCY),
                        price_adult=price_adult,
                        total_family=round(grand_total, 2),
                        out=out_leg,
                        ret=ret_leg,
                        booking_url=_air_links(ctx, ctx.origin["air"], ctx.destination["air"]),
                        fare_label=(item.get("travelerPricings", [{}])[0].get("fareOption", "") or "tarifa real"),
                        seats_left=item.get("numberOfBookableSeats"),
                    )
                )
            except Exception:
                continue

        if not offers:
            return ProviderOutput(provider_name="Amadeus", notes=["Nenhuma oferta real encontrada para estas datas."])
        return ProviderOutput(offers=offers, live=True, provider_name="Amadeus")

    def _parse_itinerary(self, itinerary: dict, dictionary: dict, origin: dict, destination: dict, mode: str) -> Leg:
        segments = itinerary.get("segments", [])
        first, last = segments[0], segments[-1]
        carrier_code = first.get("carrierCode", "")
        carrier = dictionary.get(carrier_code) or carrier_code
        duration_raw = itinerary.get("duration", "PT0M")
        duration = _parse_iso_duration(duration_raw)
        return Leg(
            mode=mode,
            carrier=carrier,
            origin_code=first.get("departure", {}).get("iataCode", origin.get("air", "")),
            destination_code=last.get("arrival", {}).get("iataCode", destination.get("air", "")),
            origin_label=origin["label"],
            destination_label=destination["label"],
            depart_at=first.get("departure", {}).get("at", "")[:16],
            arrive_at=last.get("arrival", {}).get("at", "")[:16],
            duration_min=duration,
            stops=max(0, len(segments) - 1),
            number=f"{carrier_code} {first.get('number', '')}".strip(),
        )


def _parse_iso_duration(raw: str) -> int:
    # PT2H35M
    import re

    hours = re.search(r"(\d+)H", raw)
    minutes = re.search(r"(\d+)M", raw)
    return int(hours.group(1)) * 60 + int(minutes.group(1)) if hours and minutes else (
        int(hours.group(1)) * 60 if hours else int(minutes.group(1)) if minutes else 0
    )


def build_amadeus() -> AmadeusProvider:
    return AmadeusProvider()
