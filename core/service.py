"""Orquestra as fontes de preço, valida entradas e monta a resposta da API."""

from __future__ import annotations

import time
from datetime import date, datetime, timedelta

from . import data, pricing, providers, storage

CABINS = {
    "ECONOMY": "Econômica",
    "PREMIUM_ECONOMY": "Premium econômica",
    "BUSINESS": "Executiva",
    "FIRST": "Primeira classe",
}

MODES = {"air": "Aéreo", "bus": "Rodoviário"}

_CACHE: dict[str, tuple[float, dict]] = {}
_CACHE_TTL = 600


class QueryError(ValueError):
    pass


def _parse_date(value, field: str) -> date:
    try:
        return datetime.strptime(str(value), "%Y-%m-%d").date()
    except (TypeError, ValueError):
        raise QueryError(f"Data inválida em '{field}'. Use o formato AAAA-MM-DD.")


def _parse_int(value, field: str, minimum: int, maximum: int) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise QueryError(f"Valor inválido em '{field}'.")
    if not minimum <= n <= maximum:
        raise QueryError(f"'{field}' deve estar entre {minimum} e {maximum}.")
    return n


def build_context(payload: dict) -> tuple[providers.SearchContext, dict]:
    origin = data.city_by_id(str(payload.get("origin", "")))
    destination = data.city_by_id(str(payload.get("destination", "")))
    if not origin:
        raise QueryError("Escolha a cidade de origem na lista.")
    if not destination:
        raise QueryError("Escolha a cidade de destino na lista.")
    if origin["id"] == destination["id"]:
        raise QueryError("Origem e destino precisam ser diferentes.")

    depart = _parse_date(payload.get("depart"), "ida")
    if depart < date.today():
        raise QueryError("A data de ida já passou.")
    ret = payload.get("ret") or None
    ret_date = _parse_date(ret, "volta") if ret else None
    if ret_date and ret_date < depart:
        raise QueryError("A volta precisa ser depois da ida.")

    adults = _parse_int(payload.get("adults", 1), "adultos", 1, 9)
    children = _parse_int(payload.get("children", 0), "crianças", 0, 9)
    infants = _parse_int(payload.get("infants", 0), "bebês", 0, 9)
    if adults + children + infants > 9:
        raise QueryError("Máximo de 9 passageiros por busca.")
    if infants > adults:
        raise QueryError("Cada bebê de colo precisa de um adulto responsável.")

    cabin = str(payload.get("cabin", "ECONOMY")).upper()
    if cabin not in CABINS:
        cabin = "ECONOMY"

    raw_modes = payload.get("modes") or ["air"]
    if isinstance(raw_modes, str):
        raw_modes = [m.strip() for m in raw_modes.split(",") if m.strip()]
    modes = [m for m in raw_modes if m in MODES]
    if not modes:
        raise QueryError("Escolha pelo menos um tipo de transporte.")

    ctx = providers.SearchContext(
        origin=origin,
        destination=destination,
        depart=depart,
        ret=ret_date,
        adults=adults,
        children=children,
        infants=infants,
        cabin=cabin,
    )
    query = {
        "origin": origin["id"],
        "destination": destination["id"],
        "origin_label": origin["label"],
        "destination_label": destination["label"],
        "depart": depart.isoformat(),
        "ret": ret_date.isoformat() if ret_date else None,
        "adults": adults,
        "children": children,
        "infants": infants,
        "modes": modes,
        "cabin": cabin,
        "pax": adults + children + infants,
    }
    return ctx, query


def _cache_key(query: dict) -> str:
    return "|".join(
        str(query.get(k)) for k in ("origin", "destination", "depart", "ret", "adults", "children", "infants", "modes", "cabin")
    )


def run_search(payload: dict, persist: bool = True) -> dict:
    ctx, query = build_context(payload)
    key = _cache_key(query)
    cached = _CACHE.get(key)
    if cached and time.time() - cached[0] < _CACHE_TTL and not persist:
        return cached[1]

    amadeus = providers.build_amadeus()
    all_offers: list[providers.Offer] = []
    sources: list[dict] = []
    notes: list[str] = []
    warnings: list[str] = []

    if "air" in query["modes"]:
        live_output = None
        if amadeus.configured:
            live_output = amadeus.search(ctx)
            if live_output.offers:
                sources.append(
                    {
                        "mode": "air",
                        "mode_label": MODES["air"],
                        "name": "Amadeus",
                        "live": True,
                        "detail": "preços reais, sujeitos a alteração",
                    }
                )
                all_offers.extend(live_output.offers)
                notes.extend(live_output.notes)
            else:
                warnings.append(
                    "A consulta real de voos não retornou ofertas"
                    + (f" ({live_output.notes[0]})" if live_output.notes else "")
                    + ". Mostrando estimativa."
                )
        else:
            warnings.append(
                "Voos reais desativados: adicione AMADEUS_CLIENT_ID e AMADEUS_CLIENT_SECRET no arquivo .env."
            )

        if not live_output or not live_output.offers:
            estimate = providers.search_estimate(ctx, "air")
            all_offers.extend(estimate.offers)
            notes.extend(estimate.notes)
            sources.append(
                {
                    "mode": "air",
                    "mode_label": MODES["air"],
                    "name": "Estimativa",
                    "live": False,
                    "detail": "cálculo por distância e antecedência",
                }
            )

    if "bus" in query["modes"]:
        bus_output = providers.search_estimate(ctx, "bus")
        all_offers.extend(bus_output.offers)
        notes.extend(bus_output.notes)
        if bus_output.offers:
            sources.append(
                {
                    "mode": "bus",
                    "mode_label": MODES["bus"],
                    "name": "Estimativa",
                    "live": False,
                    "detail": "referência por km + links para conferir",
                }
            )

    if not all_offers:
        raise QueryError(
            "Nenhuma opção encontrada para essa combinação. Tente outro modo de transporte ou outra data."
        )

    offers = [o.to_dict() for o in all_offers]
    offers.sort(key=lambda o: o["total_family"])

    result = {
        "query": query,
        "offers": offers,
        "sources": sources,
        "notes": [n for n in dict.fromkeys(notes) if n],
        "warnings": list(dict.fromkeys(warnings)),
        "summary": {
            "count": len(offers),
            "cheapest": offers[0]["total_family"],
            "cheapest_currency": offers[0]["currency"],
            "cheapest_carrier": offers[0]["out"]["carrier"],
            "live": any(s["live"] for s in sources),
        },
        "pricing_rules": {m: pricing.FAMILY_RULES[m]["label"] for m in MODES},
    }

    if persist:
        try:
            result["search_id"] = storage.save_search(query, offers)
        except Exception as exc:  # não impede a busca de funcionar
            result["warnings"].append(f"Não foi possível salvar o histórico: {exc}")
        _CACHE[key] = (time.time(), result)

    # links auxiliares para conferir preço real
    result["links"] = {
        "air": providers._air_links(ctx, ctx.origin.get("air") or "", ctx.destination.get("air") or ""),
        "bus": providers._bus_links(ctx),
        "bus_alt": providers._bus_alt_link(ctx),
    }
    return result


def flex_search(payload: dict, window: int = 3) -> dict:
    """Variação de preço estimada em torno da data escolhida."""
    ctx, query = build_context(payload)
    window = max(1, min(5, int(window or 3)))
    days: list[dict] = []
    for delta in range(-window, window + 1):
        day = ctx.depart + timedelta(days=delta)
        if day < date.today():
            continue
        day_ctx = providers.SearchContext(
            origin=ctx.origin,
            destination=ctx.destination,
            depart=day,
            ret=(ctx.ret + timedelta(days=delta)) if ctx.ret else None,
            adults=ctx.adults,
            children=ctx.children,
            infants=ctx.infants,
            cabin=ctx.cabin,
        )
        entry = {"date": day.isoformat(), "air": None, "bus": None, "cheapest": None}
        for mode in query["modes"]:
            output = providers.search_estimate(day_ctx, mode)
            if output.offers:
                best = min(o.total_family for o in output.offers)
                entry[mode] = round(best, 2)
                entry["cheapest"] = round(best if entry["cheapest"] is None else min(entry["cheapest"], best), 2)
        if entry["cheapest"] is not None:
            days.append(entry)

    if not days:
        return {"dates": [], "note": "Sem datas futuras na janela analisada."}
    best = min(days, key=lambda d: d["cheapest"])
    return {
        "dates": days,
        "best": best["date"],
        "estimated": True,
        "note": "Variação estimada — use como referência de quais dias costumam ser mais baratos.",
    }


def meta() -> dict:
    amadeus = providers.build_amadeus()
    today = date.today()
    trip_depart = date(2027, 1, 10)
    trip_return = date(2027, 1, 25)
    upcoming = today <= trip_depart
    return {
        "today": today.isoformat(),
        "defaults": {
            "origin": "belo-horizonte-mg",
            "destination": "joinville-sc",
            "depart": (trip_depart if upcoming else today + timedelta(days=30)).isoformat(),
            "ret": (trip_return if upcoming else today + timedelta(days=37)).isoformat(),
            "children": 1,
        },
        "cities": [
            {
                "id": c["id"],
                "label": c["label"],
                "name": c["name"],
                "region": c["region"],
                "country": c["country"],
                "air": c["air"],
                "bus": c["bus"],
            }
            for c in data.CITIES
        ],
        "cabins": CABINS,
        "modes": MODES,
        "pricing_rules": {m: pricing.FAMILY_RULES[m]["label"] for m in MODES},
        "providers": {
            "air": {
                "live": amadeus.configured,
                "name": "Amadeus" if amadeus.configured else "Estimativa",
                "error": amadeus.last_error,
            },
            "bus": {"live": False, "name": "Estimativa + links"},
        },
        "stats": storage.stats(),
    }
