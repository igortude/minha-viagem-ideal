"""Agente de conversa: transforma texto/áudio em busca de passagens."""

from __future__ import annotations

import json
import re
from datetime import date, datetime

from . import data, llm, service, settings as settings_store

_CITIES_TEXT: str | None = None


def _cities_text() -> str:
    global _CITIES_TEXT
    if _CITIES_TEXT is None:
        parts = []
        for c in data.CITIES:
            region = c["region"] if c["country"] == "Brasil" else c["country"]
            parts.append(f"{c['name']} ({region})")
        _CITIES_TEXT = " · ".join(parts)
    return _CITIES_TEXT


def _system_prompt(last_query: dict | None) -> str:
    today = date.today()
    weekdays = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]
    context = ""
    if last_query:
        context = (
            "\nÚltima busca do usuário (use como referência se ele não repetir os dados):\n"
            + json.dumps(
                {
                    k: last_query.get(k)
                    for k in ("origin_label", "destination_label", "depart", "ret", "adults", "children", "infants", "modes", "cabin")
                },
                ensure_ascii=False,
            )
            + "\n"
        )

    return f"""Você é o assistente do app "Minha Viagem Ideal", que pesquisa voos e ônibus com preço total para a família.

Hoje é {today.isoformat()} ({weekdays[today.weekday()]}).
Cidades disponíveis (use exatamente estes nomes):
{_cities_text()}
{context}
Sua tarefa: transformar o pedido do usuário em uma busca. Responda SOMENTE com um JSON válido, sem explicações.

Formatos possíveis:
{{"action":"search","origin":"Cidade","destination":"Cidade","depart":"AAAA-MM-DD","ret":"AAAA-MM-DD" ou null,"adults":2,"children":0,"infants":0,"modes":["air","bus"],"cabin":"ECONOMY"}}
{{"action":"clarify","reply":"pergunta curta em português"}}
{{"action":"answer","reply":"resposta curta em português"}}

Regras:
- Converta datas relativas ("mês que vem", "em dezembro", "semana que vem", "dia 20", "fim de semana") para AAAA-MM-DD a partir de hoje. Se o ano não for dito, use o próximo ano em que a data ainda não passou.
- "ida e volta" exige ret. "só ida" ou sem menção a volta => ret null.
- Se o usuário não disser passageiros, reuse os da última busca. Se não houver, use 2 adultos, 0 crianças, 0 bebês.
- "só avião"/"voando" => modes ["air"]; "só ônibus"/"de ônibus" => modes ["bus"]; senão ["air","bus"].
- Se faltar origem ou destino, use "clarify" com uma pergunta curta.
- Se citar cidade fora da lista, use "clarify" pedindo para escolher entre as disponíveis.
- Para perguntas gerais sobre o app, use "answer".
- Nunca invente preços, horários ou empresas."""


def _parse_json(text: str) -> dict | None:
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.MULTILINE).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        return json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None


def _norm(value: str) -> str:
    import unicodedata

    text = unicodedata.normalize("NFKD", value or "")
    return "".join(c for c in text if not unicodedata.combining(c)).lower().strip()


def resolve_city(name: str | None) -> dict | None:
    if not name:
        return None
    if name in data.BY_ID:
        return data.BY_ID[name]
    # modelos costumam devolver "Curitiba (PR)"; tira o parêntese antes de comparar
    base = re.sub(r"\s*\([^)]*\)\s*$", "", str(name)).strip()
    for candidate in (base, str(name)):
        q = _norm(candidate)
        if not q:
            continue
        for c in data.CITIES:
            if _norm(c["name"]) == q or c["id"] == q:
                return c
        for c in data.CITIES:
            if _norm(c["name"]).startswith(q):
                return c
        found = data.search_cities(candidate, limit=1)
        if found:
            return found[0]
    return None


def _parse_date(value) -> date | None:
    if not value:
        return None
    try:
        return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _plan(settings: dict, provider: str, message: str, history: list[dict], last_query: dict | None) -> dict:
    messages = [{"role": "system", "content": _system_prompt(last_query)}]
    for item in history[-8:]:
        role = item.get("role")
        content = (item.get("content") or "").strip()
        if role in ("user", "assistant") and content:
            messages.append({"role": role, "content": content})
    messages.append({"role": "user", "content": message})

    raw = llm.chat(settings, messages, provider, json_mode=True)
    parsed = _parse_json(raw)
    if not parsed:
        # alguns modelos locais respondem em prosa: usa como resposta direta
        return {"action": "answer", "reply": raw.strip()[:400] or "Não entendi. Pode repetir?"}
    return parsed


def _clamp_int(value, default: int, low: int, high: int) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, n))


def _to_payload(item: dict, last_query: dict | None) -> tuple[dict | None, str | None]:
    origin = resolve_city(item.get("origin"))
    destination = resolve_city(item.get("destination"))
    if not origin or not destination:
        missing = "origem" if not origin else "destino"
        return None, f"De onde para onde? Preciso da cidade de {missing} para buscar."

    depart = _parse_date(item.get("depart"))
    if not depart:
        return None, "Para qual data você quer viajar? (ex.: 20 de dezembro)"

    today = date.today()
    if depart < today:
        try:
            depart = depart.replace(year=depart.year + 1)
        except ValueError:
            depart = depart.replace(year=depart.year + 1, day=28)
        if depart < today:
            return None, "Essa data já passou. Qual data você quer?"

    ret = _parse_date(item.get("ret"))
    if ret and ret < depart:
        return None, "A volta precisa ser depois da ida. Qual a data da volta?"

    adults = _clamp_int(item.get("adults"), (last_query or {}).get("adults", 2), 1, 9)
    children = _clamp_int(item.get("children"), (last_query or {}).get("children", 0), 0, 9)
    infants = _clamp_int(item.get("infants"), (last_query or {}).get("infants", 0), 0, 9)
    if adults + children + infants > 9:
        adults, children, infants = 9, 0, 0
    infants = min(infants, adults)

    modes = item.get("modes") or (last_query or {}).get("modes") or ["air", "bus"]
    if isinstance(modes, str):
        modes = [modes]
    modes = [m for m in modes if m in ("air", "bus")] or ["air", "bus"]

    cabin = str(item.get("cabin") or (last_query or {}).get("cabin") or "ECONOMY").upper()
    if cabin not in service.CABINS:
        cabin = "ECONOMY"

    return {
        "origin": origin["id"],
        "destination": destination["id"],
        "depart": depart.isoformat(),
        "ret": ret.isoformat() if ret else None,
        "adults": adults,
        "children": children,
        "infants": infants,
        "modes": modes,
        "cabin": cabin,
    }, None


def _brl(value: float) -> str:
    text = f"{value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {text[:-3] if text.endswith(',00') else text}"


def _date_br(iso: str | None) -> str:
    if not iso:
        return ""
    return f"{iso[8:10]}/{iso[5:7]}"


def _duration(minutes: int) -> str:
    hours, mins = divmod(int(minutes), 60)
    if hours and mins:
        return f"{hours}h{mins:02d}"
    return f"{hours}h" if hours else f"{mins}min"


def compose_reply(result: dict) -> str:
    query = result["query"]
    offers = result["offers"]
    best = offers[0]
    total = len(offers)

    trip = _date_br(query["depart"])
    if query["ret"]:
        trip += f" a {_date_br(query['ret'])}"

    parts = []
    parts.append(
        f"Achei {total} {'opções' if total > 1 else 'opção'} de {query['origin_label']} para "
        f"{query['destination_label']}, {trip}."
    )

    leg = best["out"]
    kind = "voo" if best["mode"] == "air" else "ônibus"
    parts.append(
        f"A mais barata é {kind} {leg['carrier'].lower()}: {_brl(best['total_family'])} no total "
        f"({_brl(best['price_adult'])} por adulto), {_duration(leg['duration_min'])} de viagem."
    )

    by_mode: dict[str, float] = {}
    for offer in offers:
        by_mode.setdefault(offer["mode"], offer["total_family"])
    if "air" in by_mode and "bus" in by_mode:
        parts.append(
            f"Comparando: voo a partir de {_brl(by_mode['air'])} e ônibus a partir de {_brl(by_mode['bus'])}."
        )

    if result["summary"]["live"]:
        parts.append("Os voos vieram em tempo real da Amadeus; confirme o valor no site antes de comprar.")
    else:
        parts.append("Os valores são estimativas — use “Conferir preço real” para ver a cotação oficial.")

    return " ".join(parts)


def handle(message: str, history: list[dict] | None = None, last_query: dict | None = None) -> dict:
    message = (message or "").strip()
    if not message:
        raise service.QueryError("Escreva ou grave uma mensagem.")

    store = settings_store.load()
    provider = settings_store.provider(store)
    if provider == "none":
        raise service.QueryError("A IA está desligada. Abra as configurações e escolha OpenAI ou Ollama.")

    notice = None
    try:
        plan = _plan(store, provider, message, history or [], last_query)
    except llm.LLMError as exc:
        from . import ollama as ollama_mod

        can_fallback = (
            provider == "openai"
            and store.get("llm_provider", "auto") == "auto"
            and ollama_mod.is_running(store.get("ollama_host"))
        )
        if not can_fallback:
            raise
        plan = _plan(store, "ollama", message, history or [], last_query)
        provider = "ollama"
        notice = f"A OpenAI não respondeu ({exc}). Usei o modelo local do Ollama."

    action = plan.get("action")
    if action in ("clarify", "answer"):
        return {
            "action": action,
            "reply": (plan.get("reply") or "Pode me contar de onde para onde você quer ir?").strip(),
            "provider": provider,
            "notice": notice,
        }

    payload, problem = _to_payload(plan, last_query)
    if not payload:
        return {"action": "clarify", "reply": problem, "provider": provider, "notice": notice}

    result = service.run_search(payload)
    return {
        "action": "search",
        "reply": compose_reply(result),
        "provider": provider,
        "notice": notice,
        "result": result,
        "query": result["query"],
    }
