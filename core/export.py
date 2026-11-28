"""Gera o guia em HTML autônomo e em PDF (via Chrome/Chromium headless)."""

from __future__ import annotations

import html
import math
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .itinerary import T

CHROME_CANDIDATES = (
    "google-chrome",
    "google-chrome-stable",
    "chromium",
    "chromium-browser",
    "microsoft-edge",
    "/usr/bin/google-chrome",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
)


def _esc(value) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def _money(value) -> str:
    text = f"{float(value or 0):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {text}"


def _date_br(iso: str) -> str:
    if not iso:
        return ""
    return f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}"


def _tile_xy(lat: float, lon: float, zoom: int) -> tuple[float, float]:
    lat = max(-85.0, min(85.0, lat))
    world = 256 * (2 ** zoom)
    x = (lon + 180.0) / 360.0 * world
    sin_lat = math.sin(math.radians(lat))
    y = (0.5 - math.log((1 + sin_lat) / (1 - sin_lat)) / (4 * math.pi)) * world
    return x, y


def _map_block(itin: dict) -> str:
    """Mapa real com tiles do OpenStreetMap + markers desenhados por cima."""
    stops = []
    for day in itin["days"]:
        for item in day["timeline"]:
            if item.get("lat") and item.get("lon"):
                stops.append((item["lat"], item["lon"], day["n"], item))
    base = itin["base"]
    if len(stops) < 2:
        return ""

    lats = [p[0] for p in stops] + [base["lat"]]
    lons = [p[1] for p in stops] + [base["lon"]]
    min_lat, max_lat = min(lats), max(lats)
    min_lon, max_lon = min(lons), max(lons)

    width, height = 760, 400
    zoom = 16
    while zoom > 8:
        x1, y1 = _tile_xy(max_lat, min_lon, zoom)
        x2, y2 = _tile_xy(min_lat, max_lon, zoom)
        if abs(x2 - x1) <= width - 90 and abs(y2 - y1) <= height - 90:
            break
        zoom -= 1

    cx = (_tile_xy(max_lat, min_lon, zoom)[0] + _tile_xy(min_lat, max_lon, zoom)[0]) / 2
    cy = (_tile_xy(max_lat, min_lon, zoom)[1] + _tile_xy(min_lat, max_lon, zoom)[1]) / 2
    left = cx - width / 2
    top = cy - height / 2

    def project(lat: float, lon: float) -> tuple[float, float]:
        x, y = _tile_xy(lat, lon, zoom)
        return x - left, y - top

    first_tx, first_ty = int(left // 256), int(top // 256)
    last_tx, last_ty = int((left + width) // 256), int((top + height) // 256)
    tiles = []
    for tx in range(first_tx, last_tx + 1):
        for ty in range(first_ty, last_ty + 1):
            tiles.append(
                f'<img src="https://tile.openstreetmap.org/{zoom}/{tx}/{ty}.png" alt="" '
                f'style="left:{tx * 256 - left:.0f}px;top:{ty * 256 - top:.0f}px">'
            )

    palette = ["#0d6b5f", "#b45309", "#6d28d9", "#be123c", "#0369a1", "#4d7c0f", "#a21caf"]
    paths = []
    for day in itin["days"]:
        coords = [project(i["lat"], i["lon"]) for i in day["timeline"] if i.get("lat")]
        if len(coords) > 1:
            d = " ".join(f"{'M' if n == 0 else 'L'}{x:.1f},{y:.1f}" for n, (x, y) in enumerate(coords))
            paths.append(
                f'<path d="{d}" fill="none" stroke="{palette[(day["n"] - 1) % len(palette)]}" '
                f'stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round" opacity=".75"/>'
            )

    marks = []
    for _lat, _lon, number, item in stops:
        x, y = project(_lat, _lon)
        color = palette[(number - 1) % len(palette)]
        marks.append(
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="5.5" fill="{color}" stroke="#fff" stroke-width="2"/>'
        )
    bx, by = project(base["lat"], base["lon"])
    marks.append(
        f'<rect x="{bx - 6:.1f}" y="{by - 6:.1f}" width="12" height="12" rx="3" fill="#16211f" '
        f'stroke="#fff" stroke-width="2"/>'
    )

    return (
        f'<div class="mapwrap" style="height:{height}px">'
        + "".join(tiles)
        + f'<svg viewBox="0 0 {width} {height}" class="map-svg" role="img" aria-label="Mapa do roteiro">'
        + "".join(paths)
        + "".join(marks)
        + "</svg>"
        + '<span class="map-credit">© OpenStreetMap</span>'
        + "</div>"
    )


def to_html(itin: dict) -> str:
    lang = itin.get("lang", "pt")
    t = T.get(lang, T["pt"])
    city = itin["city"]["name"]
    party = itin["party"]
    pax = f"{party['adults']} adulto(s)"
    if party["children"]:
        pax += f" · {party['children']} criança(s)"
    if party["infants"]:
        pax += f" · {party['infants']} bebê(s)"
    nights = itin["nights"]
    totals = itin["totals"]

    legend = "".join(
        f'<span class="lg"><i style="background:{c}"></i>{t["day"]} {i+1}</span>'
        for i, c in enumerate(["#0f766e", "#b45309", "#6d28d9", "#be123c", "#0369a1", "#4d7c0f", "#a21caf"])
        if i < len(itin["days"])
    )

    days_html = []
    for day in itin["days"]:
        weather = day.get("weather") or {}
        weather_html = ""
        if weather.get("emoji"):
            weather_html = (
                f'<span class="chip weather">{weather["emoji"]} {_esc(weather.get("label"))}'
                f' · {round(weather.get("tmin") or 0)}°–{round(weather.get("tmax") or 0)}°C'
                + (f' · {weather.get("rain")}% chuva' if weather.get("rain") is not None else "")
                + "</span>"
            )
        rows = []
        for item in day["timeline"]:
            journey = item.get("journey") or {}
            travel = ""
            if journey:
                travel = (
                    f'<span class="meta">{journey.get("km", 0)} km · {journey.get("minutes", 0)} min '
                    f'{t["walk"] if journey.get("mode") == "walk" else t["drive"]}</span>'
                )
            price = ""
            if item.get("price_per_person"):
                price = f'<span class="price">{_money(item["price_per_person"])} <small>{t["per_person"]}</small></span>'
            rows.append(
                f'<li><span class="time">{item["time"]}</span>'
                f'<div class="body"><strong>{_esc(item["name"])}</strong>'
                f'<span class="cat">{_esc(item["category_label"])}</span>'
                f'<div class="sub">{travel}{price}</div></div></li>'
            )
        days_html.append(
            f'<section class="day"><div class="day-head"><div>'
            f'<h3>{t["day"]} {day["n"]} <span class="date">{_date_br(day["date"])} · {_esc(day["weekday"])}</span></h3>'
            f'<p class="day-title">{_esc(day.get("title"))}</p></div>'
            f'<div class="chips">{weather_html}<span class="chip">{day["km"]} km</span></div></div>'
            f'<p class="summary">{_esc(day.get("summary"))}</p>'
            f'<ol class="timeline">{"".join(rows)}</ol></section>'
        )

    tips = "".join(f"<li>{_esc(tip)}</li>" for tip in itin.get("tips") or [])
    links = itin.get("links") or {}
    link_html = "".join(
        f'<li><a href="{_esc(url)}">{_esc(name)}</a></li>'
        for name, url in (
            ("Airbnb", links.get("airbnb")),
            ("Booking", links.get("booking")),
            ("OpenStreetMap", links.get("osm")),
            ("Google Maps", links.get("google_maps")),
        )
        if url
    )

    budget = itin.get("budget") or {}
    budget_line = ""
    if budget.get("total"):
        if (budget.get("left") or 0) >= 0:
            budget_line = f'<p class="budget ok">{t["budget_left"]}: {_money(budget["left"])}</p>'
        else:
            budget_line = f'<p class="budget over">{t["over_budget"]} {_money(abs(budget["left"]))}</p>'

    return f"""<!doctype html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,400..700&family=Inter:wght@400..600&display=swap" rel="stylesheet">
<title>{_esc(city)} — guia de {len(itin["days"])} dia(s)</title>
<style>
  :root {{ color-scheme: light; }}
  * {{ box-sizing: border-box; }}
  html {{ -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
  body {{ margin: 0; font-family: "Inter", -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
         color: #16211f; background: #fffdf9; line-height: 1.6; font-size: 13.5px; }}
  .page {{ max-width: 860px; margin: 0 auto; padding: 46px 40px 60px; }}
  .kicker {{ display: inline-block; font-size: 10.5px; font-weight: 700; letter-spacing: .18em;
             text-transform: uppercase; color: #0d6b5f; }}
  h1 {{ font-family: "Fraunces", "Iowan Old Style", Georgia, serif; font-size: 44px; line-height: 1.05;
        margin: 10px 0 6px; letter-spacing: -.03em; font-weight: 600; }}
  h2 {{ font-family: "Fraunces", "Iowan Old Style", Georgia, serif; font-size: 20px; font-weight: 600;
        margin: 34px 0 10px; letter-spacing: -.02em; }}
  h3 {{ font-family: "Fraunces", "Iowan Old Style", Georgia, serif; font-size: 16px; font-weight: 600; margin: 0; }}
  .subtitle {{ color: #5c6b68; font-size: 13px; }}
  .intro {{ font-size: 14px; color: #37423f; margin: 18px 0 0; max-width: 62ch; }}
  header.cover {{ padding-bottom: 22px; border-bottom: 1px solid #e8e4d9; }}
  .mapwrap {{ position: relative; overflow: hidden; margin: 18px 0 10px; border: 1px solid #e8e4d9;
              border-radius: 16px; background: #eef1ec; }}
  .mapwrap img {{ position: absolute; width: 256px; height: 256px; }}
  .map-svg {{ position: absolute; inset: 0; width: 100%; height: 100%; }}
  .map-credit {{ position: absolute; right: 8px; bottom: 6px; font-size: 9px; color: #37423f;
                 background: rgba(255,255,255,.82); padding: 1px 5px; border-radius: 4px; }}
  .legend {{ display: flex; flex-wrap: wrap; gap: 10px; font-size: 10.5px; color: #5c6b68; }}
  .lg {{ display: inline-flex; align-items: center; gap: 5px; }}
  .lg i {{ width: 9px; height: 9px; border-radius: 50%; display: inline-block; }}
  .grid {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 9px; margin: 16px 0 0; }}
  .stat {{ background: #faf8f2; border: 1px solid #eee9dd; border-radius: 12px; padding: 10px 12px; }}
  .stat span {{ display: block; font-size: 9.5px; text-transform: uppercase; letter-spacing: .1em; color: #6d7b78; }}
  .stat strong {{ font-size: 15px; letter-spacing: -.01em; }}
  .budget {{ font-size: 13.5px; font-weight: 700; margin: 12px 0 0; }}
  .budget.ok {{ color: #1c7a4c; }}
  .budget.over {{ color: #a8621f; }}
  .days-start {{ break-before: page; page-break-before: always; }}
  .day {{ border-top: 1px solid #eee9dd; padding: 20px 0 6px; break-inside: avoid; page-break-inside: avoid; }}
  .day:first-of-type {{ border-top: 0; }}
  .day-head {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; }}
  .date {{ display: block; margin-top: 1px; font-weight: 400; color: #6d7b78; font-size: 11px; letter-spacing: .01em; }}
  .day-title {{ margin: 3px 0 0; font-size: 12.5px; color: #0d6b5f; font-weight: 600; }}
  .summary {{ font-size: 12.5px; color: #5c6b68; margin: 8px 0 12px; }}
  .chips {{ display: flex; flex-wrap: wrap; gap: 5px; justify-content: flex-end; }}
  .chip {{ font-size: 10px; padding: 3px 8px; border-radius: 999px; background: #f3f1e9; color: #44514e; white-space: nowrap; }}
  .chip.weather {{ background: #e6f2ef; color: #0a544a; }}
  ol.timeline {{ list-style: none; margin: 0; padding: 0; }}
  ol.timeline li {{ display: flex; gap: 14px; padding: 9px 0; border-bottom: 1px dashed #eee9dd; }}
  ol.timeline li:last-child {{ border-bottom: 0; }}
  .time {{ font-variant-numeric: tabular-nums; font-size: 11.5px; color: #0d6b5f; font-weight: 700; width: 44px; flex: 0 0 44px; }}
  .body strong {{ font-size: 13px; }}
  .cat {{ font-size: 10.5px; color: #6d7b78; margin-left: 6px; }}
  .sub {{ display: flex; gap: 12px; flex-wrap: wrap; margin-top: 2px; }}
  .meta {{ font-size: 10.5px; color: #6d7b78; }}
  .price {{ font-size: 10.5px; color: #a8621f; font-weight: 600; }}
  .price small {{ font-weight: 400; color: #8a9691; }}
  .two {{ display: grid; grid-template-columns: 1.2fr 1fr; gap: 26px; margin-top: 8px; break-inside: avoid; }}
  ul.plain {{ margin: 0; padding-left: 18px; font-size: 12.5px; color: #37423f; }}
  ul.plain li {{ margin: 5px 0; }}
  footer {{ margin-top: 34px; padding-top: 12px; border-top: 1px solid #eee9dd; font-size: 10px; color: #7b8784; }}
  a {{ color: #0d6b5f; text-decoration: none; }}
  @media print {{
    body {{ background: #fff; font-size: 11.5px; }}
    .page {{ max-width: none; padding: 0; }}
    h1 {{ font-size: 34px; }}
    h2 {{ font-size: 17px; }}
    .day {{ break-inside: avoid; page-break-inside: avoid; }}
    a {{ color: inherit; }}
  }}
  @page {{ size: A4; margin: 14mm 12mm; }}
</style>
</head>
<body>
<div class="page">
  <header class="cover">
    <div class="kicker">Minha Viagem Ideal · guia de viagem</div>
    <h1>{_esc(city)}</h1>
    <div class="subtitle">{_date_br(itin["arrive"])} → {_date_br(itin["leave"])} · {nights} noite(s) · {_esc(pax)}</div>
    <p class="intro">{_esc(itin.get("intro"))}</p>
    {_map_block(itin)}
    <div class="legend">{legend}<span class="lg"><i style="background:#111827;border-radius:2px"></i>hospedagem</span></div>
    <div class="grid">
      <div class="stat"><span>{t["tickets"]}</span><strong>{_money(totals["tickets"])}</strong></div>
      <div class="stat"><span>{t["food"]}</span><strong>{_money(totals["food"])}</strong></div>
      <div class="stat"><span>{t["transport"]}</span><strong>{_money(totals["transport"])}</strong></div>
      <div class="stat"><span>{t["total"]}</span><strong>{_money(totals["grand"])}</strong></div>
    </div>
    {budget_line}
  </header>

  <h2 class="days-start" style="font-size:26px;margin-top:0">Dia a dia</h2>
  {"".join(days_html)}

  <div class="two">
    <div>
      <h2>{t["tips"]}</h2>
      <ul class="plain">{tips}</ul>
    </div>
    <div>
      <h2>Links úteis</h2>
      <ul class="plain">{link_html}</ul>
    </div>
  </div>

  <footer>
    Guia gerado localmente pelo Minha Viagem Ideal em {_date_br(itin["created_at"][:10])}.
    Lugares: {_esc((itin.get("sources") or {}).get("places", "OpenStreetMap"))}.
    Clima: {_esc((itin.get("sources") or {}).get("weather") or "—")}.
    Rotas: {_esc((itin.get("sources") or {}).get("routes") or "—")}.
    Preços sem marcação são estimativas — confirme nos sites oficiais.
  </footer>
</div>
</body>
</html>"""


def _chrome() -> str | None:
    for name in CHROME_CANDIDATES:
        path = shutil.which(name)
        if path:
            return path
    return None


def pdf_available() -> bool:
    return _chrome() is not None


def to_pdf(itin: dict) -> bytes:
    chrome = _chrome()
    if not chrome:
        raise RuntimeError(
            "Para gerar PDF é preciso ter o Chrome ou Chromium instalado. O HTML já está pronto para imprimir."
        )
    html_text = to_html(itin)
    with tempfile.TemporaryDirectory(prefix="meuspasseios-pdf-") as tmp:
        source = Path(tmp) / "guia.html"
        target = Path(tmp) / "guia.pdf"
        source.write_text(html_text, encoding="utf-8")
        cmd = [
            chrome,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--no-pdf-header-footer",
            "--virtual-time-budget=3000",
            f"--print-to-pdf={target}",
            source.as_uri(),
        ]
        if os.environ.get("CHROME_NO_SANDBOX") == "1" and "--no-sandbox" not in cmd:
            cmd.append("--no-sandbox")
        result = subprocess.run(cmd, capture_output=True, timeout=90)
        if not target.exists():
            raise RuntimeError(
                "O Chrome não conseguiu gerar o PDF: "
                + (result.stderr.decode("utf-8", "ignore").strip()[:200] or "erro desconhecido")
            )
        return target.read_bytes()
