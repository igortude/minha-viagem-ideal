"""Base local de cidades, aeroportos e coordenadas.

Os códigos aéreos seguem o padrão IATA usado pela Amadeus (código de cidade
quando existe, ex.: SAO para São Paulo). As coordenadas alimentam o cálculo de
distância usado pelo motor de estimativa.
"""

from __future__ import annotations

import unicodedata

# (nome, uf/região, país, código aéreo, lat, lon, tem_ônibus)
_RAW = [
    # --- Brasil: capitais e grandes centros ---
    ("São Paulo", "SP", "Brasil", "SAO", -23.5505, -46.6333, True),
    ("Rio de Janeiro", "RJ", "Brasil", "RIO", -22.9068, -43.1729, True),
    ("Belo Horizonte", "MG", "Brasil", "BHZ", -19.9167, -43.9345, True),
    ("Brasília", "DF", "Brasil", "BSB", -15.7939, -47.8828, True),
    ("Curitiba", "PR", "Brasil", "CWB", -25.4284, -49.2733, True),
    ("Porto Alegre", "RS", "Brasil", "POA", -30.0346, -51.2177, True),
    ("Salvador", "BA", "Brasil", "SSA", -12.9777, -38.5016, True),
    ("Recife", "PE", "Brasil", "REC", -8.0476, -34.8770, True),
    ("Fortaleza", "CE", "Brasil", "FOR", -3.7319, -38.5267, True),
    ("Florianópolis", "SC", "Brasil", "FLN", -27.5954, -48.5480, True),
    ("Goiânia", "GO", "Brasil", "GYN", -16.6869, -49.2648, True),
    ("Manaus", "AM", "Brasil", "MAO", -3.1190, -60.0217, True),
    ("Belém", "PA", "Brasil", "BEL", -1.4558, -48.5044, True),
    ("Vitória", "ES", "Brasil", "VIX", -20.3155, -40.3128, True),
    ("Natal", "RN", "Brasil", "NAT", -5.7945, -35.2110, True),
    ("João Pessoa", "PB", "Brasil", "JPA", -7.1195, -34.8450, True),
    ("Maceió", "AL", "Brasil", "MCZ", -9.6658, -35.7353, True),
    ("Aracaju", "SE", "Brasil", "AJU", -10.9472, -37.0731, True),
    ("Teresina", "PI", "Brasil", "THE", -5.0892, -42.8016, True),
    ("São Luís", "MA", "Brasil", "SLZ", -2.5307, -44.3068, True),
    ("Cuiabá", "MT", "Brasil", "CGB", -15.6014, -56.0979, True),
    ("Campo Grande", "MS", "Brasil", "CGR", -20.4697, -54.6201, True),
    ("Palmas", "TO", "Brasil", "PMW", -10.1841, -48.3336, True),
    ("Porto Velho", "RO", "Brasil", "PVH", -8.7608, -63.8999, True),
    ("Rio Branco", "AC", "Brasil", "RBR", -9.9754, -67.8249, True),
    ("Macapá", "AP", "Brasil", "MCP", 0.0349, -51.0694, True),
    ("Boa Vista", "RR", "Brasil", "BVB", 2.8235, -60.6758, True),
    # --- Interior / rotas regionais ---
    ("Campinas", "SP", "Brasil", "VCP", -22.9099, -47.0626, True),
    ("Santos", "SP", "Brasil", "SSZ", -23.9608, -46.3336, True),
    ("Ribeirão Preto", "SP", "Brasil", "RAO", -21.1775, -47.8103, True),
    ("São José dos Campos", "SP", "Brasil", "SJK", -23.1791, -45.8872, True),
    ("Sorocaba", "SP", "Brasil", "SOD", -23.5015, -47.4526, True),
    ("Bauru", "SP", "Brasil", "BAU", -22.3145, -49.0606, True),
    ("Marília", "SP", "Brasil", "MII", -22.2139, -49.9458, True),
    ("Presidente Prudente", "SP", "Brasil", "PPB", -22.1256, -51.3889, True),
    ("Uberlândia", "MG", "Brasil", "UDI", -18.9186, -48.2772, True),
    ("Juiz de Fora", "MG", "Brasil", "IZA", -21.7642, -43.3503, True),
    ("Montes Claros", "MG", "Brasil", "MOC", -16.7286, -43.8578, True),
    ("Governador Valadares", "MG", "Brasil", "GVR", -18.8511, -41.9494, True),
    ("Ipatinga", "MG", "Brasil", "IPN", -19.4703, -42.5472, True),
    ("Divinópolis", "MG", "Brasil", "-", -20.1436, -44.8911, True),
    ("Teófilo Otoni", "MG", "Brasil", "-", -17.8575, -41.5053, True),
    ("Londrina", "PR", "Brasil", "LDB", -23.3045, -51.1696, True),
    ("Maringá", "PR", "Brasil", "MGF", -23.4205, -51.9331, True),
    ("Foz do Iguaçu", "PR", "Brasil", "IGU", -25.5478, -54.5882, True),
    ("Cascavel", "PR", "Brasil", "CAC", -24.9555, -53.4552, True),
    ("Ponta Grossa", "PR", "Brasil", "-", -25.0916, -50.1668, True),
    ("Joinville", "SC", "Brasil", "JOI", -26.3044, -48.8487, True),
    ("Blumenau", "SC", "Brasil", "-", -26.9194, -49.0661, True),
    ("Balneário Camboriú", "SC", "Brasil", "-", -26.9906, -48.6352, True),
    ("Navegantes", "SC", "Brasil", "NVT", -26.8940, -48.6542, True),
    ("Chapecó", "SC", "Brasil", "XAP", -27.0961, -52.6189, True),
    ("Caxias do Sul", "RS", "Brasil", "CXJ", -29.1685, -51.1796, True),
    ("Pelotas", "RS", "Brasil", "PET", -31.7719, -52.3425, True),
    ("Santa Maria", "RS", "Brasil", "RIA", -29.6842, -53.8069, True),
    ("Passo Fundo", "RS", "Brasil", "PFB", -28.2628, -52.4067, True),
    ("Uruguaiana", "RS", "Brasil", "-", -29.7547, -57.0878, True),
    ("Bagé", "RS", "Brasil", "-", -31.3311, -54.1069, True),
    ("Erechim", "RS", "Brasil", "-", -27.6339, -52.2739, True),
    ("Lajeado", "RS", "Brasil", "-", -29.4669, -51.9611, True),
    ("Vitória da Conquista", "BA", "Brasil", "VDC", -14.8619, -40.8444, True),
    ("Ilhéus", "BA", "Brasil", "IOS", -14.7889, -39.0494, True),
    ("Feira de Santana", "BA", "Brasil", "-", -12.2664, -38.9663, True),
    ("Barreiras", "BA", "Brasil", "BRA", -12.1528, -44.9900, True),
    ("Guanambi", "BA", "Brasil", "-", -14.2228, -42.7786, True),
    ("Jequié", "BA", "Brasil", "-", -13.8578, -40.0836, True),
    ("Petrolina", "PE", "Brasil", "PNZ", -9.3891, -40.5028, True),
    ("Campina Grande", "PB", "Brasil", "CPV", -7.2306, -35.8811, True),
    ("Juazeiro do Norte", "CE", "Brasil", "JDO", -7.2131, -39.3128, True),
    ("Sobral", "CE", "Brasil", "-", -3.6861, -40.3497, True),
    ("Mossoró", "RN", "Brasil", "-", -5.1878, -37.3442, True),
    ("Parnaíba", "PI", "Brasil", "PHB", -2.8939, -41.7769, True),
    ("Imperatriz", "MA", "Brasil", "IMP", -5.5311, -47.4919, True),
    ("Araguaína", "TO", "Brasil", "AUX", -7.1911, -48.2072, True),
    ("Sinop", "MT", "Brasil", "OPS", -11.8642, -55.5025, True),
    ("Rondonópolis", "MT", "Brasil", "ROO", -16.4708, -54.6356, True),
    ("Dourados", "MS", "Brasil", "DOU", -22.2211, -54.8056, True),
    ("Corumbá", "MS", "Brasil", "CMG", -19.0092, -57.6533, True),
    ("Rio Verde", "GO", "Brasil", "RVD", -17.7928, -50.9197, True),
    ("Anápolis", "GO", "Brasil", "-", -16.3281, -48.9531, True),
    ("Itumbiara", "GO", "Brasil", "-", -18.4194, -49.2153, True),
    ("Pouso Alegre", "MG", "Brasil", "PPY", -22.2300, -45.9361, True),
    ("Varginha", "MG", "Brasil", "VAG", -21.5556, -45.4306, True),
    ("Barbacena", "MG", "Brasil", "-", -21.2258, -43.7736, True),
    ("Caratinga", "MG", "Brasil", "-", -19.7897, -42.1392, True),
    ("Colatina", "ES", "Brasil", "-", -19.5394, -40.6306, True),
    ("Linhares", "ES", "Brasil", "-", -19.3939, -40.0650, True),
    ("Cachoeiro de Itapemirim", "ES", "Brasil", "CDI", -20.8489, -41.1128, True),
    ("Campos dos Goytacazes", "RJ", "Brasil", "CAW", -21.7544, -41.3244, True),
    ("Macaé", "RJ", "Brasil", "MEA", -22.3761, -41.7869, True),
    ("Cabo Frio", "RJ", "Brasil", "CFB", -22.8794, -42.0186, True),
    ("Angra dos Reis", "RJ", "Brasil", "-", -23.0067, -44.3181, True),
    ("Volta Redonda", "RJ", "Brasil", "-", -22.5231, -44.1042, True),
    ("Petrópolis", "RJ", "Brasil", "-", -22.5050, -43.1789, True),
    ("Teresópolis", "RJ", "Brasil", "-", -22.4122, -42.9758, True),
    # --- América do Sul ---
    ("Buenos Aires", "ARG", "Argentina", "BUE", -34.6037, -58.3816, True),
    ("Santiago", "CHL", "Chile", "SCL", -33.4489, -70.6693, True),
    ("Lima", "PER", "Peru", "LIM", -12.0464, -77.0428, True),
    ("Montevidéu", "URY", "Uruguai", "MVD", -34.9011, -56.1645, True),
    ("Assunção", "PRY", "Paraguai", "ASU", -25.2637, -57.5759, True),
    ("Bogotá", "COL", "Colômbia", "BOG", 4.7110, -74.0721, True),
    # --- América do Norte ---
    ("Miami", "FL", "EUA", "MIA", 25.7617, -80.1918, False),
    ("Orlando", "FL", "EUA", "MCO", 28.5383, -81.3792, False),
    ("Nova York", "NY", "EUA", "NYC", 40.7128, -74.0060, False),
    ("Boston", "MA", "EUA", "BOS", 42.3601, -71.0589, False),
    ("Cancún", "QROO", "México", "CUN", 21.1619, -86.8515, False),
    ("Cidade do México", "CDMX", "México", "MEX", 19.4326, -99.1332, False),
    ("Toronto", "ON", "Canadá", "YTO", 43.6532, -79.3832, False),
    # --- Europa ---
    ("Lisboa", "LIS", "Portugal", "LIS", 38.7223, -9.1393, False),
    ("Porto", "OPO", "Portugal", "OPO", 41.1579, -8.6291, False),
    ("Madri", "MAD", "Espanha", "MAD", 40.4168, -3.7038, False),
    ("Barcelona", "BCN", "Espanha", "BCN", 41.3874, 2.1686, False),
    ("Paris", "IDF", "França", "PAR", 48.8566, 2.3522, False),
    ("Londres", "LON", "Reino Unido", "LON", 51.5074, -0.1278, False),
    ("Roma", "ROM", "Itália", "ROM", 41.9028, 12.4964, False),
    ("Milão", "MIL", "Itália", "MIL", 45.4642, 9.1900, False),
    ("Frankfurt", "HE", "Alemanha", "FRA", 50.1109, 8.6821, False),
    ("Amsterdã", "NH", "Holanda", "AMS", 52.3676, 4.9041, False),
    ("Zurique", "ZH", "Suíça", "ZRH", 47.3769, 8.5417, False),
    # --- Outros ---
    ("Dubai", "DXB", "Emirados Árabes", "DXB", 25.2048, 55.2708, False),
    ("Tóquio", "TYO", "Japão", "TYO", 35.6762, 139.6503, False),
    ("Luanda", "LUA", "Angola", "LAD", -8.8390, 13.2894, False),
    ("Joanesburgo", "JHB", "África do Sul", "JNB", -26.2041, 28.0473, False),
]


def _slug(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text)
    ascii_text = "".join(c for c in norm if not unicodedata.combining(c))
    return ascii_text.lower().replace("'", "").replace(" ", "-")


def _build() -> list[dict]:
    cities = []
    for name, region, country, air, lat, lon, bus in _RAW:
        cities.append(
            {
                "id": _slug(f"{name}-{region}") if country == "Brasil" else _slug(f"{name}-{country}"),
                "name": name,
                "region": region,
                "country": country,
                "air": None if air == "-" else air,
                "lat": lat,
                "lon": lon,
                "bus": bus,
                "label": f"{name}, {region}" if country == "Brasil" else f"{name}, {country}",
            }
        )
    return cities


CITIES = _build()
BY_ID = {c["id"]: c for c in CITIES}

_AIR_INDEX: dict[str, dict] = {}
for _c in CITIES:
    if _c["air"]:
        _AIR_INDEX.setdefault(_c["air"], _c)


def city_by_id(city_id: str) -> dict | None:
    return BY_ID.get(city_id)


def city_by_air(code: str) -> dict | None:
    return _AIR_INDEX.get(code.upper())


def city_by_coords(lat: float, lon: float) -> dict | None:
    """Cidade mais próxima (usada para mapear códigos vindos de APIs externas)."""
    best, best_d = None, float("inf")
    for c in CITIES:
        d = (c["lat"] - lat) ** 2 + (c["lon"] - lon) ** 2
        if d < best_d:
            best, best_d = c, d
    return best


def search_cities(query: str, limit: int = 8) -> list[dict]:
    q = unicodedata.normalize("NFKD", query or "")
    q = "".join(c for c in q if not unicodedata.combining(c)).lower().strip()
    if not q:
        return []
    scored = []
    for c in CITIES:
        hay_name = unicodedata.normalize("NFKD", c["name"]).encode("ascii", "ignore").decode().lower()
        hay = f"{hay_name} {c['region']} {c['country']} {c['air'] or ''}".lower()
        if q in hay:
            # prefixo do nome vale mais que acerto no meio
            score = 0 if hay_name.startswith(q) else 1
            score += 0 if c["country"] == "Brasil" else 1
            scored.append((score, len(c["name"]), c))
    scored.sort(key=lambda t: (t[0], t[1]))
    return [c for _, _, c in scored[:limit]]
