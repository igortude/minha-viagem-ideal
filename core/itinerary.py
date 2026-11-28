"""Monta o roteiro dia a dia: lugares reais + clima + distâncias + IA."""

from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timedelta

from . import data, llm, places, routing, settings as settings_store, storage, weather

LANGS = ("pt", "en", "es")
PACE = {
    "leve": {"attractions": 2, "start": "10:00", "label": {"pt": "leve", "en": "relaxed", "es": "ligero"}},
    "equilibrado": {"attractions": 3, "start": "09:00", "label": {"pt": "equilibrado", "en": "balanced", "es": "equilibrado"}},
    "intenso": {"attractions": 4, "start": "08:30", "label": {"pt": "intenso", "en": "packed", "es": "intenso"}},
}

T = {
    "pt": {
        "day": "Dia", "morning": "Manhã", "afternoon": "Tarde", "evening": "Noite",
        "lunch": "Almoço", "dinner": "Jantar", "free": "Tempo livre",
        "walk": "a pé", "drive": "de carro", "from_lodging": "da hospedagem",
        "tickets": "Entradas", "food": "Alimentação", "transport": "Deslocamentos",
        "total": "Total estimado", "per_person": "por pessoa", "estimate": "estimativa",
        "weather": "Clima", "not_included": "Não inclui passagens nem hospedagem",
        "empty_day": "Dia livre para descansar ou repetir o que mais gostou.",
        "tips": "Dicas", "budget_left": "Sobra do orçamento",
        "over_budget": "Acima do orçamento em",
        "day_title": "Dia {n} · {theme}",
    },
    "en": {
        "day": "Day", "morning": "Morning", "afternoon": "Afternoon", "evening": "Evening",
        "lunch": "Lunch", "dinner": "Dinner", "free": "Free time",
        "walk": "on foot", "drive": "by car", "from_lodging": "from your stay",
        "tickets": "Tickets", "food": "Food", "transport": "Local transport",
        "total": "Estimated total", "per_person": "per person", "estimate": "estimate",
        "weather": "Weather", "not_included": "Flights and lodging not included",
        "empty_day": "A free day to rest or revisit your favourite spot.",
        "tips": "Tips", "budget_left": "Budget left",
        "over_budget": "Over budget by",
        "day_title": "Day {n} · {theme}",
    },
    "es": {
        "day": "Día", "morning": "Mañana", "afternoon": "Tarde", "evening": "Noche",
        "lunch": "Almuerzo", "dinner": "Cena", "free": "Tiempo libre",
        "walk": "a pie", "drive": "en coche", "from_lodging": "desde el alojamiento",
        "tickets": "Entradas", "food": "Comida", "transport": "Desplazamientos",
        "total": "Total estimado", "per_person": "por persona", "estimate": "estimación",
        "weather": "Clima", "not_included": "No incluye vuelos ni alojamiento",
        "empty_day": "Día libre para descansar o repetir lo que más te gustó.",
        "tips": "Consejos", "budget_left": "Presupuesto restante",
        "over_budget": "Por encima del presupuesto en",
        "day_title": "Día {n} · {theme}",
    },
}


class ItineraryError(RuntimeError):
    pass


# --------------------------------------------------------------------------
def _parse_date(value) -> date:
    try:
        return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()
    except (ValueError, TypeError) as exc:
        raise ItineraryError("Data inválida. Use o formato AAAA-MM-DD.") from exc


def _date_range(arrive: date, leave: date) -> list[date]:
    if leave < arrive:
        raise ItineraryError("A volta precisa ser depois da chegada.")
    total = (leave - arrive).days + 1
    if total > 21:
        total = 21
    return [arrive + timedelta(days=i) for i in range(total)]


def _centroid(points: list[dict]) -> tuple[float, float]:
    lat = sum(p["lat"] for p in points) / len(points)
    lon = sum(p["lon"] for p in points) / len(points)
    return lat, lon


def _nearest_order(points: list[dict], start: tuple[float, float]) -> list[dict]:
    remaining = list(points)
    ordered: list[dict] = []
    cursor = start
    while remaining:
        nxt = min(remaining, key=lambda p: places.haversine_km(cursor, (p["lat"], p["lon"])))
        remaining.remove(nxt)
        ordered.append(nxt)
        cursor = (nxt["lat"], nxt["lon"])
    return ordered


def _cluster(attractions: list[dict], days: int, per_day: int, base: tuple[float, float]) -> list[list[dict]]:
    pool = list(attractions)
    groups: list[list[dict]] = []
    for _ in range(days):
        if not pool:
            groups.append([])
            continue
        seed = pool.pop(0)
        group = [seed]
        center = (seed["lat"], seed["lon"])
        while pool and len(group) < per_day:
            candidate = min(pool, key=lambda p: places.haversine_km(center, (p["lat"], p["lon"])))
            if places.haversine_km(center, (candidate["lat"], candidate["lon"])) > 6:
                break
            pool.remove(candidate)
            group.append(candidate)
            center = _centroid(group)
        groups.append(group)
    return groups


def _pick_food(food: list[dict], near: tuple[float, float], used: set[str], max_km: float, want: str) -> dict | None:
    options = []
    for item in food:
        if item["id"] in used:
            continue
        if want == "cafe" and item["category"] != "cafe":
            continue
        if want == "restaurant" and item["category"] in ("bar", "sorvete"):
            continue
        distance = places.haversine_km(near, (item["lat"], item["lon"]))
        if distance > max_km:
            continue
        penalty = 0.0 if item["category"] == "restaurante" else 1.6
        if item["category"] in ("sorvete", "cafe"):
            penalty += 0.6
        options.append((distance - item.get("score", 0) * 0.4 + penalty, item))
    if not options:
        return None
    options.sort(key=lambda pair: pair[0])
    chosen = options[0][1]
    used.add(chosen["id"])
    return chosen


def _iso(value: date) -> str:
    return value.isoformat()


def _money(value: float) -> str:
    text = f"{value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {text}"


# --------------------------------------------------------------------------
def _narrate(itin: dict, lang: str) -> dict | None:
    """Pede à IA títulos e dicas. Nunca deixa a IA inventar lugares."""
    store = settings_store.load()
    provider = settings_store.provider(store)
    if provider == "none":
        return None

    skeleton = {
        "city": itin["city"]["label"],
        "arrive": itin["arrive"],
        "leave": itin["leave"],
        "travelers": itin["party"],
        "pace": itin["pace"],
        "days": [
            {
                "n": index + 1,
                "date": day["date"],
                "weather": (day.get("weather") or {}).get("label"),
                "stops": [s["name"] for s in day["stops"]],
                "food": [f["name"] for f in day["food"]],
            }
            for index, day in enumerate(itin["days"])
        ],
    }
    language = {"pt": "português do Brasil", "en": "English", "es": "español"}.get(lang, "português do Brasil")
    messages = [
        {
            "role": "system",
            "content": (
                f"Você é um planejador de viagens brasileiro escrevendo em {language}. "
                "Use SOMENTE os lugares listados. Nunca invente nomes, preços ou horários. "
                "Responda apenas com JSON."
            ),
        },
        {
            "role": "user",
            "content": (
                "Crie um guia curto e acolhedor para esta viagem em família. "
                "Devolva JSON com as chaves: intro (2 frases), "
                "days (lista com n, title (máx 6 palavras) e summary (2 frases)), "
                "tips (lista de 4 dicas práticas considerando crianças).\n\n"
                + json.dumps(skeleton, ensure_ascii=False)
            ),
        },
    ]
    try:
        raw, _provider = llm.chat_auto(store, messages, json_mode=True)
        parsed = _parse_json(raw)
    except Exception:
        return None
    return parsed if isinstance(parsed, dict) else None


def _parse_json(text: str) -> dict | None:
    text = (text or "").strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        return json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None


# --------------------------------------------------------------------------
def build(payload: dict, lang: str = "pt") -> dict:
    lang = lang if lang in LANGS else "pt"
    city = data.BY_ID.get(payload.get("city_id") or "")
    if not city:
        raise ItineraryError("Escolha a cidade de destino.")

    arrive = _parse_date(payload.get("arrive"))
    leave = _parse_date(payload.get("leave") or payload.get("arrive"))
    dates = _date_range(arrive, leave)

    adults = max(1, min(int(payload.get("adults") or 2), 9))
    children = max(0, min(int(payload.get("children") or 0), 9))
    infants = max(0, min(int(payload.get("infants") or 0), adults))
    pax_paid = adults + children * 0.5

    base = {"lat": city["lat"], "lon": city["lon"], "label": city["label"], "kind": "cidade"}
    lodging_query = (payload.get("lodging_query") or "").strip()
    lodging = payload.get("lodging") or {}
    if lodging.get("lat") and lodging.get("lon"):
        base = {
            "lat": float(lodging["lat"]),
            "lon": float(lodging["lon"]),
            "label": lodging.get("label") or "hospedagem",
            "kind": "hospedagem",
        }
    elif lodging_query:
        found = places.geocode(f"{lodging_query}, {city['label']}")
        if found:
            base = {"lat": found["lat"], "lon": found["lon"], "label": found["label"], "kind": "hospedagem"}
        else:
            raise ItineraryError(
                "Não achei esse endereço de hospedagem. Tente incluir a cidade, ex.: “Rua das Flores 100, Joinville”."
            )

    radius = float(payload.get("max_km") or 8)
    interests = payload.get("interests") or []
    found = places.pois_near(base["lat"], base["lon"], radius, interests)
    attractions = [p for p in found["attractions"] if p.get("name")]
    food = [p for p in found["food"] if p.get("name")]
    exclude = set(payload.get("exclude_categories") or [])
    if exclude:
        attractions = [p for p in attractions if p["category"] not in exclude]
        food = [p for p in food if p["category"] not in exclude]
    if payload.get("free_only"):
        attractions = [p for p in attractions if not p.get("price_per_person")]
    if not attractions:
        raise ItineraryError(
            "Não encontrei pontos turísticos nesse raio. Aumente a distância máxima e tente de novo."
        )

    pace_key = payload.get("pace") if payload.get("pace") in PACE else "equilibrado"
    pace = PACE[pace_key]
    per_day = max(1, pace["attractions"] - (1 if infants or (children and len(dates) <= 2) else 0))

    groups = _cluster(attractions, len(dates), per_day, (base["lat"], base["lon"]))
    store = settings_store.load()
    forecast = (
        weather.forecast(
            base["lat"], base["lon"],
            store.get("weather_provider") or "open-meteo",
            store.get("openweather_key") or "",
        )
        if payload.get("with_weather", True)
        else {}
    )

    used_food: set[str] = set()
    days: list[dict] = []
    totals = {"tickets": 0.0, "food": 0.0, "transport": 0.0}
    total_km = 0.0

    for index, (day_date, group) in enumerate(zip(dates, groups)):
        stops = _nearest_order(group, (base["lat"], base["lon"])) if group else []
        centroid = _centroid(stops) if stops else (base["lat"], base["lon"])

        timeline: list[dict] = []
        cursor = (base["lat"], base["lon"])
        clock = _minutes(pace["start"])
        day_km = 0.0
        day_tickets = 0.0

        for stop_index, poi in enumerate(stops):
            journey = routing.leg(cursor, (poi["lat"], poi["lon"]), "foot")
            if journey["km"] > 2.6:
                journey = routing.leg(cursor, (poi["lat"], poi["lon"]), "driving")
            clock += journey["minutes"]
            day_km += journey["km"]
            if poi["price_per_person"]:
                day_tickets += poi["price_per_person"] * pax_paid
            period = "morning" if stop_index == 0 else "afternoon" if stop_index < per_day else "evening"
            timeline.append(
                {
                    "kind": "poi",
                    "time": _hhmm(clock),
                    "period": period,
                    "name": poi["name"],
                    "category": poi["category"],
                    "category_label": poi["category_label"],
                    "lat": poi["lat"],
                    "lon": poi["lon"],
                    "price_per_person": poi["price_per_person"],
                    "price_is_estimate": poi["price_is_estimate"],
                    "map_url": poi["map_url"],
                    "journey": journey,
                    "stay_min": 75 if stop_index == 0 else 90,
                }
            )
            clock += 75 if stop_index == 0 else 90
            cursor = (poi["lat"], poi["lon"])

        # almoço perto do roteiro, jantar perto de onde dorme
        lunch = _pick_food(food, centroid, used_food, 1.8, "restaurant")
        dinner = _pick_food(food, (base["lat"], base["lon"]), used_food, 2.2, "restaurant")
        day_food = 0.0
        if lunch:
            timeline.append(
                {
                    "kind": "food", "time": "12:30", "period": "lunch", "name": lunch["name"],
                    "category": lunch["category"], "category_label": lunch["category_label"],
                    "lat": lunch["lat"], "lon": lunch["lon"],
                    "price_per_person": lunch["price_per_person"],
                    "price_is_estimate": lunch["price_is_estimate"],
                    "map_url": lunch["map_url"], "journey": None, "stay_min": 60,
                }
            )
            day_food += lunch["price_per_person"] * pax_paid
        if dinner:
            timeline.append(
                {
                    "kind": "food", "time": "19:30", "period": "dinner", "name": dinner["name"],
                    "category": dinner["category"], "category_label": dinner["category_label"],
                    "lat": dinner["lat"], "lon": dinner["lon"],
                    "price_per_person": dinner["price_per_person"],
                    "price_is_estimate": dinner["price_is_estimate"],
                    "map_url": dinner["map_url"], "journey": None, "stay_min": 75,
                }
            )
            day_food += dinner["price_per_person"] * pax_paid

        timeline.sort(key=lambda item: item["time"])
        day_transport = round(day_km * 2.6, 2) if day_km > 3.5 else 0.0
        totals["tickets"] += day_tickets
        totals["food"] += day_food
        totals["transport"] += day_transport
        total_km += day_km

        weather_info = forecast.get(_iso(day_date))
        days.append(
            {
                "n": index + 1,
                "date": _iso(day_date),
                "weekday": _weekday(day_date, lang),
                "stops": stops,
                "food": [f for f in (lunch, dinner) if f],
                "timeline": timeline,
                "km": round(day_km, 1),
                "transport_cost": day_transport,
                "tickets_cost": round(day_tickets, 2),
                "food_cost": round(day_food, 2),
                "weather": {
                    **_describe_weather(weather_info, lang),
                    "tmax": (weather_info or {}).get("tmax"),
                    "tmin": (weather_info or {}).get("tmin"),
                    "rain": (weather_info or {}).get("rain"),
                    "source": (weather_info or {}).get("source"),
                }
                if weather_info
                else None,
            }
        )

    totals = {k: round(v, 2) for k, v in totals.items()}
    grand_total = round(sum(totals.values()), 2)
    budget = payload.get("budget_total")
    budget = float(budget) if budget not in (None, "", 0) else None

    itin = {
        "id": uuid.uuid4().hex[:12],
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "lang": lang,
        "city": {"id": city["id"], "name": city["name"], "label": city["label"], "lat": city["lat"], "lon": city["lon"]},
        "arrive": _iso(arrive),
        "leave": _iso(leave),
        "nights": max(0, (leave - arrive).days),
        "party": {"adults": adults, "children": children, "infants": infants},
        "base": base,
        "pace": pace_key,
        "interests": interests,
        "days": days,
        "totals": {**totals, "grand": grand_total, "currency": "BRL"},
        "budget": {"total": budget, "left": round(budget - grand_total, 2) if budget else None},
        "request": {
            "city_id": city["id"],
            "arrive": _iso(arrive),
            "leave": _iso(leave),
            "adults": adults,
            "children": children,
            "infants": infants,
            "interests": interests,
            "max_km": radius,
            "pace": pace_key,
            "budget_total": budget,
            "lodging_query": lodging_query,
            "lodging": lodging if lodging.get("lat") else None,
        },
        "sources": {
            "places": found.get("provider", "osm"),
            "warning": found.get("warning"),
            "weather": "Open-Meteo" if forecast else None,
            "routes": "OSRM",
        },
        "links": _links(city, arrive, leave, adults + children, lang),
        "weather_links": weather.verify_links(city["label"]),
        "tips": [],
        "intro": None,
    }

    narrative = _narrate(itin, lang)
    if narrative:
        itin["intro"] = (narrative.get("intro") or "").strip() or None
        itin["tips"] = [t for t in (narrative.get("tips") or []) if isinstance(t, str)][:6]
        by_day = {d.get("n"): d for d in narrative.get("days") or [] if isinstance(d, dict)}
        for day in days:
            extra = by_day.get(day["n"]) or {}
            day["title"] = (extra.get("title") or "").strip() or None
            day["summary"] = (extra.get("summary") or "").strip() or None

    for day in days:
        if not day.get("title"):
            day["title"] = _default_title(day, lang)
        if not day.get("summary"):
            day["summary"] = _default_summary(day, lang)

    if not itin["intro"]:
        itin["intro"] = _default_intro(itin, lang)
    if not itin["tips"]:
        itin["tips"] = _default_tips(itin, lang)

    storage.save_itinerary(itin)
    return itin


# --------------------------------------------------------------------------
def _minutes(hhmm: str) -> int:
    hours, minutes = hhmm.split(":")
    return int(hours) * 60 + int(minutes)


def _hhmm(total: int) -> str:
    total = max(0, min(total, 23 * 60 + 59))
    return f"{total // 60:02d}:{total % 60:02d}"


def _weekday(value: date, lang: str) -> str:
    names = {
        "pt": ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"],
        "en": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
        "es": ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"],
    }
    return names[lang][value.weekday()]


def _describe_weather(info: dict | None, lang: str) -> dict:
    if not info:
        return {}
    described = weather.describe(info.get("code"), lang)
    return {"code": info.get("code"), **described}


def _default_title(day: dict, lang: str) -> str:
    if not day["stops"]:
        return T[lang]["free"]
    return day["stops"][0]["category_label"]


def _num(value: float, lang: str) -> str:
    text = f"{float(value):.1f}".rstrip("0").rstrip(".")
    return text.replace(".", ",") if lang in ("pt", "es") else text


def _default_summary(day: dict, lang: str) -> str:
    if not day["stops"]:
        return T[lang]["empty_day"]
    names = ", ".join(stop["name"] for stop in day["stops"])
    km = day["km"]
    if lang == "en":
        return f"{names}. About {_num(km, lang)} km {T['en']['walk']}."
    if lang == "es":
        return f"{names}. Unos {_num(km, lang)} km {T['es']['walk']}."
    return f"{names}. Cerca de {_num(km, lang)} km a pé."


def _default_intro(itin: dict, lang: str) -> str:
    city = itin["city"]["name"]
    days = len(itin["days"])
    if lang == "en":
        return (
            f"{days} days in {city} planned around real places, shortest distances and time to rest. "
            "Prices marked as estimate are averages — confirm before buying."
        )
    if lang == "es":
        return (
            f"{days} días en {city} organizados con lugares reales, distancias cortas y tiempo para descansar. "
            "Los precios marcados como estimación son promedios: confirma antes de comprar."
        )
    return (
        f"{days} dias em {city} organizados com lugares reais, distâncias curtas e tempo para descansar. "
        "Os valores marcados como estimativa são médias — confirme antes de comprar."
    )


def _default_tips(itin: dict, lang: str) -> list[str]:
    kids = itin["party"]["children"] + itin["party"]["infants"]
    if lang == "en":
        tips = ["Book tickets online the day before to skip lines."]
        if kids:
            tips.append("Keep one lighter afternoon for the kids and bring water and a snack.")
        tips.append("Check opening hours on the official website on the morning of the visit.")
        tips.append("Walking routes assume you move at a calm pace; use a car if it rains.")
        return tips
    if lang == "es":
        tips = ["Compra las entradas online el día anterior para evitar filas."]
        if kids:
            tips.append("Deja una tarde más ligera para los niños y lleva agua y una merienda.")
        tips.append("Confirma el horario en el sitio oficial la mañana de la visita.")
        tips.append("Las rutas a pie suponen un ritmo tranquilo; usa coche si llueve.")
        return tips
    tips = ["Compre ingressos online na véspera para evitar fila."]
    if kids:
        tips.append("Deixe uma tarde mais leve para as crianças e leve água e um lanche.")
    tips.append("Confirme o horário de funcionamento no site oficial na manhã da visita.")
    tips.append("Os trajetos a pé consideram ritmo tranquilo; use carro se chover.")
    return tips


def _links(city: dict, arrive: date, leave: date, guests: int, lang: str) -> dict:
    from urllib.parse import quote

    dest = quote(f"{city['name']}, {city['region']}")
    checkin, checkout = arrive.isoformat(), leave.isoformat()
    return {
        "airbnb": (
            "https://www.airbnb.com.br/s/"
            f"{dest}/homes?checkin={checkin}&checkout={checkout}&adults={guests}"
        ),
        "booking": f"https://www.booking.com/searchresults.pt-br.html?ss={dest}&checkin={checkin}&checkout={checkout}&group_adults={guests}",
        "osm": f"https://www.openstreetmap.org/#map=13/{city['lat']:.4f}/{city['lon']:.4f}",
        "google_maps": f"https://www.google.com/maps/search/atra%C3%A7%C3%B5es+em+{dest}",
    }


# --------------------------------------------------------------------------
# Conversa: "esse passeio está caro, ache algo grátis"
# --------------------------------------------------------------------------
def refine(itin_id: str, instruction: str, lang: str | None = None) -> dict:
    original = storage.get_itinerary(itin_id)
    if not original:
        raise ItineraryError("Roteiro não encontrado.")
    instruction = (instruction or "").strip()
    if not instruction:
        raise ItineraryError("Escreva o que você quer mudar.")

    store = settings_store.load()
    provider = settings_store.provider(store)
    if provider == "none":
        raise ItineraryError("A IA está desligada. Abra as configurações para ajustar o roteiro por conversa.")

    lang = lang or original.get("lang") or "pt"
    context = {
        "city": original["city"]["label"],
        "dias": len(original["days"]),
        "pedido_original": original.get("request"),
        "roteiro": [
            {
                "dia": day["n"],
                "lugares": [i["name"] for i in day["timeline"]],
                "bairros": [i["category_label"] for i in day["timeline"]],
            }
            for day in original["days"]
        ],
    }
    messages = [
        {
            "role": "system",
            "content": (
                "Você ajusta roteiros de viagem. Responda SOMENTE com JSON, sem texto fora do JSON. "
                "Chaves aceitas: pace (leve|equilibrado|intenso), max_km (número), "
                "interests (lista entre cultura, natureza, gastronomia, família, noite), "
                "free_only (true/false), exclude_categories (lista de categorias como museu, parque, "
                "restaurante, bar, atracao), budget_total (número), message (1 frase em português). "
                "Só inclua as chaves que precisam mudar."
            ),
        },
        {
            "role": "user",
            "content": f"Roteiro atual: {json.dumps(context, ensure_ascii=False)}\n\nPedido do usuário: {instruction}",
        },
    ]
    raw, _provider = llm.chat_auto(store, messages, json_mode=True)
    overrides = _parse_json(raw) or {}
    payload = dict(original.get("request") or {})
    allowed = {"pace", "max_km", "interests", "free_only", "exclude_categories", "budget_total"}
    applied = {k: v for k, v in overrides.items() if k in allowed}
    payload.update(applied)
    if not applied:
        raise ItineraryError(
            "Não entendi o que mudar. Exemplos: “quero opções grátis”, “menos museus”, “dia mais leve”, “até 5 km”."
        )
    rebuilt = build(payload, lang)
    rebuilt["refined_from"] = itin_id
    rebuilt["refine_note"] = overrides.get("message")
    storage.save_itinerary(rebuilt)
    return rebuilt

