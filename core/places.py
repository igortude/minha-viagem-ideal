"""Lugares reais (atrações e restaurantes) com dois provedores gratuitos.

1. Geoapify  -> usado se houver chave (3.000 créditos/dia, rápido e estável)
2. OpenStreetMap (Overpass) -> padrão, sem chave

Os dados ficam em cache local por 7 dias; se o serviço cair, reaproveita
o último resultado conhecido em vez de mostrar a tela vazia.
"""

from __future__ import annotations

import json
import math
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from . import settings as settings_store
from . import storage

USER_AGENT = "MinhaViagemIdeal/1.0 (app pessoal; contato igortude@hotmail.com)"
NOMINATIM = "https://nominatim.openstreetmap.org/search"
GEOAPIFY_GEOCODE = "https://api.geoapify.com/v1/geocode/search"
GEOAPIFY_PLACES = "https://api.geoapify.com/v2/places"
GEOCODE_TTL = 60 * 60 * 24 * 60
POIS_TTL = 60 * 60 * 24 * 7
POIS_STALE_TTL = 60 * 60 * 24 * 120
EARTH_KM = 6371.0

OVERPASS_ENDPOINTS = (
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
)

# categoria -> (rótulo, grupo, preço típico por pessoa em BRL)
CATEGORY_INFO = {
    "atracao": ("Atração", "cultura", 20.0),
    "museu": ("Museu", "cultura", 30.0),
    "galeria": ("Galeria", "cultura", 20.0),
    "mirante": ("Mirante", "natureza", 0.0),
    "parque": ("Parque", "natureza", 0.0),
    "praia": ("Praia", "natureza", 0.0),
    "trilha": ("Trilha", "natureza", 0.0),
    "zoologico": ("Zoológico", "família", 45.0),
    "parque_tematico": ("Parque temático", "família", 110.0),
    "aquario": ("Aquário", "família", 60.0),
    "patrimonio": ("Patrimônio", "cultura", 0.0),
    "igreja": ("Igreja histórica", "cultura", 0.0),
    "mercado": ("Mercado público", "gastronomia", 0.0),
    "restaurante": ("Restaurante", "gastronomia", 60.0),
    "cafe": ("Café", "gastronomia", 25.0),
    "fast_food": ("Lanche rápido", "gastronomia", 30.0),
    "bar": ("Bar", "noite", 50.0),
    "sorvete": ("Sorveteria", "gastronomia", 15.0),
}
FOOD_CATEGORIES = {"restaurante", "cafe", "fast_food", "bar", "sorvete", "mercado"}
INTEREST_GROUPS = {
    "cultura": "cultura",
    "gastronomia": "gastronomia",
    "natureza": "natureza",
    "família": "família",
    "familia": "família",
    "noite": "noite",
}


class PlacesError(RuntimeError):
    pass


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------
def _fetch(url: str, params: dict | None = None, data: bytes | None = None, timeout: float = 30) -> bytes:
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, data=data, method="POST" if data else "GET")
    req.add_header("User-Agent", USER_AGENT)
    req.add_header("Accept", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.HTTPError as exc:
        raise PlacesError(f"HTTP {exc.code} em {url.split('/')[2]}") from exc
    except urllib.error.URLError as exc:
        raise PlacesError(f"Sem conexão com {url.split('/')[2]}: {exc.reason}") from exc
    except TimeoutError as exc:
        raise PlacesError(f"{url.split('/')[2]} demorou demais.") from exc


def _key(name: str) -> str:
    return (settings_store.load().get(name) or "").strip()


# --------------------------------------------------------------------------
# Geocodificação
# --------------------------------------------------------------------------
def geocode(query: str, near: tuple[float, float] | None = None) -> dict | None:
    query = (query or "").strip()
    if not query:
        return None
    key = f"{query.lower()}|{near[0]:.2f},{near[1]:.2f}" if near else query.lower()
    cached = storage.cache_get("geocode", key, GEOCODE_TTL)
    if cached:
        return cached

    api_key = _key("geoapify_key")
    if api_key:
        params = {"text": query, "limit": 1, "lang": "pt", "apiKey": api_key}
        if near:
            params["bias"] = f"proximity:{near[1]},{near[0]}"
        try:
            items = json.loads(_fetch(GEOAPIFY_GEOCODE, params, timeout=20).decode())["features"]
        except (PlacesError, json.JSONDecodeError, KeyError):
            items = []
        if items:
            props = items[0]["properties"]
            result = {
                "lat": float(props["lat"]),
                "lon": float(props["lon"]),
                "label": props.get("formatted") or query,
                "name": props.get("name") or query,
                "provider": "Geoapify",
            }
            storage.cache_put("geocode", key, result)
            return result

    params = {"q": query, "format": "jsonv2", "limit": 1, "addressdetails": 1, "accept-language": "pt-BR"}
    if near:
        d = 0.6
        params["viewbox"] = f"{near[1]-d},{near[0]+d},{near[1]+d},{near[0]-d}"
        params["bounded"] = 1
    raw = _fetch(NOMINATIM, params, timeout=20)
    try:
        items = json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise PlacesError("Resposta inválida do serviço de mapas.") from exc
    if not items:
        return None
    item = items[0]
    result = {
        "lat": float(item["lat"]),
        "lon": float(item["lon"]),
        "label": item.get("display_name") or query,
        "name": item.get("name") or query,
        "provider": "OpenStreetMap",
    }
    storage.cache_put("geocode", key, result)
    return result


# --------------------------------------------------------------------------
# utilidades geográficas
# --------------------------------------------------------------------------
def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1 = math.radians(a[0]), math.radians(a[1])
    lat2, lon2 = math.radians(b[0]), math.radians(b[1])
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * EARTH_KM * math.asin(min(1.0, math.sqrt(h)))


def _price(category: str, tags: dict) -> tuple[float, bool]:
    label, _group, typical = CATEGORY_INFO.get(category, ("Local", "cultura", 0.0))
    fee = (tags.get("fee") or "").lower()
    if fee in ("no", "false", "0"):
        return 0.0, False
    if category in FOOD_CATEGORIES:
        price_range = (tags.get("price_range") or tags.get("price") or "").lower()
        multiplier = {
            "cheap": 0.6, "$": 0.6, "moderate": 1.1, "$$": 1.1,
            "expensive": 2.0, "$$$": 2.0,
        }.get(price_range, 1.0)
        return round(typical * multiplier, 0), True
    if fee in ("yes", "true", "1"):
        return typical or 20.0, True
    if category in ("parque", "praia", "mirante", "patrimonio", "igreja", "mercado"):
        return 0.0, False
    return typical, True


def _score(poi: dict, interests: set[str]) -> float:
    _label, group, _price_v = CATEGORY_INFO.get(poi["category"], ("", "cultura", 0.0))
    score = 1.0
    if interests:
        score += 2.0 if group in interests else -0.8
    if poi.get("wikidata") or poi.get("wikipedia") or poi.get("photo"):
        score += 1.0
    if poi.get("website"):
        score += 0.25
    if poi.get("opening_hours"):
        score += 0.15
    score -= min(poi.get("distance_km") or 0.0, 20.0) / 12.0
    return round(score, 3)


def _finish(pois: list[dict], origin: tuple[float, float], interests: list[str] | None,
            radius_km: float, provider: str, warning: str | None = None) -> dict:
    wanted = {INTEREST_GROUPS.get(i, i) for i in (interests or [])}
    for poi in pois:
        poi["score"] = _score(poi, wanted)
        poi["map_url"] = (
            f"https://www.openstreetmap.org/?mlat={poi['lat']:.5f}&mlon={poi['lon']:.5f}"
            f"#map=18/{poi['lat']:.5f}/{poi['lon']:.5f}"
        )
    pois.sort(key=lambda p: p["score"], reverse=True)

    # evita que uma categoria (ex.: praças) domine a lista
    per_category: dict[str, int] = {}
    balanced: list[dict] = []
    for poi in pois:
        count = per_category.get(poi["category"], 0)
        if count >= 30:
            continue
        per_category[poi["category"]] = count + 1
        balanced.append(poi)
    pois = balanced

    result = {
        "origin": {"lat": origin[0], "lon": origin[1]},
        "radius_km": radius_km,
        "total": len(pois),
        "attractions": [p for p in pois if not p["is_food"]],
        "food": [p for p in pois if p["is_food"]],
        "provider": provider,
    }
    if warning:
        result["warning"] = warning
    return result


# --------------------------------------------------------------------------
# Geoapify (necessita chave)
# --------------------------------------------------------------------------
GEOAPIFY_CATEGORIES = {
    "tourism.attraction": "atracao",
    "tourism.sights": "atracao",
    "entertainment.museum": "museu",
    "tourism.museum": "museu",
    "entertainment.culture.gallery": "galeria",
    "tourism.attraction.viewpoint": "mirante",
    "leisure.park": "parque",
    "national_park": "parque",
    "natural.beach": "praia",
    "entertainment.zoo": "zoologico",
    "entertainment.theme_park": "parque_tematico",
    "entertainment.aquarium": "aquario",
    "heritage": "patrimonio",
    "religion.place_of_worship": "igreja",
    "commercial.marketplace": "mercado",
    "catering.restaurant": "restaurante",
    "catering.cafe": "cafe",
    "catering.fast_food": "fast_food",
    "catering.bar": "bar",
    "catering.ice_cream": "sorvete",
}


def _geoapify_category(categories: list[str]) -> str | None:
    for category in categories:
        if category in GEOAPIFY_CATEGORIES:
            return GEOAPIFY_CATEGORIES[category]
        for prefix, mapped in GEOAPIFY_CATEGORIES.items():
            if category.startswith(prefix + "."):
                return mapped
    return None


def _geoapify(lat: float, lon: float, radius_km: float, limit: int) -> list[dict]:
    api_key = _key("geoapify_key")
    radius_m = int(radius_km * 1000)
    categories = ",".join(sorted(GEOAPIFY_CATEGORIES))
    params = {
        "categories": categories,
        "filter": f"circle:{lon},{lat},{radius_m}",
        "bias": f"proximity:{lon},{lat}",
        "limit": min(limit, 200),
        "lang": "pt",
        "apiKey": api_key,
    }
    payload = json.loads(_fetch(GEOAPIFY_PLACES, params, timeout=25).decode("utf-8"))
    pois = []
    for feature in payload.get("features", []):
        props = feature.get("properties") or {}
        geometry = feature.get("geometry") or {}
        coords = geometry.get("coordinates") or []
        if len(coords) < 2:
            continue
        name = (props.get("name") or "").strip()
        category = _geoapify_category(props.get("categories") or [])
        if not name or not category:
            continue
        p_lat, p_lon = float(coords[1]), float(coords[0])
        price, estimate = _price(category, {})
        label, group, _ = CATEGORY_INFO[category]
        pois.append(
            {
                "id": props.get("place_id") or f"{name}-{p_lat:.4f}",
                "name": name,
                "category": category,
                "category_label": label,
                "group": group,
                "is_food": category in FOOD_CATEGORIES,
                "lat": p_lat,
                "lon": p_lon,
                "address": props.get("address_line2") or props.get("formatted"),
                "distance_km": round((props.get("distance") or 0) / 1000, 2)
                or round(haversine_km((lat, lon), (p_lat, p_lon)), 2),
                "price_per_person": price,
                "price_is_estimate": estimate,
                "cuisine": (props.get("catering") or {}).get("cuisine"),
                "opening_hours": props.get("opening_hours"),
                "website": props.get("website"),
                "phone": props.get("contact", {}).get("phone") if isinstance(props.get("contact"), dict) else None,
                "wikipedia": None,
                "wikidata": props.get("datasource", {}).get("raw", {}).get("wikidata")
                if isinstance(props.get("datasource"), dict)
                else None,
                "photo": None,
            }
        )
    return pois


# --------------------------------------------------------------------------
# OpenStreetMap / Overpass (sem chave)
# --------------------------------------------------------------------------
def _overpass(ql: str) -> list[dict]:
    body = urllib.parse.urlencode({"data": ql}).encode("utf-8")

    def attempt(endpoint: str) -> list[dict]:
        raw = _fetch(endpoint, data=body, timeout=70)
        return json.loads(raw.decode("utf-8")).get("elements", [])

    # consulta o mesmo pedido em paralelo e fica com a primeira resposta com dados
    with ThreadPoolExecutor(max_workers=len(OVERPASS_ENDPOINTS)) as pool:
        futures = [pool.submit(attempt, endpoint) for endpoint in OVERPASS_ENDPOINTS]
        empty_seen = False
        error: Exception | None = None
        for future in futures:
            try:
                elements = future.result()
            except Exception as exc:  # noqa: BLE001 - qualquer espelho pode falhar
                error = exc
                continue
            if elements:
                return elements
            empty_seen = True
    if empty_seen:
        return []
    raise PlacesError("Nenhum servidor do OpenStreetMap respondeu agora.") from error


def _category(tags: dict) -> str | None:
    tourism = tags.get("tourism", "")
    historic = tags.get("historic", "")
    leisure = tags.get("leisure", "")
    amenity = tags.get("amenity", "")
    natural = tags.get("natural", "")

    if tourism == "museum":
        return "museu"
    if tourism == "gallery":
        return "galeria"
    if tourism == "viewpoint":
        return "mirante"
    if tourism == "zoo":
        return "zoologico"
    if tourism == "theme_park":
        return "parque_tematico"
    if tourism == "aquarium":
        return "aquario"
    if tourism == "attraction":
        return "atracao"
    if natural == "beach":
        return "praia"
    if leisure in ("park", "garden", "nature_reserve"):
        return "parque"
    if historic in ("monument", "memorial", "castle", "fort", "ruins", "archaeological_site"):
        return "patrimonio"
    if amenity in ("restaurant", "cafe", "fast_food", "bar", "ice_cream"):
        return {
            "restaurant": "restaurante", "cafe": "cafe", "fast_food": "fast_food",
            "bar": "bar", "ice_cream": "sorvete",
        }[amenity]
    if tags.get("shop") == "mall":
        return "mercado"
    return None


def _coords(element: dict) -> tuple[float, float] | None:
    if "lat" in element and "lon" in element:
        return float(element["lat"]), float(element["lon"])
    center = element.get("center") or {}
    if "lat" in center and "lon" in center:
        return float(center["lat"]), float(center["lon"])
    return None


def _overpass_query(lat: float, lon: float, radius_m: int, limit: int) -> list[dict]:
    around = f"around:{radius_m},{lat:.5f},{lon:.5f}"
    ql = f"""[out:json][timeout:60];
(
  nwr["tourism"]["name"]({around});
  nwr["historic"~"^(monument|memorial|castle|fort|ruins|archaeological_site)$"]["name"]({around});
  nwr["leisure"~"^(park|garden|nature_reserve)$"]["name"]({around});
  nwr["natural"="beach"]["name"]({around});
  nwr["amenity"~"^(restaurant|cafe|fast_food|bar|ice_cream)$"]["name"]({around});
);
out center {limit};"""
    return _overpass(ql)


def _osm(lat: float, lon: float, radius_km: float, limit: int) -> tuple[list[dict], str | None]:
    radius_m = int(radius_km * 1000)
    elements = _overpass_query(lat, lon, radius_m, limit)
    origin = (lat, lon)
    seen: set[str] = set()
    pois: list[dict] = []
    for element in elements:
        tags = element.get("tags") or {}
        name = (tags.get("name") or "").strip()
        category = _category(tags)
        coords = _coords(element)
        if not name or not category or not coords:
            continue
        dedupe = f"{name.lower()}|{round(coords[0], 4)}|{round(coords[1], 4)}"
        if dedupe in seen:
            continue
        seen.add(dedupe)
        price, estimate = _price(category, tags)
        label, group, _ = CATEGORY_INFO[category]
        pois.append(
            {
                "id": f"{element.get('type', 'n')}{element.get('id')}",
                "name": name,
                "category": category,
                "category_label": label,
                "group": group,
                "is_food": category in FOOD_CATEGORIES,
                "lat": coords[0],
                "lon": coords[1],
                "address": None,
                "distance_km": round(haversine_km(origin, coords), 2),
                "price_per_person": price,
                "price_is_estimate": estimate,
                "cuisine": tags.get("cuisine"),
                "opening_hours": tags.get("opening_hours"),
                "website": tags.get("website") or tags.get("contact:website"),
                "phone": tags.get("phone") or tags.get("contact:phone"),
                "wikipedia": tags.get("wikipedia"),
                "wikidata": tags.get("wikidata"),
                "photo": None,
            }
        )
    return pois, None


# --------------------------------------------------------------------------
# API principal
# --------------------------------------------------------------------------
def pois_near(
    lat: float,
    lon: float,
    radius_km: float,
    interests: list[str] | None = None,
    limit: int = 150,
    use_cache: bool = True,
) -> dict:
    radius_km = max(0.4, min(float(radius_km or 6), 25))
    key = f"{lat:.4f},{lon:.4f},{radius_km},{limit}"
    if use_cache:
        fresh = storage.cache_get("pois", key, POIS_TTL)
        if fresh:
            return fresh

    warning = None
    provider = "osm"
    pois: list[dict] = []
    try:
        if _key("geoapify_key"):
            provider = "geoapify"
            pois = _geoapify(lat, lon, radius_km, limit)
    except PlacesError as exc:
        warning = f"Geoapify falhou ({exc}); tentei o OpenStreetMap."

    if not pois:
        provider = "osm"
        try:
            pois, warning = _osm(lat, lon, radius_km, limit)
        except PlacesError as exc:
            stale = storage.cache_get("pois", key, POIS_STALE_TTL)
            if stale:
                stale["warning"] = (
                    "O OpenStreetMap não respondeu agora. Mostrando a última lista salva desta cidade."
                )
                return stale
            raise PlacesError(
                f"Não consegui carregar os pontos turísticos ({exc}). Tente de novo em instantes."
            ) from exc

    if not pois and provider == "osm":
        warning = (
            warning
            or "O OpenStreetMap respondeu, mas não achou pontos turísticos neste raio. Aumente a distância."
        )

    result = _finish(pois, (lat, lon), interests, radius_km, provider, warning)
    if result["total"]:
        storage.cache_put("pois", key, result)
    return result
