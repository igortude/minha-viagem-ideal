"""Orquestra as fontes de preço, valida entradas e monta a resposta da API."""

from __future__ import annotations

import time
from datetime import date, datetime, timedelta

from . import aggregator, data, pricing, providers, storage, clickbus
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


def bus_search(payload: dict) -> dict:
    """Preços reais de ônibus na ClickBus, por sentido, com o menor por empresa."""
    from concurrent.futures import ThreadPoolExecutor

    ctx, query = build_context({**payload, "modes": ["bus"]})
    key = "bus|" + _cache_key(query)
    cached = _CACHE.get(key)
    if cached and time.time() - cached[0] < _CACHE_TTL:
        result = dict(cached[1])
        result["cached"] = True
        return result

    started = time.time()
    warnings: list[str] = []
    legs: dict[str, dict] = {}

    def fetch(origin, destination, day, client=None):
        client = client or clickbus.ClickBus()
        return client.search(origin, destination, day)

    tasks = {}
    with ThreadPoolExecutor(max_workers=2) as pool:
        tasks["out"] = pool.submit(fetch, ctx.origin, ctx.destination, ctx.depart)
        if ctx.ret:
            tasks["ret"] = pool.submit(fetch, ctx.destination, ctx.origin, ctx.ret)
        for leg, future in tasks.items():
            try:
                trips = future.result()
            except clickbus.ClickBusError as exc:
                warnings.append(f"{'Ida' if leg == 'out' else 'Volta'}: {exc}")
                trips = []
            except Exception as exc:  # rede/timeout
                warnings.append(f"{'Ida' if leg == 'out' else 'Volta'}: falha na consulta ({exc}).")
                trips = []
            day = ctx.depart if leg == "out" else ctx.ret
            origin, destination = (
                (ctx.origin, ctx.destination) if leg == "out" else (ctx.destination, ctx.origin)
            )
            url = clickbus.booking_url(
                origin,
                destination,
                day.isoformat(),
                ctx.ret.isoformat() if (ctx.ret and leg == "out") else None,
            )
            for trip in trips:
                trip["leg"] = leg
                trip["booking_url"] = url
            trips.sort(key=lambda t: (t["price"], t["duration_min"]))
            legs[leg] = {"date": day.isoformat(), "trips": trips, "booking_url": url}

    def best_by_company(trips: list[dict]) -> dict:
        best: dict[str, dict] = {}
        for trip in trips:
            current = best.get(trip["company"])
            if not current or trip["price"] < current["price"]:
                best[trip["company"]] = trip
        return best

    out_best = best_by_company(legs.get("out", {}).get("trips", []))
    ret_best = best_by_company(legs.get("ret", {}).get("trips", []))
    companies = []
    for name in sorted(set(out_best) | set(ret_best)):
        out = out_best.get(name)
        ret = ret_best.get(name)
        total = round((out["price"] if out else 0) + (ret["price"] if ret else 0), 2)
        companies.append(
            {
                "name": name,
                "service": (out or ret)["service"],
                "stops": min((out or ret)["stops"], (ret or out)["stops"]),
                "out": out,
                "ret": ret,
                "total_per_person": total if (out and (ret or not ctx.ret)) else None,
                "logo": (out or ret).get("logo"),
            }
        )
    companies.sort(key=lambda c: (c["total_per_person"] if c["total_per_person"] is not None else 1e9))

    cheapest_out = legs.get("out", {}).get("trips", [None])[0] if legs.get("out", {}).get("trips") else None
    cheapest_ret = legs.get("ret", {}).get("trips", [None])[0] if legs.get("ret", {}).get("trips") else None
    total_per_person = None
    if cheapest_out and (cheapest_ret or not ctx.ret):
        total_per_person = round(
            cheapest_out["price"] + (cheapest_ret["price"] if cheapest_ret else 0), 2
        )
    pax = ctx.adults + ctx.children + ctx.infants
    result = {
        "query": query,
        "source": {
            "name": "ClickBus",
            "live": True,
            "ms": int((time.time() - started) * 1000),
            "updated_at": datetime.now().strftime("%H:%M"),
            "count": len(legs.get("out", {}).get("trips", []))
            + len(legs.get("ret", {}).get("trips", [])),
        },
        "legs": legs,
        "companies": companies,
        "summary": {
            "cheapest_out": cheapest_out,
            "cheapest_ret": cheapest_ret,
            "total_per_person": total_per_person,
            "total_family": round(total_per_person * pax, 2) if total_per_person else None,
            "pax": pax,
        },
        "notes": [
            "Valores por pessoa, ida e volta vendidas separadamente pela ClickBus.",
            "Crianças podem ter tarifa própria no checkout (idade e documento são informados lá).",
        ],
        "warnings": warnings,
        "cached": False,
    }
    _CACHE[key] = (time.time(), result)
    return result


def compare_search(payload: dict) -> dict:
    """Todas as fontes ao mesmo tempo, numa tabela única de empresa + preço."""
    ctx, query = build_context(payload)
    key = "cmp|" + _cache_key(query)
    cached = _CACHE.get(key)
    if cached and time.time() - cached[0] < 300 and not payload.get("refresh"):
        result = dict(cached[1])
        result["cached"] = True
        return result

    result = aggregator.compare(ctx, query)
    result["cached"] = False
    _CACHE[key] = (time.time(), result)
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


TRIP_DEFAULTS = {
    "origin": "belo-horizonte-mg",
    "destination": "joinville-sc",
    "depart": "",
    "ret": "",
    "adults": 2,
    "children": 1,
    "infants": 0,
    "ages": "4",
    "period": "any",
}

PERIODS = {"any": "Qualquer horário", "morning": "Manhã", "afternoon": "Tarde", "night": "Noite"}


def _store_key(key: str) -> str:
    """Nome da chave em data/settings.json (a volta usa trip_return)."""
    return "trip_return" if key == "ret" else f"trip_{key}"


def _trip() -> dict:
    """Viagem do painel: origem, destino, datas, passageiros e horário preferido."""
    from . import settings as settings_store

    saved = settings_store.load()
    trip = dict(TRIP_DEFAULTS)
    for key in ("origin", "destination", "ages", "period"):
        value = saved.get(_store_key(key))
        if isinstance(value, str) and value.strip():
            trip[key] = value.strip()
    for key in ("adults", "children", "infants"):
        try:
            trip[key] = int(saved.get(_store_key(key), trip[key]))
        except (TypeError, ValueError):
            pass
    for key in ("depart", "ret"):
        try:
            trip[key] = date.fromisoformat(str(saved.get(_store_key(key), ""))).isoformat()
        except ValueError:
            pass

    if not data.city_by_id(trip["origin"]):
        trip["origin"] = TRIP_DEFAULTS["origin"]
    if not data.city_by_id(trip["destination"]) or trip["destination"] == trip["origin"]:
        trip["destination"] = TRIP_DEFAULTS["destination"]
    if trip["destination"] == trip["origin"]:
        trip["destination"] = TRIP_DEFAULTS["destination"]
    if trip["ret"] < trip["depart"]:
        trip["ret"] = trip["depart"]
    trip["adults"] = min(max(trip["adults"], 1), 9)
    trip["children"] = min(max(trip["children"], 0), 9)
    trip["infants"] = min(max(trip["infants"], 0), 4)
    if trip["adults"] + trip["children"] + trip["infants"] > 9:
        trip["children"] = max(0, 9 - trip["adults"] - trip["infants"])
    if trip["period"] not in PERIODS:
        trip["period"] = "any"

    ages = [int(part) for part in trip["ages"].replace(";", ",").replace(" ", ",").split(",") if part.strip().isdigit()]
    ages = [age for age in ages if 0 <= age <= 17][: trip["children"]]
    trip["ages"] = ",".join(str(age) for age in ages)

    # sem datas salvas: sugere uma viagem daqui a 45 dias, com 15 dias de duração
    if not trip["depart"] or not trip["ret"]:
        depart = date.today() + timedelta(days=45)
        trip["depart"] = depart.isoformat()
        trip["ret"] = (depart + timedelta(days=15)).isoformat()
    if date.fromisoformat(trip["depart"]) < date.today():
        trip["depart"] = date.today().isoformat()
    return trip


def set_trip(payload: dict) -> dict:
    """Valida e salva a viagem escolhida no painel."""
    from . import settings as settings_store

    current = _trip()
    next_trip = dict(current)

    if "depart" in payload or "ret" in payload:
        depart = _parse_date(payload.get("depart") or current["depart"], "ida")
        ret = _parse_date(payload.get("ret") or current["ret"], "volta")
        if ret < depart:
            raise QueryError("A volta precisa ser depois da ida.")
        next_trip["depart"], next_trip["ret"] = depart.isoformat(), ret.isoformat()

    if "origin" in payload or "destination" in payload:
        origin = data.city_by_id(str(payload.get("origin") or current["origin"]))
        destination = data.city_by_id(str(payload.get("destination") or current["destination"]))
        if not origin:
            raise QueryError("Escolha a cidade de origem na lista.")
        if not destination:
            raise QueryError("Escolha a cidade de destino na lista.")
        if origin["id"] == destination["id"]:
            raise QueryError("Origem e destino precisam ser diferentes.")
        next_trip["origin"], next_trip["destination"] = origin["id"], destination["id"]

    for key, minimum, maximum in (("adults", 1, 9), ("children", 0, 9), ("infants", 0, 4)):
        if key in payload:
            next_trip[key] = _parse_int(payload.get(key), key, minimum, maximum)

    if "ages" in payload:
        raw = payload.get("ages") or ""
        if isinstance(raw, (list, tuple)):
            raw = ",".join(str(part) for part in raw)
        raw = str(raw)
        ages = [int(part) for part in raw.replace(";", ",").replace(" ", ",").split(",") if part.strip().isdigit()]
        ages = [age for age in ages if 0 <= age <= 17]
        if len(ages) != next_trip["children"]:
            raise QueryError("Informe a idade de cada criança (ex.: 4, 8).")
        next_trip["ages"] = ",".join(str(age) for age in ages)

    if "period" in payload:
        period = str(payload.get("period") or "any")
        if period not in PERIODS:
            raise QueryError("Horário inválido.")
        next_trip["period"] = period

    if next_trip["adults"] + next_trip["children"] + next_trip["infants"] > 9:
        raise QueryError("Máximo de 9 passageiros por busca.")

    if len([age for age in next_trip["ages"].split(",") if age]) != next_trip["children"]:
        next_trip["ages"] = ",".join(["10"] * next_trip["children"])

    settings_store.save({_store_key(key): value for key, value in next_trip.items()})
    return next_trip


def meta() -> dict:
    amadeus = providers.build_amadeus()
    today = date.today()
    trip = _trip()
    return {
        "today": today.isoformat(),
        "trip": trip,
        "periods": PERIODS,
        "defaults": {
            "origin": trip["origin"],
            "destination": trip["destination"],
            "depart": trip["depart"],
            "ret": trip["ret"],
            "adults": trip["adults"],
            "children": trip["children"],
            "infants": trip["infants"],
            "period": trip["period"],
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
