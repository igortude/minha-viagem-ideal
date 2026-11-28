"""Regras de preço para a família e utilidades de distância/tempo."""

from __future__ import annotations

import math
from datetime import date

# Frações usadas exclusivamente no orçamento simulado, não regras de tarifa.
FAMILY_RULES = {
    "air": {
        "child": 1.00,
        "infant": 0.10,
        "label": "Simulação de voo: criança com assento e bebê de colo estimado em 10%. Confira as tarifas com a companhia.",
    },
    "bus": {
        "child": 1.00,
        "infant": 1.00,
        "label": "Simulação de ônibus: uma poltrona por passageiro, sem desconto infantil presumido."
    },
}

CURRENCY = "BRL"


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def family_total(mode: str, price_adult: float, adults: int, children: int, infants: int) -> float:
    rules = FAMILY_RULES.get(mode, FAMILY_RULES["air"])
    total = (
        adults * price_adult
        + children * price_adult * rules["child"]
        + infants * price_adult * rules["infant"]
    )
    return round(total, 2)


def family_equivalent_adults(mode: str, adults: int, children: int, infants: int) -> float:
    rules = FAMILY_RULES.get(mode, FAMILY_RULES["air"])
    return adults + children * rules["child"] + infants * rules["infant"]


def advance_factor(days_until: int) -> float:
    """Passagem comprada em cima da hora custa mais."""
    if days_until <= 3:
        return 1.38
    if days_until <= 7:
        return 1.24
    if days_until <= 14:
        return 1.12
    if days_until <= 30:
        return 1.00
    if days_until <= 60:
        return 0.95
    if days_until <= 120:
        return 0.93
    return 0.98


def weekday_factor(d: date) -> float:
    """Sexta/domingo são os dias mais caros; terça/quarta os mais baratos."""
    return {0: 0.97, 1: 0.94, 2: 0.93, 3: 0.98, 4: 1.12, 5: 1.04, 6: 1.09}[d.weekday()]


def air_base_price(km: float, international: bool) -> float:
    if km < 500:
        base = 145.0 + 0.62 * km
    elif km < 1500:
        base = 165.0 + 0.46 * km
    else:
        base = 190.0 + 0.40 * km
    if international:
        base *= 1.28
    return base


def bus_base_price(km: float) -> float:
    return max(28.0, 12.0 + 0.265 * km)


def air_duration_min(km: float, stops: int) -> int:
    flight = 48 + (km / 720.0) * 60.0
    layover = 0 if stops == 0 else stops * (55 + km * 0.012)
    return int(round(flight + layover))


def bus_duration_min(km: float, stops: int) -> int:
    drive = (km / 64.0) * 60.0
    return int(round(drive + 25 + stops * 35))


def format_duration(minutes: int) -> str:
    hours, mins = divmod(int(minutes), 60)
    if hours and mins:
        return f"{hours}h{mins:02d}"
    if hours:
        return f"{hours}h"
    return f"{mins}min"
