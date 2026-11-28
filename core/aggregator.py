"""Comparador: junta preços reais de várias empresas numa única tabela.

Fontes:
- ClickBus  -> ônibus, preços e horários reais por sentido.
- Google Voos -> voos reais (sem chave), ida e volta ou somente ida.
- Amadeus   -> voos reais quando há credenciais configuradas.
- Estimativa -> só entra quando uma fonte real falha, sempre marcada como tal.

Cada linha devolvida já traz o link da empresa com origem, destino, datas e
passageiros preenchidos. A tela só precisa listar e abrir.
"""

from __future__ import annotations

import hashlib
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime

from . import airfares, clickbus, data, pricing, providers

MAX_BUS_PER_DIRECTION = 4
MAX_AIR = 5


def _leg(mode: str, carrier: str, origin: dict, destination: dict, item: dict) -> dict:
    if mode == "bus":
        origin_code, destination_code = origin["name"], destination["name"]
    else:
        origin_code = origin.get("air") or origin["name"]
        destination_code = destination.get("air") or destination["name"]
    return {
        "mode": mode,
        "carrier": carrier,
        "origin_code": origin_code,
        "destination_code": destination_code,
        "origin_label": origin["label"],
        "destination_label": destination["label"],
        "depart_at": item["depart_at"],
        "arrive_at": item["arrive_at"],
        "duration_min": item["duration_min"],
        "stops": item.get("stops", 0),
        "number": item.get("number"),
    }


def _row(
    *,
    mode: str,
    provider: str,
    company: str,
    price: float,
    ctx: providers.SearchContext,
    out: dict,
    ret: dict | None,
    booking_url: str,
    direction: str,
    fare_label: str = "",
    service: str = "",
    seats_left: int | None = None,
    logo: str = "",
    connections: list | None = None,
    live: bool = True,
) -> dict:
    pax = ctx.adults + ctx.children + ctx.infants
    total = pricing.family_total(mode, price, ctx.adults, ctx.children, ctx.infants)
    raw = f"{provider}{company}{out['depart_at']}{price}{direction}"
    row = {
        "id": hashlib.sha1(raw.encode()).hexdigest()[:12],
        "mode": mode,
        "provider": provider,
        "source": provider,
        "company": company,
        "is_estimate": not live,
        "live": live,
        "currency": pricing.CURRENCY,
        "price_adult": round(price, 2),
        "total_family": round(total, 2),
        "out": out,
        "ret": ret,
        "booking_url": booking_url,
        "fare_label": fare_label,
        "seats_left": seats_left,
        "direction": direction,
        "service": service,
        "logo": logo,
        "connections": connections or [],
        "duration_label": pricing.format_duration(
            out["duration_min"] + (ret["duration_min"] if ret else 0)
        ),
        "pax": pax,
    }
    return row


def _pick_air(items: list[dict], limit: int) -> list[dict]:
    """Até `limit` voos, começando pelas companhias mais baratas."""
    cheapest: dict[tuple, dict] = {}
    for item in items:
        key = (item["company"], item["depart_at"])
        current = cheapest.get(key)
        if current is None or item["price"] < current["price"]:
            cheapest[key] = item

    ordered = sorted(cheapest.values(), key=lambda item: item["price"])
    picked: list[dict] = []
    companies: set[str] = set()
    for item in ordered:
        if len(picked) >= limit:
            break
        if item["company"] in companies:
            continue
        companies.add(item["company"])
        picked.append(item)
    counts: dict[str, int] = {}
    for item in picked:
        counts[item["company"]] = counts.get(item["company"], 0) + 1
    for item in ordered:
        if len(picked) >= limit:
            break
        if item in picked or counts.get(item["company"], 0) >= 2:
            continue
        counts[item["company"]] = counts.get(item["company"], 0) + 1
        picked.append(item)
    return picked[:limit]


def _pick_trips(trips: list[dict], limit: int) -> list[dict]:
    """Escolhe até `limit` viagens variando as viações.

    A ClickBus devolve dezenas de variações da mesma viagem (classes de
    poltrona). Ficamos com a mais barata de cada partida e garantimos espaço
    para viações diferentes antes de completar com as mais baratas.
    """
    cheapest: dict[tuple, dict] = {}
    for trip in trips:
        key = (trip["company"], trip["depart_at"])
        current = cheapest.get(key)
        if current is None or trip["price"] < current["price"]:
            cheapest[key] = trip

    ordered = sorted(cheapest.values(), key=lambda item: item["price"])
    picked: list[dict] = []
    carriers: set[str] = set()
    for trip in ordered:
        if len(picked) >= limit:
            break
        if trip["company"] in carriers:
            continue
        carriers.add(trip["company"])
        picked.append(trip)
    for trip in ordered:
        if len(picked) >= limit:
            break
        if trip not in picked:
            picked.append(trip)
    return picked[:limit]


def _bus_rows(
    ctx: providers.SearchContext,
    query: dict,
    trips_out: list[dict],
    trips_ret: list[dict],
) -> list[dict]:
    rows: list[dict] = []
    for direction, trips, origin, destination, day in (
        ("out", trips_out, ctx.origin, ctx.destination, ctx.depart),
        ("ret", trips_ret, ctx.destination, ctx.origin, ctx.ret),
    ):
        if not trips:
            continue
        if direction == "out":
            url = clickbus.booking_url(
                ctx.origin,
                ctx.destination,
                ctx.depart.isoformat(),
                ctx.ret.isoformat() if ctx.ret else None,
            )
        else:
            # trecho de volta: o site precisa abrir no sentido inverso
            url = clickbus.booking_url(
                ctx.destination,
                ctx.origin,
                day.isoformat(),
            )
        for trip in _pick_trips(trips, MAX_BUS_PER_DIRECTION):
            carrier = trip["company"]
            out_leg = _leg("bus", carrier, origin, destination, trip)
            rows.append(
                _row(
                    mode="bus",
                    provider="ClickBus",
                    company=carrier,
                    price=trip["price"],
                    ctx=ctx,
                    out=out_leg,
                    ret=None,
                    booking_url=url,
                    direction=direction,
                    fare_label="ida" if direction == "out" else "volta",
                    service=trip.get("service") or "",
                    seats_left=trip.get("seats_left"),
                    logo=trip.get("logo") or "",
                    connections=trip.get("connections"),
                )
            )
    return rows


def _air_rows(
    ctx: providers.SearchContext,
    query: dict,
    air_items: list[dict],
    live: bool,
) -> list[dict]:
    rows: list[dict] = []
    url = airfares.booking_url(
        ctx.origin.get("air") or "",
        ctx.destination.get("air") or "",
        ctx.depart.isoformat(),
        ctx.ret.isoformat() if ctx.ret else None,
        adults=ctx.adults,
        children=ctx.children,
        infants=ctx.infants,
    )
    for item in _pick_air(air_items, MAX_AIR):
        out_leg = _leg("air", item.get("company") or "Voo", ctx.origin, ctx.destination, item)
        rows.append(
            _row(
                mode="air",
                provider=item.get("provider") or "Google Voos",
                company=item.get("company") or "Voo",
                price=item["price"],
                ctx=ctx,
                out=out_leg,
                ret=None,
                booking_url=item.get("booking_url") or url,
                direction="round" if ctx.ret else "oneway",
                fare_label="ida e volta" if ctx.ret else "somente ida",
                service=item.get("service") or "voo",
                live=live,
            )
        )
    return rows


def _estimate_rows(ctx: providers.SearchContext, mode: str) -> list[dict]:
    output = providers.search_estimate(ctx, mode)
    rows = []
    for offer in output.offers[:3]:
        item = offer.to_dict()
        item["company"] = item["out"]["carrier"]
        item["source"] = "Estimativa"
        item["direction"] = "round" if ctx.ret else "oneway"
        item["service"] = "simulação"
        item["provider"] = "Estimativa"
        item["live"] = False
        item["is_estimate"] = True
        item["seats_left"] = None
        item["logo"] = ""
        item["connections"] = []
        item["pax"] = ctx.adults + ctx.children + ctx.infants
        rows.append(item)
    return rows


def _best_leg(rows: list[dict], direction: str) -> dict | None:
    options = [r for r in rows if r["direction"] == direction and not r["is_estimate"]]
    if not options:
        options = [r for r in rows if r["direction"] == direction]
    return min(options, key=lambda r: r["total_family"]) if options else None


def _short(row: dict | None) -> dict | None:
    if not row:
        return None
    return {
        "company": row["company"],
        "price": row["price_adult"],
        "total_family": row["total_family"],
        "depart_at": row["out"]["depart_at"],
        "arrive_at": row["out"]["arrive_at"],
        "duration_min": row["out"]["duration_min"],
        "stops": row["out"]["stops"],
        "booking_url": row["booking_url"],
        "direction": row["direction"],
    }


def compare(ctx: providers.SearchContext, query: dict) -> dict:
    started = datetime.now()
    warnings: list[str] = []
    sources: list[dict] = []
    rows: list[dict] = []

    want_bus = "bus" in query["modes"]
    want_air = "air" in query["modes"]

    trips_out: list[dict] = []
    trips_ret: list[dict] = []
    air_items: list[dict] = []
    bus_error = air_error = None
    bus_ms = air_ms = 0

    def fetch_bus():
        client = clickbus.ClickBus()
        errors: list[str] = []
        out: list[dict] = []
        ret: list[dict] = []
        try:
            out = client.search(ctx.origin, ctx.destination, ctx.depart)
        except Exception as exc:
            errors.append(f"ida: {exc}")
        if ctx.ret:
            try:
                ret = client.search(ctx.destination, ctx.origin, ctx.ret)
            except Exception as exc:
                errors.append(f"volta: {exc}")
        return out, ret, errors

    def fetch_air():
        return airfares.search_leg(
            ctx.origin.get("air") or "",
            ctx.destination.get("air") or "",
            ctx.depart.isoformat(),
            ctx.ret.isoformat() if ctx.ret else None,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = {}
        if want_bus:
            futures["bus"] = pool.submit(fetch_bus)
        if want_air:
            futures["air"] = pool.submit(fetch_air)

        if "bus" in futures:
            tick = datetime.now()
            try:
                trips_out, trips_ret, bus_errors = futures["bus"].result()
                if bus_errors:
                    bus_error = "; ".join(bus_errors)
                    warnings.append(f"Ônibus (ClickBus): {bus_error}")
            except Exception as exc:
                bus_error = str(exc)
                warnings.append(f"Ônibus (ClickBus): {exc}")
            bus_ms = int((datetime.now() - tick).total_seconds() * 1000)

        if "air" in futures:
            tick = datetime.now()
            try:
                air_items = futures["air"].result()
            except Exception as exc:
                air_error = str(exc)
                warnings.append(f"Voos (Google Voos): {exc}")
            air_ms = int((datetime.now() - tick).total_seconds() * 1000)

    if want_bus:
        if trips_out or trips_ret:
            rows.extend(_bus_rows(ctx, query, trips_out, trips_ret))
            sources.append(
                {
                    "name": "ClickBus",
                    "mode": "bus",
                    "live": True,
                    "count": sum(1 for row in rows if row["provider"] == "ClickBus"),
                    "ms": bus_ms,
                    "detail": "preços e horários reais das viações",
                }
            )
        else:
            rows.extend(_estimate_rows(ctx, "bus"))
            sources.append(
                {
                    "name": "ClickBus",
                    "mode": "bus",
                    "live": False,
                    "count": 0,
                    "ms": bus_ms,
                    "detail": bus_error or "sem serviço para esta rota",
                }
            )

    if want_air:
        if air_items:
            rows.extend(_air_rows(ctx, query, air_items, live=True))
            sources.append(
                {
                    "name": "Google Voos",
                    "mode": "air",
                    "live": True,
                    "count": sum(1 for row in rows if row["provider"] == "Google Voos"),
                    "ms": air_ms,
                    "detail": "tarifas reais publicadas pelas companhias",
                }
            )
        else:
            # tenta a Amadeus antes de cair na estimativa
            amadeus = providers.build_amadeus()
            output = amadeus.search(ctx) if amadeus.configured else providers.ProviderOutput()
            if output.offers:
                for offer in output.offers[:MAX_AIR]:
                    item = offer.to_dict()
                    item["company"] = item["out"]["carrier"]
                    item["source"] = "Amadeus"
                    item["direction"] = "round" if ctx.ret else "oneway"
                    item["provider"] = "Amadeus"
                    item["service"] = "voo"
                    item["live"] = True
                    item["is_estimate"] = False
                    item["logo"] = ""
                    item["connections"] = []
                    item["pax"] = ctx.adults + ctx.children + ctx.infants
                    rows.append(item)
                sources.append(
                    {
                        "name": "Amadeus",
                        "mode": "air",
                        "live": True,
                        "count": sum(1 for row in rows if row["provider"] == "Amadeus"),
                        "ms": 0,
                        "detail": "tarifas reais",
                    }
                )
            else:
                rows.extend(_estimate_rows(ctx, "air"))
                sources.append(
                    {
                        "name": "Google Voos",
                        "mode": "air",
                        "live": False,
                        "count": 0,
                        "ms": air_ms,
                        "detail": air_error or "sem tarifas para esta data",
                    }
                )

    if not rows:
        raise RuntimeError("Nenhuma opção encontrada para esta combinação.")

    rows.sort(key=lambda r: (r["is_estimate"], r["total_family"]))

    # melhores combinações por modo
    bus_rows = [r for r in rows if r["mode"] == "bus" and not r["is_estimate"]]
    air_rows = [r for r in rows if r["mode"] == "air" and not r["is_estimate"]]
    bus_out = _best_leg(bus_rows, "out")
    bus_ret = _best_leg(bus_rows, "ret")
    air_best = min(air_rows, key=lambda r: r["total_family"]) if air_rows else None

    combos = []
    if bus_out and (bus_ret or not ctx.ret):
        per_person = bus_out["price_adult"] + (bus_ret["price_adult"] if bus_ret else 0)
        combos.append(
            {
                "mode": "bus",
                "provider": "ClickBus",
                "per_person": round(per_person, 2),
                "total_family": round(
                    pricing.family_total("bus", per_person, ctx.adults, ctx.children, ctx.infants), 2
                ),
                "out": _short(bus_out),
                "ret": _short(bus_ret),
                "row_id": bus_out["id"],
            }
        )
    if air_best:
        combos.append(
            {
                "mode": "air",
                "provider": air_best["provider"],
                "per_person": air_best["price_adult"],
                "total_family": air_best["total_family"],
                "out": _short(air_best),
                "ret": None,
                "row_id": air_best["id"],
            }
        )

    combos.sort(key=lambda c: c["total_family"])
    cheapest = combos[0] if combos else None
    if not cheapest and rows:
        first = rows[0]
        cheapest = {
            "mode": first["mode"],
            "provider": first["provider"],
            "per_person": first["price_adult"],
            "total_family": first["total_family"],
            "out": _short(first),
            "ret": None,
            "row_id": first["id"],
        }

    result = {
        "query": query,
        "rows": rows,
        "offers": rows,  # compatibilidade com chat, alertas e exportação
        "combos": combos,
        "sources": sources,
        "warnings": list(dict.fromkeys(warnings)),
        "notes": [s["detail"] for s in sources if s.get("detail")],
        "summary": {
            "count": len(rows),
            "cheapest": cheapest["total_family"] if cheapest else None,
            "cheapest_currency": pricing.CURRENCY,
            "cheapest_carrier": cheapest["out"]["company"] if cheapest and cheapest["out"] else "",
            "live": any(s["live"] for s in sources),
            "cheapest_combo": cheapest,
            "bus": {
                "out": _short(bus_out),
                "ret": _short(bus_ret),
                "per_person": round(
                    (bus_out["price_adult"] if bus_out else 0)
                    + (bus_ret["price_adult"] if bus_ret else 0),
                    2,
                )
                if bus_out
                else None,
            }
            if bus_rows
            else None,
            "air": _short(air_best),
        },
        "pricing_rules": {m: pricing.FAMILY_RULES[m]["label"] for m in ("air", "bus")},
        "elapsed_ms": int((datetime.now() - started).total_seconds() * 1000),
        "updated_at": datetime.now().strftime("%H:%M"),
    }
    return result
