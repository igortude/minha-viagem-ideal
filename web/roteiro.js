/* Roteiro dia a dia: monta o guia, mostra no mapa e exporta em PDF/HTML. */
(function () {
  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => [...document.querySelectorAll(sel)];

  const STORE = "minha-viagem-ideal:roteiro";
  const LEGACY_STORE = "meus-passeios:roteiro";
  const state = {
    meta: null,
    itinerary: null,
    map: null,
    busy: false,
    interests: new Set(),
  };

  const brl = new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" });
  const PALETTE = ["#0f766e", "#b45309", "#6d28d9", "#be123c", "#0369a1", "#4d7c0f", "#a21caf"];

  const money = (value) => brl.format(Number(value || 0));
  const fmtDate = (iso) => (iso ? `${iso.slice(8, 10)}/${iso.slice(5, 7)}/${iso.slice(0, 4)}` : "");
  const esc = (text) =>
    String(text ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

  /* ---------------------------------------------------------------- */
  /* carregamento                                                      */
  /* ---------------------------------------------------------------- */
  async function loadMeta() {
    if (state.meta) return state.meta;
    const res = await fetch("/api/meta");
    state.meta = await res.json();
    return state.meta;
  }

  function fillCities(meta) {
    const select = $("#route-city");
    if (select.options.length) return;
    select.innerHTML = meta.cities
      .map((city) => `<option value="${city.id}">${esc(city.label)}</option>`)
      .join("");
    select.value = meta.defaults.destination;
  }

  function defaults(meta) {
    const arrive = $("#route-arrive");
    const leave = $("#route-leave");
    if (!arrive.value) {
      const start = meta.defaults.depart || meta.today;
      arrive.value = start;
      arrive.min = meta.today;
    }
    if (!leave.value) {
      leave.value = meta.defaults.ret || arrive.value;
      leave.min = arrive.value;
    }
    arrive.addEventListener("change", () => {
      leave.min = arrive.value;
      if (leave.value && leave.value < arrive.value) leave.value = arrive.value;
      syncAirbnb();
    });
    leave.addEventListener("change", syncAirbnb);
  }

  function restore() {
    let saved = null;
    try {
      saved = JSON.parse(
        localStorage.getItem(STORE) || localStorage.getItem(LEGACY_STORE) || "null"
      );
    } catch {
      saved = null;
    }
    if (!saved) return;
    const set = (sel, value) => {
      const el = $(sel);
      if (el && value !== undefined && value !== null && value !== "") el.value = value;
    };
    set("#route-city", saved.city_id);
    set("#route-arrive", saved.arrive);
    set("#route-leave", saved.leave);
    set("#route-adults", saved.adults);
    set("#route-children", saved.children);
    set("#route-lodging", saved.lodging_query);
    set("#route-km", saved.max_km);
    set("#route-pace", saved.pace);
    set("#route-budget", saved.budget_total);
    set("#route-lang", saved.lang);
    (saved.interests || []).forEach((interest) => state.interests.add(interest));
    syncInterests();
    syncKm();
  }

  function currentPayload() {
    return {
      city_id: $("#route-city").value,
      arrive: $("#route-arrive").value,
      leave: $("#route-leave").value,
      adults: Number($("#route-adults").value) || 1,
      children: Number($("#route-children").value) || 0,
      interests: [...state.interests],
      max_km: Number($("#route-km").value) || 8,
      pace: $("#route-pace").value,
      budget_total: parseMoney($("#route-budget").value),
      lodging_query: $("#route-lodging").value.trim(),
      lang: $("#route-lang").value,
    };
  }

  function parseMoney(text) {
    if (!text) return null;
    const clean = String(text).replace(/[^\d,.-]/g, "").replace(/\.(?=\d{3}\b)/g, "").replace(",", ".");
    const value = Number(clean);
    return Number.isFinite(value) && value > 0 ? value : null;
  }

  /* ---------------------------------------------------------------- */
  /* pequenos estados                                                  */
  /* ---------------------------------------------------------------- */
  function syncInterests() {
    $$(".interest").forEach((btn) => {
      const on = state.interests.has(btn.dataset.interest);
      btn.classList.toggle("active", on);
      btn.setAttribute("aria-pressed", on ? "true" : "false");
    });
  }

  function syncKm() {
    const out = $("#route-km-out");
    const input = $("#route-km");
    if (!input) return;
    const min = Number(input.min || 0);
    const max = Number(input.max || 100);
    const value = Number(input.value || 0);
    const pct = max > min ? ((value - min) / (max - min)) * 100 : 0;
    input.style.setProperty("--fill", `${Math.max(0, Math.min(100, pct))}%`);
    if (out) out.textContent = `${value} km`;
  }

  function syncAirbnb() {
    const link = $("#route-airbnb");
    if (!link || !state.meta) return;
    const city = state.meta.cities.find((c) => c.id === $("#route-city").value);
    if (!city) return;
    const guests = (Number($("#route-adults").value) || 1) + (Number($("#route-children").value) || 0);
    const params = new URLSearchParams({ adults: String(guests) });
    if ($("#route-arrive").value) params.set("checkin", $("#route-arrive").value);
    if ($("#route-leave").value) params.set("checkout", $("#route-leave").value);
    link.href = `https://www.airbnb.com.br/s/${encodeURIComponent(`${city.name}, ${city.region}`)}/homes?${params}`;
  }

  function status(message, kind = "info") {
    const box = $("#route-status");
    if (!box) return;
    box.className = `route-status ${message ? kind : ""}`;
    box.innerHTML = message ? message : "";
  }

  function busy(on) {
    state.busy = on;
    const button = $("#route-build");
    button.disabled = on;
    button.querySelector(".spinner").hidden = !on;
    button.querySelector(".btn-label").textContent = on ? "Montando o roteiro…" : "Montar roteiro";
    if (on) window.FilmAmbient?.start();
    else window.FilmAmbient?.stop();
  }

  /* ---------------------------------------------------------------- */
  /* construir                                                         */
  /* ---------------------------------------------------------------- */
  async function build(event) {
    event?.preventDefault();
    if (state.busy) return;
    const payload = currentPayload();
    if (!payload.arrive || !payload.leave) {
      status("Informe a data de chegada e a de volta.", "error");
      return;
    }
    if (payload.leave < payload.arrive) {
      status("A volta precisa ser depois da chegada.", "error");
      return;
    }
    busy(true);
    status("Buscando lugares reais, clima e distâncias. Na primeira vez pode levar até um minuto…");
    try {
      const res = await fetch("/api/itinerary", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Não consegui montar o roteiro.");
      state.itinerary = data.itinerary;
      localStorage.setItem(STORE, JSON.stringify(payload));
      status("");
      render(state.itinerary);
      $("#route-result").scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (err) {
      status(`⚠️ ${esc(err.message)}`, "error");
    } finally {
      busy(false);
    }
  }

  async function refine(event) {
    event?.preventDefault();
    const itin = state.itinerary;
    const field = $("#refine-text");
    const instruction = (field?.value || "").trim();
    if (!itin || !instruction) return;
    const button = $("#refine-send");
    button.disabled = true;
    button.textContent = "Ajustando…";
    try {
      const res = await fetch(`/api/itinerary/${itin.id}/refine`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ instruction, lang: itin.lang }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Não consegui ajustar.");
      state.itinerary = data.itinerary;
      render(state.itinerary);
      if (data.itinerary.refine_note) status(esc(data.itinerary.refine_note), "ok");
    } catch (err) {
      status(`⚠️ ${esc(err.message)}`, "error");
    } finally {
      button.disabled = false;
      button.textContent = "Ajustar";
    }
  }

  /* ---------------------------------------------------------------- */
  /* render                                                            */
  /* ---------------------------------------------------------------- */
  function render(itin) {
    const container = $("#route-result");
    container.innerHTML = `
      ${summaryCard(itin)}
      ${mapCard(itin)}
      <div class="route-days">${itin.days.map((day) => dayCard(day, itin)).join("")}</div>
      ${extrasCard(itin)}
      ${refineCard(itin)}
      ${exportCard(itin)}
    `;
    drawMap(itin);
    container.querySelectorAll("form").forEach((form) => {
      if (form.id === "refine-form") form.addEventListener("submit", refine);
    });
  }

  function summaryCard(itin) {
    const party = itin.party;
    const people = [
      `${party.adults} adulto${party.adults > 1 ? "s" : ""}`,
      party.children ? `${party.children} criança${party.children > 1 ? "s" : ""}` : "",
      party.infants ? `${party.infants} bebê${party.infants > 1 ? "s" : ""}` : "",
    ]
      .filter(Boolean)
      .join(" · ");

    const budget = itin.budget || {};
    const budgetHtml =
      budget.total == null
        ? ""
        : budget.left >= 0
        ? `<div class="route-budget ok"><span>${label(itin, "budget_left")}</span><strong>${money(budget.left)}</strong></div>`
        : `<div class="route-budget over"><span>${label(itin, "over_budget")}</span><strong>${money(Math.abs(budget.left))}</strong></div>`;

    const warning = itin.sources?.warning
      ? `<p class="route-warn">⚠️ ${esc(itin.sources.warning)}</p>`
      : "";
    const fullBase = itin.base.label || "centro da cidade";
    const shortBase = fullBase.split(",").slice(0, 2).join(",");
    const weatherNote = itin.days.some((day) => day.weather)
      ? ""
      : `<p class="route-help">A previsão do tempo cobre os próximos 16 dias. Como a viagem está mais longe, o clima aparece quando a data se aproximar.</p>`;

    return `
      <article class="route-card route-summary">
        <div class="route-summary-head">
          <div>
            <span class="kicker">${esc(itin.city.name)} · ${esc(itin.city.region)}</span>
            <h2>${fmtDate(itin.arrive)} → ${fmtDate(itin.leave)}</h2>
            <p class="muted small">${itin.nights} noite(s) · ${esc(people)} · ${esc(itin.days.length)} dia(s) de roteiro</p>
          </div>
          <div class="route-total">
            <span>${label(itin, "total")}</span>
            <strong>${money(itin.totals.grand)}</strong>
            <small>${label(itin, "not_included")}</small>
          </div>
        </div>
        ${itin.intro ? `<p class="route-intro">${esc(itin.intro)}</p>` : ""}
        <div class="route-stats">
          <div><span>${label(itin, "tickets")}</span><strong>${money(itin.totals.tickets)}</strong></div>
          <div><span>${label(itin, "food")}</span><strong>${money(itin.totals.food)}</strong></div>
          <div><span>${label(itin, "transport")}</span><strong>${money(itin.totals.transport)}</strong></div>
          <div class="route-base"><span>${label(itin, "from_lodging")}</span><strong title="${esc(fullBase)}">${esc(shortBase)}</strong></div>
        </div>
        ${weatherNote}
        ${budgetHtml}
        ${warning}
      </article>`;
  }

  function mapCard(itin) {
    return `
      <article class="route-card">
        <div class="route-card-head">
          <h3>Mapa do roteiro</h3>
          <div class="route-legend">
            ${itin.days
              .map(
                (day) =>
                  `<span><i style="background:${PALETTE[(day.n - 1) % PALETTE.length]}"></i>${label(itin, "day")} ${day.n}</span>`
              )
              .join("")}
          </div>
        </div>
        <div id="route-map" class="route-map" role="application" aria-label="Mapa do roteiro"></div>
        <p class="muted small">Toque nos pinos para abrir cada lugar. Mapa: OpenStreetMap.</p>
      </article>`;
  }

  function dayCard(day, itin) {
    const weather = day.weather || {};
    const weatherChip = weather.emoji
      ? `<span class="chip weather">${weather.emoji} ${esc(weather.label)} · ${Math.round(weather.tmin ?? 0)}°–${Math.round(
          weather.tmax ?? 0
        )}°C${weather.rain != null ? ` · ${weather.rain}% chuva` : ""}</span>`
      : "";
    const rows = day.timeline
      .map((item) => {
        const journey = item.journey;
        const travel = journey
          ? `<span class="route-meta">${journey.km} km · ${journey.minutes} min ${
              journey.mode === "walk" ? label(itin, "walk") : label(itin, "drive")
            }</span>`
          : "";
        const price = item.price_per_person
          ? `<span class="route-price">${money(item.price_per_person)} <small>${label(itin, "per_person")}${
              item.price_is_estimate ? ` · ${label(itin, "estimate")}` : ""
            }</small></span>`
          : "";
        return `
          <li class="${item.kind}">
            <span class="route-time">${esc(item.time)}</span>
            <div class="route-item">
              <div class="route-item-head">
                <strong>${esc(item.name)}</strong>
                <span class="route-cat">${esc(item.category_label)}</span>
              </div>
              <div class="route-item-meta">${travel}${price}</div>
              ${item.map_url ? `<a class="route-link" href="${esc(item.map_url)}" target="_blank" rel="noopener">ver no mapa ↗</a>` : ""}
            </div>
          </li>`;
      })
      .join("");

    return `
      <article class="route-card route-day" style="--day-color:${PALETTE[(day.n - 1) % PALETTE.length]}">
        <header class="route-day-head">
          <div>
            <h3><span class="route-day-num">${day.n}</span> ${esc(
              (day.title || "").replace(/^(dia|day|día)\s*\d+\s*[·:-]\s*/i, "")
            )}</h3>
            <p class="muted small">${fmtDate(day.date)} · ${esc(day.weekday)}</p>
          </div>
          <div class="route-chips">
            ${weatherChip}
            <span class="chip">${day.km} km</span>
            <span class="chip">${money(day.tickets_cost + day.food_cost + day.transport_cost)}</span>
          </div>
        </header>
        ${day.summary ? `<p class="route-day-summary">${esc(day.summary)}</p>` : ""}
        <ol class="route-timeline">${rows}</ol>
      </article>`;
  }

  function extrasCard(itin) {
    const tips = (itin.tips || []).map((tip) => `<li>${esc(tip)}</li>`).join("");
    const links = itin.links || {};
    const linkItems = [
      ["Airbnb", links.airbnb],
      ["Booking", links.booking],
      ["OpenStreetMap", links.osm],
      ["Google Maps", links.google_maps],
    ]
      .filter(([, url]) => url)
      .map(([name, url]) => `<li><a href="${esc(url)}" target="_blank" rel="noopener">${esc(name)} ↗</a></li>`)
      .join("");

    const weatherLinks = (itin.weather_links || [])
      .map(
        (item) =>
          `<li><a href="${esc(item.url)}" target="_blank" rel="noopener">${esc(item.name)} ↗</a> <span class="muted small">${esc(
            item.note
          )}</span></li>`
      )
      .join("");

    return `
      <div class="route-two">
        <article class="route-card">
          <h3>${label(itin, "tips")}</h3>
          <ul class="route-plain">${tips}</ul>
        </article>
        <article class="route-card">
          <h3>Links úteis</h3>
          <ul class="route-plain">${linkItems}</ul>
          ${weatherLinks ? `<h4 class="route-sub">Conferir o clima</h4><ul class="route-plain">${weatherLinks}</ul>` : ""}
        </article>
      </div>`;
  }

  function refineCard(itin) {
    return `
      <article class="route-card route-refine">
        <h3>Quer mudar algo?</h3>
        <p class="muted small">Escreva com suas palavras. Ex.: “menos museus”, “opções grátis”, “dia mais leve”, “até 5 km”.</p>
        <form id="refine-form" class="refine-form">
          <input id="refine-text" type="text" placeholder="Ex.: troque os museus por parques" autocomplete="off">
          <button class="primary" type="submit" id="refine-send">Ajustar</button>
        </form>
      </article>`;
  }

  function exportCard(itin) {
    return `
      <article class="route-card route-export">
        <div>
          <h3>Levar com você</h3>
          <p class="muted small">O guia sai com capa, mapa, dia a dia, valores e dicas — pronto para imprimir ou abrir no celular.</p>
        </div>
        <div class="route-actions">
          <a class="primary as-button" href="/api/itinerary/${itin.id}/export.pdf" download>
            ⬇ Baixar PDF
          </a>
          <a class="ghost as-button" href="/api/itinerary/${itin.id}/export.html" target="_blank" rel="noopener">
            🌐 Abrir HTML
          </a>
          <a class="ghost as-button" href="/api/itinerary/${itin.id}/export.html" download>
            ⬇ Baixar HTML
          </a>
        </div>
      </article>`;
  }

  function label(itin, key) {
    const dict = {
      pt: {
        day: "Dia", walk: "a pé", drive: "de carro", from_lodging: "Saindo de",
        tickets: "Entradas", food: "Alimentação", transport: "Deslocamentos",
        total: "Total estimado", per_person: "por pessoa", estimate: "estimativa",
        not_included: "não inclui passagens nem hospedagem",
        tips: "Dicas", budget_left: "Sobra do orçamento", over_budget: "Acima do orçamento em",
      },
      en: {
        day: "Day", walk: "on foot", drive: "by car", from_lodging: "Starting from",
        tickets: "Tickets", food: "Food", transport: "Local transport",
        total: "Estimated total", per_person: "per person", estimate: "estimate",
        not_included: "flights and lodging not included",
        tips: "Tips", budget_left: "Budget left", over_budget: "Over budget by",
      },
      es: {
        day: "Día", walk: "a pie", drive: "en coche", from_lodging: "Desde",
        tickets: "Entradas", food: "Comida", transport: "Desplazamientos",
        total: "Total estimado", per_person: "por persona", estimate: "estimación",
        not_included: "no incluye vuelos ni alojamiento",
        tips: "Consejos", budget_left: "Presupuesto restante", over_budget: "Por encima del presupuesto en",
      },
    };
    return (dict[itin.lang] || dict.pt)[key] || key;
  }

  /* ---------------------------------------------------------------- */
  /* mapa                                                              */
  /* ---------------------------------------------------------------- */
  function loadLeaflet() {
    if (window.L) return Promise.resolve(window.L);
    if (loadLeaflet.promise) return loadLeaflet.promise;
    loadLeaflet.promise = new Promise((resolve) => {
      const css = document.createElement("link");
      css.rel = "stylesheet";
      css.href = "https://unpkg.com/leaflet@1.9.4/dist/leaflet.css";
      document.head.appendChild(css);
      const script = document.createElement("script");
      script.src = "https://unpkg.com/leaflet@1.9.4/dist/leaflet.js";
      script.async = true;
      script.onload = () => resolve(window.L || null);
      script.onerror = () => resolve(null);
      document.head.appendChild(script);
      setTimeout(() => resolve(window.L || null), 6000);
    });
    return loadLeaflet.promise;
  }

  async function drawMap(itin) {
    const box = $("#route-map");
    if (!box) return;
    const points = [];
    itin.days.forEach((day) => {
      day.timeline.forEach((item) => {
        if (item.lat && item.lon) points.push({ ...item, day: day.n });
      });
    });
    if (!points.length) {
      box.innerHTML = `<p class="muted small">Sem coordenadas para desenhar o mapa.</p>`;
      return;
    }
    const leaflet = await loadLeaflet();
    if (!leaflet) {
      box.innerHTML = `
        <div class="route-map-fallback">
          <p class="muted small">Não foi possível carregar o mapa agora (conexão). Os endereços continuam nos links de cada parada.</p>
          <a class="ghost as-button" target="_blank" rel="noopener"
             href="https://www.openstreetmap.org/#map=13/${itin.city.lat}/${itin.city.lon}">Abrir no OpenStreetMap ↗</a>
        </div>`;
      return;
    }
    if (state.map) {
      state.map.remove();
      state.map = null;
    }
    const map = leaflet.map(box, { scrollWheelZoom: false });
    state.map = map;
    leaflet
      .tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19,
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
      })
      .addTo(map);

    const bounds = [];
    itin.days.forEach((day) => {
      const color = PALETTE[(day.n - 1) % PALETTE.length];
      const line = [];
      day.timeline.forEach((item) => {
        if (!item.lat || !item.lon) return;
        line.push([item.lat, item.lon]);
        bounds.push([item.lat, item.lon]);
        leaflet
          .circleMarker([item.lat, item.lon], {
            radius: 7,
            color: "#fff",
            weight: 2,
            fillColor: color,
            fillOpacity: 1,
          })
          .addTo(map)
          .bindPopup(`<strong>${esc(item.name)}</strong><br><span>${esc(item.category_label)} · ${esc(item.time)}</span>`);
      });
      if (line.length > 1) leaflet.polyline(line, { color, weight: 3, opacity: 0.55, dashArray: "6 6" }).addTo(map);
    });

    leaflet
      .marker([itin.base.lat, itin.base.lon])
      .addTo(map)
      .bindPopup(`<strong>${esc(itin.base.label || "Hospedagem")}</strong>`);
    bounds.push([itin.base.lat, itin.base.lon]);

    if (bounds.length === 1) map.setView(bounds[0], 14);
    else map.fitBounds(bounds, { padding: [28, 28] });
    setTimeout(() => map.invalidateSize(), 200);
  }

  /* ---------------------------------------------------------------- */
  /* endereço da hospedagem                                            */
  /* ---------------------------------------------------------------- */
  async function checkLodging() {
    const query = $("#route-lodging").value.trim();
    const out = $("#route-lodging-result");
    if (!query) {
      out.textContent = "Escreva o endereço para eu testar.";
      return;
    }
    out.textContent = "Procurando o endereço…";
    try {
      const params = new URLSearchParams({ q: query, city: $("#route-city").value });
      const res = await fetch(`/api/geocode?${params}`);
      const data = await res.json();
      if (!data.result) {
        out.textContent = "Não achei esse endereço. Tente incluir o bairro ou a cidade.";
        return;
      }
      out.innerHTML = `✓ ${esc(data.result.label)} <span class="muted small">(${data.result.provider})</span>`;
    } catch {
      out.textContent = "Não consegui verificar agora. O roteiro vai usar o centro da cidade.";
    }
  }

  /* ---------------------------------------------------------------- */
  /* eventos                                                           */
  /* ---------------------------------------------------------------- */
  function bind() {
    $("#route-form").addEventListener("submit", build);
    $("#route-lodging-check").addEventListener("click", checkLodging);
    $("#route-airbnb").addEventListener("click", (event) => {
      syncAirbnb();
      if (!/airbnb/.test($("#route-airbnb").href)) event.preventDefault();
    });
    $("#route-km").addEventListener("input", syncKm);
    $$("#route-interests .interest").forEach((btn) =>
      btn.addEventListener("click", () => {
        const key = btn.dataset.interest;
        if (state.interests.has(key)) state.interests.delete(key);
        else state.interests.add(key);
        syncInterests();
      })
    );
    ["#route-city", "#route-adults", "#route-children"].forEach((sel) =>
      $(sel).addEventListener("change", syncAirbnb)
    );
    $("#route-to-flights").addEventListener("click", () => {
      const city = state.meta?.cities.find((c) => c.id === $("#route-city").value);
      applyView("form");
      if (city) {
        const dest = $("#destination");
        dest.value = city.label;
        dest.dispatchEvent(new Event("input", { bubbles: true }));
        dest.focus();
      }
    });
  }

  let activated = false;
  async function activate() {
    try {
      const meta = await loadMeta();
      fillCities(meta);
      if (!activated) {
        defaults(meta);
        restore();
        bind();
        syncAirbnb();
        syncKm();
        activated = true;
      }
    } catch {
      status("Não consegui carregar os destinos. O servidor está rodando?", "error");
    }
  }

  window.Roteiro = { activate };

  document.addEventListener("DOMContentLoaded", () => {
    if (localStorage.getItem("view") === "route" && typeof applyView === "function") {
      applyView("route", false);
    }
  });
})();
