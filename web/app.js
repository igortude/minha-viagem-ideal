/* Minha Viagem Ideal — front-end sem dependências */

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

const brl = new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL", maximumFractionDigits: 0 });
const brl2 = new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL", minimumFractionDigits: 2 });
const money = (v) => (v == null ? "—" : brl.format(v));

const state = {
  meta: null,
  settings: null,
  ollama: null,
  origin: null,
  destination: null,
  pax: { adults: 2, children: 0, infants: 0 },
  result: null,
  payload: null,
  sort: "best",
  filterMode: "all",
  filterCarrier: "all",
  filterSource: "all",
  rows: [],
  filterPeriod: "all",
  watches: [],
  history: [],
  chat: [],
  view: "chat",
  quick: [],
};

const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

let recorder = null;
let recordChunks = [];
let recording = false;

const norm = (s) =>
  (s || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim();

/* ------------------------------------------------------------------ */
/* utilidades                                                          */
/* ------------------------------------------------------------------ */
function toast(message) {
  const el = $("#toast");
  el.textContent = message;
  el.classList.add("show");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => el.classList.remove("show"), 2600);
}

function hhmm(iso) {
  if (!iso) return "--:--";
  return iso.slice(11, 16);
}

function dayShift(fromIso, toIso) {
  if (!fromIso || !toIso) return 0;
  const a = new Date(fromIso.slice(0, 10) + "T12:00:00");
  const b = new Date(toIso.slice(0, 10) + "T12:00:00");
  return Math.round((b - a) / 86400000);
}

function dateLabel(iso, opts = { weekday: "short", day: "2-digit", month: "short" }) {
  if (!iso) return "";
  const d = new Date(iso.slice(0, 10) + "T12:00:00");
  return new Intl.DateTimeFormat("pt-BR", opts).format(d).replace(".", "");
}

function duration(min) {
  const h = Math.floor(min / 60);
  const m = min % 60;
  if (h && m) return `${h}h${String(m).padStart(2, "0")}`;
  if (h) return `${h}h`;
  return `${m}min`;
}

function stopsLabel(n) {
  if (!n) return "direto";
  return n === 1 ? "1 parada" : `${n} paradas`;
}

function paxLabel(pax) {
  const parts = [];
  if (pax.adults) parts.push(`${pax.adults} adulto${pax.adults > 1 ? "s" : ""}`);
  if (pax.children) parts.push(`${pax.children} criança${pax.children > 1 ? "s" : ""}`);
  if (pax.infants) parts.push(`${pax.infants} bebê${pax.infants > 1 ? "s" : ""}`);
  return parts.join(" + ");
}

/* ------------------------------------------------------------------ */
/* combobox de cidades                                                 */
/* ------------------------------------------------------------------ */
function createCombobox(rootId, onSelect) {
  const root = $("#" + rootId);
  const input = $("input", root);
  const list = $(".combo-list", root);
  let items = [];
  let active = -1;

  const close = () => {
    list.hidden = true;
    input.setAttribute("aria-expanded", "false");
    active = -1;
  };

  function renderList() {
    if (!items.length) {
      list.innerHTML = `<li class="empty">Nenhuma cidade encontrada</li>`;
      list.hidden = false;
      input.setAttribute("aria-expanded", "true");
      return;
    }
    list.innerHTML = items
      .map(
        (c, i) => `
        <li role="option" data-id="${c.id}" class="${i === active ? "active" : ""}">
          <span class="city">${c.label}${c.country !== "Brasil" ? ` <small>${c.country}</small>` : ""}</span>
          ${c.air ? `<span class="iata">${c.air}</span>` : `<small>ônibus</small>`}
        </li>`
      )
      .join("");
    list.hidden = false;
    input.setAttribute("aria-expanded", "true");
  }

  function filter(query) {
    const q = norm(query);
    if (!q) return [];
    const scored = [];
    for (const c of state.meta.cities) {
      const name = norm(c.name);
      const hay = `${name} ${norm(c.region)} ${norm(c.country)} ${c.air || ""}`;
      if (!hay.includes(q)) continue;
      let score = name.startsWith(q) ? 0 : 1;
      score += c.country === "Brasil" ? 0 : 1;
      scored.push([score, name.length, c]);
    }
    scored.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    return scored.slice(0, 8).map((x) => x[2]);
  }

  input.addEventListener("input", () => {
    onSelect(null);
    items = filter(input.value);
    active = -1;
    if (input.value.trim()) renderList();
    else close();
  });

  input.addEventListener("focus", () => {
    if (input.value.trim() && !state[input.id]) {
      items = filter(input.value);
      renderList();
    }
  });

  input.addEventListener("keydown", (e) => {
    if (list.hidden) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (!items.length) return;
      active = e.key === "ArrowDown" ? (active + 1) % items.length : (active - 1 + items.length) % items.length;
      renderList();
    } else if (e.key === "Enter" && active >= 0) {
      e.preventDefault();
      choose(items[active]);
    } else if (e.key === "Escape") {
      close();
    }
  });

  list.addEventListener("mousedown", (e) => {
    const li = e.target.closest("li[data-id]");
    if (li) {
      e.preventDefault();
      choose(state.meta.cities.find((c) => c.id === li.dataset.id));
    }
  });

  document.addEventListener("click", (e) => {
    if (!root.contains(e.target)) close();
  });

  function choose(city) {
    if (!city) return;
    input.value = city.label;
    onSelect(city);
    close();
  }

  return {
    set(city) {
      if (!city) return;
      input.value = city.label;
      onSelect(city);
    },
    clear() {
      input.value = "";
      onSelect(null);
    },
    root,
  };
}

/* ------------------------------------------------------------------ */
/* inicialização                                                       */
/* ------------------------------------------------------------------ */
async function init() {
  const savedTheme = localStorage.getItem("theme");
  if (savedTheme) document.documentElement.setAttribute("data-theme", savedTheme);

  $("#theme-toggle").addEventListener("click", () => {
    const current = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", current);
    localStorage.setItem("theme", current);
  });

  try {
    const [metaRes, settingsRes] = await Promise.all([fetch("/api/meta"), fetch("/api/settings")]);
    state.meta = await metaRes.json();
    const s = await settingsRes.json();
    state.settings = s.settings;
    state.ollama = s.ollama;
  } catch (err) {
    toast("Não foi possível carregar o app. O servidor está rodando?");
    return;
  }

  $("#depart").value = state.meta.defaults.depart;
  $("#depart").min = state.meta.today;
  $("#ret").value = state.meta.defaults.ret;
  $("#ret").min = state.meta.defaults.depart;

  window.TripPanel?.init(state.meta);

  $("#rules").textContent = Object.values(state.meta.pricing_rules).join(" · ");

  renderSources();
  renderQuickRoutes();
  setupPax();
  setupCombos();
  setupForm();
  setupSorts();
  setupDialog();
  setupSetupBanner();
  setupViews();
  setupChat();
  setupSettings();
  setupMic();

  const savedView = localStorage.getItem("view");
  applyView(savedView || (state.settings.resolved_llm === "none" ? "form" : "chat"), false);
  seedChat();
  renderChat();
  refreshChatBadge();
  loadWatches();
}

function renderSources() {
  const el = $("#sources");
  el.innerHTML = `
    <span class="source-pill live">
      <span class="dot"></span> Voos: Google Voos
    </span>
    <span class="source-pill live"><span class="dot"></span> Ônibus: ClickBus</span>`;
}

function setupSetupBanner() {
  const banner = $("#setup-banner");
  if (state.meta.providers.air.live || localStorage.getItem("setup-dismissed") === "1") return;
  banner.hidden = false;
  $("#setup-dismiss").addEventListener("click", () => {
    banner.hidden = true;
    localStorage.setItem("setup-dismissed", "1");
  });
}

const QUICK_ROUTES = [
  ["sao-paulo-sp", "rio-de-janeiro-rj"],
  ["curitiba-pr", "sao-paulo-sp"],
  ["brasilia-df", "salvador-ba"],
  ["recife-pe", "fortaleza-ce"],
  ["porto-alegre-rs", "florianopolis-sc"],
  ["belo-horizonte-mg", "rio-de-janeiro-rj"],
];

function renderQuickRoutes() {
  const wrap = $("#quick-routes");
  wrap.innerHTML = QUICK_ROUTES.map(([a, b]) => {
    const ca = state.meta.cities.find((c) => c.id === a);
    const cb = state.meta.cities.find((c) => c.id === b);
    if (!ca || !cb) return "";
    return `<button type="button" data-a="${a}" data-b="${b}">${ca.name} → ${cb.name}</button>`;
  }).join("");

  wrap.addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-a]");
    if (!btn) return;
    const a = state.meta.cities.find((c) => c.id === btn.dataset.a);
    const b = state.meta.cities.find((c) => c.id === btn.dataset.b);
    combos.origin.set(a);
    combos.destination.set(b);
    doSearch();
  });
}

function setupPax() {
  const defaults = state.meta.defaults;
  for (const key of ["adults", "children", "infants"]) {
    if (Number.isFinite(Number(defaults[key]))) state.pax[key] = Number(defaults[key]);
  }
  $$(".pax").forEach((row) => {
    const key = row.dataset.pax;
    const out = $("output", row);
    $$("button[data-step]", row).forEach((btn) => {
      btn.addEventListener("click", () => {
        const step = Number(btn.dataset.step);
        setPax(key, state.pax[key] + step);
      });
    });
    out.textContent = state.pax[key];
  });
}

function setPax(key, value) {
  const total = state.pax.adults + state.pax.children + state.pax.infants;
  const limits = { adults: [1, 9], children: [0, 8], infants: [0, state.pax.adults] };
  let [min, max] = limits[key];
  if (key === "infants") max = Math.min(max, state.pax.adults);
  value = Math.max(min, Math.min(max, value));
  if (total - state.pax[key] + value > 9) {
    toast("Máximo de 9 passageiros por busca.");
    return;
  }
  state.pax[key] = value;
  const row = $(`.pax[data-pax="${key}"]`);
  $("output", row).textContent = value;
  refreshStepperLimits();
}

// painel da viagem -> contadores do formulário
window.syncFormPax = (previous, next) => {
  for (const key of ["adults", "children", "infants"]) {
    const before = Number(previous?.[key]);
    const after = Number(next?.[key]);
    if (!Number.isFinite(before) || !Number.isFinite(after)) continue;
    if (state.pax[key] === before) setPax(key, after);
  }
};

function refreshStepperLimits() {
  $$(".pax").forEach((row) => {
    const key = row.dataset.pax;
    const total = state.pax.adults + state.pax.children + state.pax.infants;
    const [down, up] = $$("button[data-step]", row);
    down.disabled = key === "adults" ? state.pax.adults <= 1 : state.pax[key] <= 0;
    up.disabled = total >= 9 || (key === "infants" && state.pax.infants >= state.pax.adults);
  });
}

let combos = {};

window.startTripSearch = async (values) => {
  if (!state.meta) return;
  const trip = values || window.TripPanel?.values?.();
  if (!trip) {
    toast("Preencha a viagem no painel acima.");
    return;
  }
  const origin = state.meta.cities.find((c) => c.id === trip.origin);
  const destination = state.meta.cities.find((c) => c.id === trip.destination);
  if (!origin || !destination) {
    toast("Escolha a origem e o destino no painel.");
    return;
  }
  state.origin = origin;
  state.destination = destination;
  combos.origin?.set(origin);
  combos.destination?.set(destination);
  state.pax = {
    adults: Number(trip.adults) || 1,
    children: Number(trip.children) || 0,
    infants: Number(trip.infants) || 0,
  };
  $$(".pax").forEach((row) => ($("output", row).textContent = state.pax[row.dataset.pax]));
  refreshStepperLimits();
  $("#depart").value = trip.depart;
  $("#ret").value = trip.ret || "";
  applyModes(["air", "bus"]);

  const button = $("#trip-search");
  const label = button?.innerHTML;
  if (button) {
    button.disabled = true;
    button.innerHTML = `<span class="spinner"></span> Buscando em todas as empresas…`;
  }
  try {
    const data = await doSearch();
    if (data) $("#results").scrollIntoView({ behavior: "smooth", block: "start" });
  } finally {
    if (button) {
      button.disabled = false;
      button.innerHTML = label;
    }
  }
};

function setupCombos() {
  combos.origin = createCombobox("origin-combo", (city) => (state.origin = city));
  combos.destination = createCombobox("destination-combo", (city) => (state.destination = city));

  combos.origin.set(state.meta.cities.find((c) => c.id === state.meta.defaults.origin));
  combos.destination.set(state.meta.cities.find((c) => c.id === state.meta.defaults.destination));

  $("#swap").addEventListener("click", () => {
    const a = state.origin;
    const b = state.destination;
    if (!a || !b) return;
    combos.origin.set(b);
    combos.destination.set(a);
  });

  $("#depart").addEventListener("change", () => {
    $("#ret").min = $("#depart").value;
    if ($("#ret").value && $("#ret").value < $("#depart").value) $("#ret").value = "";
  });
}

function applyModes(modes) {
  const set = new Set(modes);
  $("#mode-air").checked = set.has("air");
  $("#mode-bus").checked = set.has("bus");
  const key = [...set].sort().join(",");
  $$(".mode-chip").forEach((btn) => {
    const own = btn.dataset.modes.split(",").sort().join(",");
    const on = own === key;
    btn.classList.toggle("active", on);
    btn.setAttribute("aria-pressed", on ? "true" : "false");
  });
}

function selectedModes() {
  const modes = [];
  if ($("#mode-air").checked) modes.push("air");
  if ($("#mode-bus").checked) modes.push("bus");
  return modes;
}

function setupForm() {
  $$(".mode-chip").forEach((btn) =>
    btn.addEventListener("click", () => applyModes(btn.dataset.modes.split(",")))
  );

  $("#search-form").addEventListener("submit", (e) => {
    e.preventDefault();
    doSearch();
  });
}

function currentPayload() {
  const modes = selectedModes();
  return {
    origin: state.origin?.id,
    destination: state.destination?.id,
    depart: $("#depart").value,
    ret: $("#ret").value || null,
    adults: state.pax.adults,
    children: state.pax.children,
    infants: state.pax.infants,
    modes,
    cabin: $("#cabin").value,
    refresh: true,
  };
}

async function doSearch(overrides = {}) {
  const payload = { ...currentPayload(), ...overrides };

  if (!state.origin || !state.destination) {
    toast("Escolha a origem e o destino na lista.");
    return;
  }
  if (!payload.depart) {
    toast("Escolha a data de ida.");
    return;
  }
  if (!payload.modes.length) {
    toast("Selecione pelo menos um tipo de transporte.");
    return;
  }

  state.payload = payload;
  setLoading(true);

  try {
    const res = await fetch("/api/compare", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Erro na busca");

    state.result = data;
    state.sort = "best";
    state.filterMode = "all";
    state.filterCarrier = "all";
    state.filterSource = "all";
    const tripPeriod = window.TripPanel?.period?.() || "any";
    state.filterPeriod = tripPeriod === "any" ? "all" : tripPeriod;
    renderResults();
    $("#flex-card").hidden = true;
    loadHistory();
    return data;
  } catch (err) {
    setLoading(false);
    $("#empty-state").hidden = false;
    toast(err.message || "Não foi possível buscar agora.");
    return null;
  }
}

function setLoading(on) {
  $("#search-btn").disabled = on;
  $(".spinner", $("#search-btn")).hidden = !on;
  $("#loading").hidden = !on;
  if (on) {
    $("#empty-state").hidden = true;
    $("#result-content").hidden = true;
  }
}

/* ------------------------------------------------------------------ */
/* resultados                                                          */
/* ------------------------------------------------------------------ */
function normalizedRows() {
  const result = state.result;
  const raw = result?.rows || result?.offers || [];
  return raw.map((r) => ({
    ...r,
    company: r.company || r.out?.carrier || "—",
    source: r.source || r.provider || "—",
    direction: r.direction || "round",
    live: r.live ?? !r.is_estimate,
    fare_label: r.fare_label || (result?.query?.ret ? "ida e volta" : "somente ida"),
    total_family: r.total_family ?? r.price_adult,
    price_adult: r.price_adult ?? r.total_family,
    out: r.out || {},
  }));
}

const DIRECTION_LABELS = { out: "Ida", ret: "Volta", round: "Ida e volta", oneway: "Somente ida" };

function renderResults() {
  const result = state.result;
  if (!result) return;
  setLoading(false);
  $("#empty-state").hidden = true;
  $("#result-content").hidden = false;

  const { query, summary } = result;
  state.rows = normalizedRows();
  const hasEstimate = state.rows.some((row) => row.is_estimate);
  const priceLabel = hasEstimate
    ? "Menor total encontrado (inclui simulações)"
    : query.ret
      ? "Menor total ida e volta para a família"
      : "Menor total só de ida para a família";

  $("#summary-title").textContent = `${query.origin_label} → ${query.destination_label}`;
  const trip = query.ret
    ? `${dateLabel(query.depart)} a ${dateLabel(query.ret)}`
    : `${dateLabel(query.depart)} · somente ida`;
  const cheapest = summary.cheapest ?? (state.rows.length ? Math.min(...state.rows.map((r) => r.total_family)) : null);
  $("#summary-sub").innerHTML = `${trip} · ${paxLabel(query)}<br>
    ${cheapest != null
      ? `${priceLabel}: <strong class="price-hero">${brl2.format(cheapest)}</strong>`
      : "Nenhuma empresa retornou preço para esta data."}`;

  renderResultSources();
  renderBestOptions();

  const warn = $("#warnings");
  if (result.warnings?.length) {
    warn.hidden = false;
    warn.innerHTML = result.warnings.map((w) => `<div>⚠️ ${esc(w)}</div>`).join("");
  } else {
    warn.hidden = true;
  }

  renderFilters();
  renderOffers();

  const rules = Object.values(result.pricing_rules || {}).join("<br>");
  $("#disclaimer").innerHTML =
    rules +
    (hasEstimate ? "<br>Linhas marcadas como simulação não são opções à venda." : "") +
    "<br>Voos: preço por pessoa retornado pelo Google Voos; o total da família aplica as regras acima. Confirme a tarifa no site antes de comprar.";
}

function renderResultSources() {
  const box = $("#sources-strip");
  const sources = state.result.sources || [];
  if (!sources.length) {
    box.hidden = true;
    return;
  }
  box.hidden = false;
  box.innerHTML = sources
    .map((source) => {
      const mode = source.mode === "air" ? "✈" : source.mode === "bus" ? "🚌" : "";
      const count = source.count ?? state.rows.length;
      const status = source.live
        ? `<span class="dot live" aria-hidden="true"></span> ${count} ${count === 1 ? "opção real" : "opções reais"}`
        : `<span class="dot off" aria-hidden="true"></span> ${esc(source.detail || "sem resultado agora")}`;
      const ms = source.live && source.ms ? ` · ${(source.ms / 1000).toFixed(1)}s` : "";
      return `<span class="source-chip ${source.live ? "ok" : "fail"}">
        <b>${mode} ${esc(source.name)}</b>
        <span>${status}${ms}</span>
      </span>`;
    })
    .join("");
}

function renderBestOptions() {
  const box = $("#best-options");
  const combos = (state.result.combos || []).filter((c) => c.total_family);
  if (!combos.length) {
    box.hidden = true;
    box.innerHTML = "";
    return;
  }
  box.hidden = false;
  const isRound = Boolean(state.result.query?.ret);
  box.innerHTML = combos
    .map((combo) => {
      const isBus = combo.mode === "bus";
      const title = isBus ? "🚌 Ônibus" : "✈ Avião";
      const detail =
        isBus && combo.out && combo.ret
          ? `${combo.out.company} (ida) + ${combo.ret.company} (volta)`
          : isBus && combo.out
            ? `${combo.out.company} · só ida`
            : `${combo.out?.company || ""} · ${isRound ? "ida e volta" : "só ida"}`;
      const cta = isBus ? "Abrir ClickBus" : `Abrir ${combo.provider || "Google Voos"}`;
      const link = combo.out?.booking_url || "#";
      return `<article class="best-option ${isBus ? "bus" : "air"}">
        <span class="best-kicker">${title}</span>
        <strong class="best-price">${brl2.format(combo.total_family)}</strong>
        <span class="best-per">${brl2.format(combo.per_person)} por pessoa</span>
        <span class="best-detail">${esc(detail)}</span>
        <a class="cta small" href="${esc(link)}" target="_blank" rel="noopener">${esc(cta)} ↗</a>
      </article>`;
    })
    .join("");
}

function filteredOffers() {
  let offers = [...(state.rows || [])];
  if (state.filterMode !== "all") offers = offers.filter((o) => o.mode === state.filterMode);
  if (state.filterSource !== "all") offers = offers.filter((o) => o.source === state.filterSource);
  if (state.filterPeriod !== "all") offers = offers.filter((o) => matchesPeriod(o.out.depart_at, state.filterPeriod));
  return offers;
}

const PERIOD_LABELS = { morning: "☀ Manhã", afternoon: "Tarde", night: "🌙 Noite" };

function periodOf(isoString) {
  const hour = Number(String(isoString || "").slice(11, 13));
  if (!Number.isFinite(hour)) return "any";
  if (hour >= 5 && hour <= 11) return "morning";
  if (hour >= 12 && hour <= 17) return "afternoon";
  return "night";
}

function matchesPeriod(isoString, period) {
  if (period === "all") return true;
  return periodOf(isoString) === period;
}

function sortOffers(offers) {
  const score = (o) => o.total_family * (1 + (o.out.stops || 0) * 0.12) + (o.out.duration_min || 0) * 0.45;
  const sorters = {
    // trechos de volta (só a volta) ficam abaixo das opções completas
    best: (a, b) => (a.direction === "ret" ? 1 : 0) - (b.direction === "ret" ? 1 : 0) || score(a) - score(b),
    cheapest: (a, b) => a.total_family - b.total_family,
    fastest: (a, b) => (a.out.duration_min || 0) + (a.ret?.duration_min || 0) - ((b.out.duration_min || 0) + (b.ret?.duration_min || 0)),
    direct: (a, b) => (a.out.stops || 0) - (b.out.stops || 0) || a.total_family - b.total_family,
  };
  return offers.sort(sorters[state.sort] || sorters.best);
}

function renderFilters() {
  const wrap = $("#filters");
  const rows = state.rows || [];
  const modes = [...new Set(rows.map((o) => o.mode))];
  const sources = [...new Set(rows.map((o) => o.source))];
  const periods = [...new Set(rows.map((o) => periodOf(o.out.depart_at)))].filter((p) => p !== "any");

  const modeChips =
    modes.length > 1
      ? `<button class="filter-chip ${state.filterMode === "all" ? "active" : ""}" data-mode="all">Tudo</button>` +
        modes
          .map(
            (m) =>
              `<button class="filter-chip ${state.filterMode === m ? "active" : ""}" data-mode="${m}">${
                m === "air" ? "✈ Aéreo" : "🚌 Ônibus"
              }</button>`
          )
          .join("")
      : "";

  const sourceChips =
    sources.length > 1
      ? `<button class="filter-chip ${state.filterSource === "all" ? "active" : ""}" data-source="all">Todas as fontes</button>` +
        sources
          .map(
            (c) =>
              `<button class="filter-chip ${state.filterSource === c ? "active" : ""}" data-source="${esc(c)}">${esc(c)}</button>`
          )
          .join("")
      : "";

  const periodChips =
    periods.length > 1
      ? `<button class="filter-chip ${state.filterPeriod === "all" ? "active" : ""}" data-period="all">Qualquer horário</button>` +
        periods
          .map(
            (p) =>
              `<button class="filter-chip ${state.filterPeriod === p ? "active" : ""}" data-period="${p}">${
                PERIOD_LABELS[p] || p
              }</button>`
          )
          .join("")
      : "";

  wrap.innerHTML = modeChips + sourceChips + periodChips;
}

function companyMark(name) {
  return (name || "?")
    .replace(/[^A-Za-zÀ-ÿ0-9 ]/g, "")
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((word) => word[0])
    .join("")
    .toUpperCase();
}

function renderOffers() {
  const wrap = $("#offer-list");
  let rows = sortOffers(filteredOffers());

  if (!rows.length && state.filterPeriod !== "all" && state.rows?.length) {
    state.filterPeriod = "all";
    renderFilters();
    rows = sortOffers(filteredOffers());
    toast("Nenhuma opção no horário escolhido — mostrando todos os horários.");
  }

  if (!rows.length) {
    wrap.innerHTML = `<div class="empty-state"><h2>Nada com esses filtros</h2><p>Remova o filtro para ver as outras opções.</p></div>`;
    return;
  }

  const cheapest = Math.min(...rows.map((o) => o.total_family));
  const cheapestOut = Math.min(...rows.filter((o) => o.direction === "out").map((o) => o.total_family));
  const cheapestRet = Math.min(...rows.filter((o) => o.direction === "ret").map((o) => o.total_family));
  const paxCount = state.result.query.pax;

  wrap.innerHTML = `<div class="compare-table" role="table" aria-label="Empresas, horários e preços">
    <div class="cmp-head" role="row">
      <span role="columnheader">Empresa</span>
      <span role="columnheader">Horário</span>
      <span role="columnheader">Duração</span>
      <span role="columnheader">Por pessoa</span>
      <span role="columnheader">Família</span>
      <span role="columnheader"><span class="sr-only">Abrir no site</span></span>
    </div>
    ${rows
      .map((o) => {
        const isBest = o.total_family === cheapest;
        const isBestLeg =
          (o.direction === "out" && o.total_family === cheapestOut) ||
          (o.direction === "ret" && o.total_family === cheapestRet);
        const bestTag =
          o.direction === "out" ? "menor ida" : o.direction === "ret" ? "menor volta" : "menor preço";
        const days = dayShift(o.out.depart_at, o.out.arrive_at);
        const stops = stopsLabel(o.out.stops || 0);
        const logo = o.logo
          ? `<img src="${esc(o.logo)}" alt="" loading="lazy" onerror="this.remove()">`
          : `<span class="mark">${esc(companyMark(o.company))}</span>`;
        return `<div class="cmp-row ${isBest ? "best" : ""} ${o.is_estimate ? "estimate" : ""}" role="row">
          <div class="cmp-company" role="cell">
            <span class="cmp-logo">${logo}</span>
            <div class="cmp-company-text">
              <strong title="${esc(o.company)}">${esc(o.company)}</strong>
              <small>
                <span class="dot ${o.live ? "live" : "off"}" aria-hidden="true"></span>
                ${esc(o.source)}${o.service && o.service !== "voo" ? ` · ${esc(o.service)}` : ""}
                <span class="tag direction ${o.direction}">${DIRECTION_LABELS[o.direction] || "Ida e volta"}</span>
                ${isBest || isBestLeg ? `<span class="tag best">${bestTag}</span>` : ""}
                ${o.is_estimate ? `<span class="tag estimate">simulação</span>` : ""}
              </small>
            </div>
          </div>
          <div class="cmp-time" role="cell" data-label="Horário">
            <span>${hhmm(o.out.depart_at)} <span class="arrow">→</span> ${hhmm(o.out.arrive_at)}${days ? `<sup>+${days}</sup>` : ""}</span>
            <small>${dateLabel(o.out.depart_at)}${o.connections?.length ? ` · ${o.connections.length} trecho${o.connections.length > 1 ? "s" : ""}` : ""}</small>
          </div>
          <div class="cmp-dur" role="cell" data-label="Duração">
            <span>${duration(o.out.duration_min || 0)}</span>
            <small>${stops}</small>
          </div>
          <div class="cmp-price" role="cell" data-label="Por pessoa">
            <span>${brl2.format(o.price_adult)}</span>
            <small>${o.direction === "out" || o.direction === "ret" ? "este trecho" : "por pessoa"}</small>
          </div>
          <div class="cmp-total" role="cell" data-label="Família">
            <span>${brl2.format(o.total_family)}</span>
            <small>${paxCount} pessoa${paxCount > 1 ? "s" : ""}${o.is_estimate ? " · estimado" : ""}</small>
          </div>
          <div class="cmp-action" role="cell">
            <a class="open-site" href="${esc(o.booking_url)}" target="_blank" rel="noopener" aria-label="Abrir ${esc(o.company)} no site">Abrir <span aria-hidden="true">↗</span></a>
            ${o.seats_left && o.seats_left <= 4 ? `<small class="seats">restam ${o.seats_left}</small>` : ""}
          </div>
        </div>`;
      })
      .join("")}
  </div>`;
}

function setupSorts() {
  $$(".sort").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.sort = btn.dataset.sort;
      $$(".sort").forEach((b) => {
        b.classList.toggle("active", b === btn);
        b.setAttribute("aria-selected", b === btn ? "true" : "false");
      });
      if (state.result) renderOffers();
    });
  });

  $("#filters").addEventListener("click", (e) => {
    const btn = e.target.closest("button");
    if (!btn) return;
    if (btn.dataset.mode) state.filterMode = btn.dataset.mode;
    if (btn.dataset.source) state.filterSource = btn.dataset.source;
    if (btn.dataset.carrier) state.filterCarrier = btn.dataset.carrier;
    if (btn.dataset.period) state.filterPeriod = btn.dataset.period;
    renderFilters();
    renderOffers();
  });
}

/* ------------------------------------------------------------------ */
/* flexibilidade de datas + histórico                                  */
/* ------------------------------------------------------------------ */
async function loadFlex(payload) {
  const card = $("#flex-card");
  const wrap = $("#flex-bars");
  wrap.innerHTML = `<span class="muted small">calculando…</span>`;
  card.hidden = false;

  try {
    const res = await fetch("/api/flex", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...payload, window: 3 }),
    });
    const data = await res.json();
    if (!res.ok || !data.dates?.length) {
      card.hidden = true;
      return;
    }

    wrap.innerHTML = data.dates
      .map((d) => {
        const isActive = d.date === state.payload.depart;
        const isBest = d.date === data.best;
        return `<button type="button" class="flex-day ${isActive ? "active" : ""} ${isBest && !isActive ? "best" : ""}"
                        data-date="${d.date}" title="${dateLabel(d.date, { weekday: "long", day: "2-digit", month: "long" })}">
          <div class="dow">${dateLabel(d.date, { weekday: "short" })}</div>
          <div class="dnum">${d.date.slice(8, 10)}/${d.date.slice(5, 7)}</div>
          <div class="dprice">${money(d.cheapest)}</div>
        </button>`;
      })
      .join("");

    wrap.onclick = (e) => {
      const btn = e.target.closest("button[data-date]");
      if (!btn) return;
      const delta = Math.round(
        (new Date(btn.dataset.date + "T12:00:00") - new Date(state.payload.depart + "T12:00:00")) / 86400000
      );
      $("#depart").value = btn.dataset.date;
      if (state.payload.ret) {
        const ret = new Date(state.payload.ret + "T12:00:00");
        ret.setDate(ret.getDate() + delta);
        const iso = ret.toISOString().slice(0, 10);
        $("#ret").value = iso;
      }
      doSearch();
    };
  } catch {
    card.hidden = true;
  }
}

async function loadHistory() {
  if (!state.result) return;
  const { origin, destination } = state.result.query;
  try {
    const res = await fetch(`/api/history?origin=${encodeURIComponent(origin)}&destination=${encodeURIComponent(destination)}`);
    const data = await res.json();
    state.history = data.history || [];
  } catch {
    state.history = [];
  }
  renderTrend();
}

function renderTrend() {
  const card = $("#trend-card");
  const points = state.history.map((h) => h.cheapest).filter((v) => v != null);
  if (points.length < 2) {
    card.hidden = true;
    return;
  }
  card.hidden = false;

  const first = points[0];
  const last = points[points.length - 1];
  const diff = last - first;
  $("#trend-label").textContent =
    points.length + " buscas · " +
    (Math.abs(diff) < 1
      ? "estável"
      : `${diff < 0 ? "caiu" : "subiu"} ${money(Math.abs(diff))}`);

  const canvas = $("#trend-canvas");
  const dpr = window.devicePixelRatio || 1;
  const width = canvas.clientWidth || 600;
  const height = 70;
  canvas.width = width * dpr;
  canvas.height = height * dpr;
  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);
  ctx.clearRect(0, 0, width, height);

  const min = Math.min(...points);
  const max = Math.max(...points);
  const pad = 8;
  const x = (i) => pad + (i * (width - pad * 2)) / Math.max(1, points.length - 1);
  const y = (v) => (max === min ? height / 2 : pad + ((max - v) * (height - pad * 2)) / (max - min));

  const styles = getComputedStyle(document.documentElement);
  const accent = styles.getPropertyValue("--accent").trim() || "#4f46e5";

  const gradient = ctx.createLinearGradient(0, 0, 0, height);
  gradient.addColorStop(0, "rgba(79,70,229,.22)");
  gradient.addColorStop(1, "rgba(79,70,229,0)");

  ctx.beginPath();
  points.forEach((v, i) => (i ? ctx.lineTo(x(i), y(v)) : ctx.moveTo(x(i), y(v))));
  ctx.lineTo(x(points.length - 1), height);
  ctx.lineTo(x(0), height);
  ctx.closePath();
  ctx.fillStyle = gradient;
  ctx.fill();

  ctx.beginPath();
  points.forEach((v, i) => (i ? ctx.lineTo(x(i), y(v)) : ctx.moveTo(x(i), y(v))));
  ctx.strokeStyle = accent;
  ctx.lineWidth = 2;
  ctx.lineJoin = "round";
  ctx.stroke();

  ctx.fillStyle = accent;
  points.forEach((v, i) => {
    if (i === points.length - 1 || i === 0) {
      ctx.beginPath();
      ctx.arc(x(i), y(v), 3, 0, Math.PI * 2);
      ctx.fill();
    }
  });
}

/* ------------------------------------------------------------------ */
/* alertas                                                             */
/* ------------------------------------------------------------------ */
async function loadWatches() {
  try {
    const res = await fetch("/api/watches");
    const data = await res.json();
    state.watches = data.watches || [];
  } catch {
    state.watches = [];
  }
  renderWatches();
}

function cityName(id) {
  return state.meta.cities.find((c) => c.id === id)?.name || id;
}

function renderWatches() {
  const list = $("#alerts-list");
  $("#alerts-count").textContent = state.watches.length;

  if (!state.watches.length) {
    list.innerHTML = `<p class="muted small">Salve uma busca e acompanhe se o preço caiu.</p>`;
    return;
  }

  list.innerHTML = state.watches
    .map((w) => {
      const hit = w.target != null && w.last_price != null && w.last_price <= w.target;
      return `<div class="alert-item ${hit ? "hit" : ""}">
        <div class="row">
          <span class="route">${cityName(w.origin_id)} → ${cityName(w.destination_id)}</span>
          <span class="price">${w.last_price != null ? money(w.last_price) : "—"}</span>
        </div>
        <div class="meta">${dateLabel(w.depart)}${w.ret ? ` a ${dateLabel(w.ret)}` : ""} · ${paxLabel(w)}
          ${w.target != null ? ` · meta ${money(w.target)}` : ""}</div>
        ${hit ? `<div class="meta" style="color:var(--ok);font-weight:600">✓ abaixo da meta</div>` : ""}
        <div class="actions">
          <button class="link-btn" data-check="${w.id}">Verificar agora</button>
          <button class="link-btn" data-load="${w.id}">Carregar busca</button>
          <button class="link-btn danger" data-del="${w.id}">Remover</button>
        </div>
      </div>`;
    })
    .join("");

  list.onclick = async (e) => {
    const check = e.target.closest("[data-check]");
    const load = e.target.closest("[data-load]");
    const del = e.target.closest("[data-del]");

    if (check) {
      const id = check.dataset.check;
      check.textContent = "verificando…";
      try {
        const res = await fetch(`/api/watches/${id}/check`, { method: "POST" });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error);
        toast(`Menor preço agora: ${money(data.result.cheapest)}`);
        await loadWatches();
      } catch (err) {
        toast(err.message || "Falha ao verificar.");
        check.textContent = "Verificar agora";
      }
    }

    if (load) {
      const w = state.watches.find((x) => String(x.id) === load.dataset.load);
      if (!w) return;
      combos.origin.set(state.meta.cities.find((c) => c.id === w.origin_id));
      combos.destination.set(state.meta.cities.find((c) => c.id === w.destination_id));
      $("#depart").value = w.depart;
      $("#ret").value = w.ret || "";
      state.pax = { adults: w.adults, children: w.children, infants: w.infants };
      $$(".pax").forEach((row) => ($("output", row).textContent = state.pax[row.dataset.pax]));
      refreshStepperLimits();
      $("#cabin").value = w.cabin || "ECONOMY";
      const modes = (w.modes || "air").split(",");
      applyModes(modes);
      doSearch();
    }

    if (del) {
      await fetch(`/api/watches/${del.dataset.del}`, { method: "DELETE" });
      toast("Alerta removido.");
      loadWatches();
    }
  };
}

function openAlertDialog() {
  if (!state.result) {
    toast("Faça uma busca antes de salvar um alerta.");
    return;
  }
  const { query, summary } = state.result;
  $("#alert-route").textContent = `${query.origin_label} → ${query.destination_label} · ${dateLabel(
    query.depart
  )}${query.ret ? " a " + dateLabel(query.ret) : ""} · ${paxLabel(query)}`;
  $("#alert-target").value = Math.round((summary.cheapest * 0.9) / 10) * 10;
  $("#alert-dialog").showModal();
}

function setupDialog() {
  const dialog = $("#alert-dialog");
  $("#save-alert").addEventListener("click", openAlertDialog);

  dialog.addEventListener("close", async () => {
    if (dialog.returnValue !== "save" || !state.result) return;
    const target = Number($("#alert-target").value) || null;
    const q = state.result.query;
    try {
      const res = await fetch("/api/watches", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          label: `${q.origin_label} → ${q.destination_label}`,
          origin: q.origin,
          destination: q.destination,
          depart: q.depart,
          ret: q.ret,
          adults: q.adults,
          children: q.children,
          infants: q.infants,
          modes: q.modes,
          cabin: q.cabin,
          target,
          last_price: state.result.summary.cheapest,
          last_mode: state.result.offers[0]?.mode,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error);
      toast("Alerta salvo. Use “Verificar agora” quando quiser.");
      loadWatches();
    } catch (err) {
      toast(err.message || "Não foi possível salvar o alerta.");
    }
  });
}

/* ------------------------------------------------------------------ */
/* visualização: chat ou formulário                                    */
/* ------------------------------------------------------------------ */
function setupViews() {
  $$(".mode-btn").forEach((btn) => btn.addEventListener("click", () => applyView(btn.dataset.view)));
}

function applyView(view, persist = true) {
  const allowed = ["chat", "form", "route"];
  state.view = allowed.includes(view) ? view : "chat";
  if (state.view === "route" && !$("#route-view")) state.view = "form";
  const isRoute = state.view === "route";
  $("#chat-panel").hidden = state.view !== "chat";
  $("#form-panel").hidden = state.view !== "form";
  const routeView = $("#route-view");
  if (routeView) routeView.hidden = !isRoute;
  $(".left-column").hidden = isRoute;
  $("#results").hidden = isRoute;
  $(".trip-panel").hidden = isRoute;
  $$(".mode-btn").forEach((btn) => {
    const on = btn.dataset.view === state.view;
    btn.classList.toggle("active", on);
    btn.setAttribute("aria-selected", on ? "true" : "false");
  });
  if (isRoute && window.Roteiro) window.Roteiro.activate();
  const lead = $("#empty-lead");
  if (lead) {
    lead.textContent =
      state.view === "chat"
        ? "Converse com o assistente: diga origem, destino, datas e quem vai. Ele monta a busca e mostra o total da família."
        : "Escolha a origem, o destino e as datas. O app compara voos e ônibus e mostra o total para a família inteira.";
  }
  if (persist) localStorage.setItem("view", state.view);
  if (state.view === "chat") setTimeout(() => $("#chat-text")?.focus(), 60);
}

/* ------------------------------------------------------------------ */
/* chat                                                                */
/* ------------------------------------------------------------------ */
function shortModel(name) {
  if (!name) return "";
  const parts = name.split("/");
  return parts[parts.length - 1];
}

function refreshChatBadge() {
  if (!state.settings) return;
  const llm = state.settings.resolved_llm;
  const el = $("#chat-model");
  if (llm === "openai") {
    el.textContent = `OpenAI · ${state.settings.openai_model}`;
  } else if (llm === "ollama") {
    el.textContent = `Ollama · ${shortModel(state.settings.ollama_model) || "escolha um modelo"}`;
  } else {
    el.textContent = "IA desligada";
  }

  const stt = state.settings.resolved_stt;
  $("#mic").disabled = stt === "none";
  $("#chat-hint").textContent =
    stt === "openai"
      ? "🎤 Fale pelo microfone ou envie um áudio — transcrição Whisper"
      : stt === "local"
      ? "🎤 Transcrição local (Whisper CLI)"
      : "Transcrição desligada — configure em ⚙";
}

function seedChat() {
  if (state.chat.length) return;
  if (state.settings.resolved_llm !== "none") {
    state.chat.push({
      role: "assistant",
      content:
        "Oi! Eu monto a busca por você. Diga a origem, o destino, as datas e quantas pessoas vão.\n\nEx.: “ir de Curitiba a São Paulo dia 20 de dezembro e voltar dia 27, 2 adultos e 1 criança”.",
    });
  } else {
    state.chat.push({
      role: "assistant",
      content:
        "O chat precisa de uma IA configurada.\n\nAbra ⚙ e escolha OpenAI (nuvem) ou Ollama (local). Enquanto isso, o formulário funciona normalmente.",
      actions: [{ label: "Abrir configurações", action: "settings" }],
    });
  }
  setQuick([
    { label: "Curitiba → São Paulo em dezembro", send: "Quero ir de Curitiba a São Paulo em dezembro, ida e volta, 2 adultos e 1 criança" },
    { label: "Rio → Salvador nas férias", send: "Rio de Janeiro para Salvador nas férias de janeiro, 2 adultos e 2 crianças" },
  ]);
}

function renderChat() {
  const box = $("#chat-messages");
  box.innerHTML = state.chat
    .map((m) => {
      if (m.typing) return `<div class="msg assistant typing">digitando…</div>`;
      const cls = m.role === "user" ? "user" : m.role === "system" ? "system" : "assistant";
      const audio = m.source === "audio" ? `<span class="audio-tag">🎤 transcrito</span>` : "";
      let offers = "";
      if (m.offers?.length) {
        offers =
          `<div class="msg-offers">` +
          m.offers
            .map(
              (o) =>
                `<div class="msg-offer"><div class="who"><span>${
                  o.mode === "air" ? "✈" : "🚌"
                } ${esc(o.out.carrier)} · ${o.out.stops ? o.out.stops + " parada(s)" : "direto"}</span></div><strong>${money(
                  o.total_family
                )}</strong></div>`
            )
            .join("") +
          `</div>`;
      }
      const actions = m.actions?.length
        ? `<div class="msg-actions">` +
          m.actions.map((a) => `<button data-action="${a.action}">${esc(a.label)}</button>`).join("") +
          `</div>`
        : "";
      return `<div class="msg ${cls}">${audio}${esc(m.content)}${offers}${actions}</div>`;
    })
    .join("");
  box.scrollTop = box.scrollHeight;
}

function setQuick(items) {
  state.quick = items || [];
  $("#chat-quick").innerHTML = state.quick
    .map((q, i) => `<button type="button" data-quick="${i}">${esc(q.label)}</button>`)
    .join("");
}

function setupChat() {
  $("#chat-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const text = $("#chat-text").value.trim();
    if (!text) return;
    $("#chat-text").value = "";
    $("#chat-text").style.height = "auto";
    sendChat(text);
  });

  const input = $("#chat-text");
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      $("#chat-form").requestSubmit();
    }
  });
  input.addEventListener("input", () => {
    input.style.height = "auto";
    input.style.height = Math.min(input.scrollHeight, 110) + "px";
  });

  $("#chat-quick").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-quick]");
    if (!btn) return;
    const item = state.quick[Number(btn.dataset.quick)];
    if (!item) return;
    if (item.send) sendChat(item.send);
    else if (item.action) runChatAction(item.action);
  });

  $("#chat-messages").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-action]");
    if (!btn) return;
    runChatAction(btn.dataset.action);
  });

  $("#chat-settings").addEventListener("click", openSettings);
}

async function runChatAction(action) {
  if (action === "settings") return openSettings();
  if (action === "alert") return openAlertDialog();
  if (action === "flex") {
    const card = $("#flex-card");
    if (card?.hidden && state.payload) await loadFlex(state.payload);
    card?.scrollIntoView({ behavior: "smooth", block: "center" });
    return;
  }
  if (action === "air" || action === "bus") {
    const mode = action;
    applyModes([mode]);
    state.chat.push({ role: "user", content: mode === "air" ? "Só voos" : "Só ônibus" });
    renderChat();
    const data = await doSearch({ modes: [mode] });
    if (data) {
      const best = data.offers[0];
      state.chat.push({
        role: "assistant",
        content: `Filtrei para ${mode === "air" ? "voos" : "ônibus"}. A opção mais barata agora é ${best.out.carrier} por ${money(
          best.total_family
        )} no total.`,
        offers: data.offers.slice(0, 3),
      });
      renderChat();
    }
  }
}

async function sendChat(text, source = "text") {
  if (!text.trim() || state.sending) return;
  if (!state.settings || state.settings.resolved_llm === "none") {
    toast("Configure a IA para usar o chat.");
    openSettings();
    return;
  }

  const history = state.chat
    .filter((m) => !m.typing && (m.role === "user" || m.role === "assistant"))
    .slice(-10)
    .map((m) => ({ role: m.role, content: m.content }));

  state.chat.push({ role: "user", content: text, source });
  renderChat();
  setQuick([]);

  state.sending = true;
  $("#chat-send").disabled = true;
  state.chat.push({ role: "assistant", typing: true });
  renderChat();

  try {
    const res = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        message: text,
        history,
        last_query: state.result?.query || null,
      }),
    });
    const data = await res.json();
    state.chat.pop();

    if (!res.ok) throw new Error(data.error || "A IA não respondeu.");

    const msg = { role: "assistant", content: data.reply };
    if (data.action === "search" && data.result) {
      msg.offers = data.result.offers.slice(0, 3);
      applyResult(data.result);
    }
    state.chat.push(msg);
    if (data.notice) state.chat.push({ role: "system", content: data.notice });
    renderChat();
  } catch (err) {
    state.chat.pop();
    state.chat.push({
      role: "assistant",
      content: `⚠️ ${err.message}`,
      actions: [{ label: "Abrir configurações", action: "settings" }],
    });
    renderChat();
  } finally {
    state.sending = false;
    $("#chat-send").disabled = false;
  }
}

function payloadFromQuery(q) {
  return {
    origin: q.origin,
    destination: q.destination,
    depart: q.depart,
    ret: q.ret,
    adults: q.adults,
    children: q.children,
    infants: q.infants,
    modes: q.modes,
    cabin: q.cabin,
  };
}

function syncForm(q) {
  const origin = state.meta.cities.find((c) => c.id === q.origin);
  const destination = state.meta.cities.find((c) => c.id === q.destination);
  if (origin) combos.origin.set(origin);
  if (destination) combos.destination.set(destination);
  $("#depart").value = q.depart;
  $("#ret").value = q.ret || "";
  state.pax = { adults: q.adults, children: q.children, infants: q.infants };
  $$(".pax").forEach((row) => ($("output", row).textContent = state.pax[row.dataset.pax]));
  refreshStepperLimits();
  $("#cabin").value = q.cabin || "ECONOMY";
  applyModes(q.modes);
}

function applyResult(result) {
  state.result = result;
  state.payload = payloadFromQuery(result.query);
  syncForm(result.query);
  renderResults();
  $("#flex-card").hidden = true;
  loadHistory();

  const modes = new Set(result.query.modes);
  const quick = [];
  if (modes.has("air") && modes.has("bus")) {
    quick.push({ label: "Só voos", action: "air" }, { label: "Só ônibus", action: "bus" });
  }
  quick.push({ label: "Melhores dias", action: "flex" }, { label: "Salvar alerta", action: "alert" });
  setQuick(quick);
}

/* ------------------------------------------------------------------ */
/* voz                                                                 */
/* ------------------------------------------------------------------ */
function setupMic() {
  $("#mic").addEventListener("click", toggleRecording);
  $("#audio-file").addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (file) await handleAudio(file, file.name || "audio.webm");
  });
}

function setRecordingUI(on) {
  recording = on;
  const btn = $("#mic");
  btn.classList.toggle("recording", on);
  btn.textContent = on ? "⏹" : "🎤";
  btn.title = on ? "Parar e enviar" : "Gravar áudio";
  if (on) $("#chat-hint").textContent = "🔴 Gravando… toque em ⏹ para enviar";
  else refreshChatBadge();
}

function pickMime() {
  const options = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg"];
  return options.find((t) => window.MediaRecorder && MediaRecorder.isTypeSupported(t)) || "";
}

async function toggleRecording() {
  if (recording) {
    recorder?.stop();
    return;
  }
  if (!navigator.mediaDevices?.getUserMedia) {
    toast("Este navegador não permite gravar áudio.");
    return;
  }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    recordChunks = [];
    recorder = new MediaRecorder(stream, pickMime() ? { mimeType: pickMime() } : undefined);
    recorder.ondataavailable = (e) => {
      if (e.data?.size) recordChunks.push(e.data);
    };
    recorder.onstop = async () => {
      stream.getTracks().forEach((t) => t.stop());
      setRecordingUI(false);
      const type = recorder.mimeType || "audio/webm";
      const blob = new Blob(recordChunks, { type });
      const ext = type.includes("mp4") ? "m4a" : type.includes("ogg") ? "ogg" : "webm";
      if (blob.size < 1500) {
        toast("Gravação muito curta — tente de novo.");
        return;
      }
      await handleAudio(blob, `audio.${ext}`);
    };
    recorder.start();
    setRecordingUI(true);
  } catch (err) {
    setRecordingUI(false);
    toast("Não consegui acessar o microfone.");
  }
}

async function handleAudio(blob, filename) {
  if (blob.size > 24 * 1024 * 1024) {
    toast("Áudio maior que 24 MB.");
    return;
  }
  $("#chat-hint").textContent = "Transcrevendo áudio…";
  try {
    const form = new FormData();
    form.append("audio", blob, filename);
    const res = await fetch("/api/transcribe", { method: "POST", body: form });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Falha na transcrição.");
    const text = (data.text || "").trim();
    if (!text) throw new Error("Não entendi o áudio. Tente falar mais perto do microfone.");
    await sendChat(text, "audio");
  } catch (err) {
    state.chat.push({
      role: "assistant",
      content: `⚠️ ${err.message}`,
      actions: [{ label: "Abrir configurações", action: "settings" }],
    });
    renderChat();
  } finally {
    refreshChatBadge();
  }
}

/* ------------------------------------------------------------------ */
/* configurações                                                       */
/* ------------------------------------------------------------------ */
function setupSettings() {
  $("#settings-btn").addEventListener("click", openSettings);
  $("#set-provider").addEventListener("change", syncSettingsVisibility);
  $("#ollama-start").addEventListener("click", startOllama);
  $("#ollama-refresh").addEventListener("click", refreshOllama);
  $("#settings-test").addEventListener("click", testLlm);
  $("#settings-dialog").addEventListener("close", () => {
    if ($("#settings-dialog").returnValue === "save") saveSettings();
  });
}

function populateSelect(select, values, current) {
  select.innerHTML = values.map((v) => `<option value="${esc(v)}">${esc(v)}</option>`).join("");
  if (current && values.includes(current)) select.value = current;
}

async function openSettings() {
  try {
    const res = await fetch("/api/settings");
    const data = await res.json();
    state.settings = data.settings;
    state.ollama = data.ollama;
  } catch {
    toast("Não consegui carregar as configurações.");
    return;
  }
  const s = state.settings;
  $("#set-provider").value = s.llm_provider;
  $("#set-openai-key").value = "";
  $("#set-openai-key").placeholder = s.openai_api_key_set ? s.openai_api_key_hint : "sk-...";
  $("#openai-key-hint").textContent = s.openai_api_key_set
    ? s.openai_api_key_from_env
      ? "Usando OPENAI_API_KEY do ambiente (nada salvo no app)."
      : "Chave salva neste computador (arquivo protegido)."
    : "Sem chave salva. Você pode colar uma aqui.";
  populateSelect($("#set-openai-model"), s.options.openai_models, s.openai_model);
  populateSelect($("#set-stt-model"), s.options.stt_models, s.stt_model);
  $("#set-ollama-host").value = s.ollama_host;
  $("#set-auto-ollama").checked = s.auto_start_ollama;
  $("#set-stt").value = s.stt_provider;
  $("#stt-status").textContent = s.local_stt_available
    ? "Whisper local detectado nesta máquina."
    : "Whisper local não encontrado — use a OpenAI para voz.";
  $("#llm-test-result").textContent = "";
  renderOllamaStatus();
  fillOllamaModels(s.ollama_model);
  syncSettingsVisibility();
  $("#settings-dialog").showModal();
}

function syncSettingsVisibility() {
  const provider = $("#set-provider").value;
  $("#block-openai").style.display = provider === "openai" || provider === "auto" ? "flex" : "none";
  $("#block-ollama").style.display = provider === "ollama" || provider === "auto" ? "flex" : "none";
}

function renderOllamaStatus() {
  const pill = $("#ollama-status");
  const o = state.ollama;
  if (!o) return;
  if (!o.installed) {
    pill.textContent = "não instalado";
    pill.className = "status-pill bad";
  } else if (o.running) {
    pill.textContent = `rodando · ${o.models.length} modelo(s)`;
    pill.className = "status-pill ok";
  } else {
    pill.textContent = "parado";
    pill.className = "status-pill bad";
  }
}

function fillOllamaModels(selected) {
  const models = state.ollama?.models || [];
  const select = $("#set-ollama-model");
  if (!models.length) {
    select.innerHTML = `<option value="">nenhum modelo encontrado</option>`;
    return;
  }
  select.innerHTML = models
    .map((m) => `<option value="${esc(m.name)}">${esc(m.name)}${m.size_gb ? ` · ${m.size_gb}GB` : ""}</option>`)
    .join("");
  if (selected && models.some((m) => m.name === selected)) select.value = selected;
}

async function startOllama() {
  const btn = $("#ollama-start");
  btn.disabled = true;
  const original = btn.textContent;
  btn.textContent = "iniciando…";
  try {
    const res = await fetch("/api/ollama/start", { method: "POST" });
    const data = await res.json();
    state.ollama = {
      installed: true,
      running: data.running,
      models: data.models || [],
      host: state.ollama?.host,
    };
    renderOllamaStatus();
    fillOllamaModels($("#set-ollama-model").value);
    toast(data.message || "Ollama iniciado.");
  } catch {
    toast("Não consegui iniciar o Ollama.");
  } finally {
    btn.disabled = false;
    btn.textContent = original;
  }
}

async function refreshOllama() {
  try {
    const res = await fetch("/api/ollama/models");
    const data = await res.json();
    state.ollama = { ...(state.ollama || {}), running: data.running, models: data.models || [] };
    renderOllamaStatus();
    fillOllamaModels($("#set-ollama-model").value);
    toast(data.running ? `${data.models.length} modelo(s) encontrados.` : "Ollama não está respondendo.");
  } catch {
    toast("Falha ao consultar o Ollama.");
  }
}

function settingsPayload() {
  const payload = {
    llm_provider: $("#set-provider").value,
    openai_model: $("#set-openai-model").value,
    stt_provider: $("#set-stt").value,
    stt_model: $("#set-stt-model").value,
    ollama_host: $("#set-ollama-host").value.trim() || "http://127.0.0.1:11434",
    ollama_model: $("#set-ollama-model").value,
    auto_start_ollama: $("#set-auto-ollama").checked,
  };
  // só envia a chave quando o campo foi preenchido, para não apagar a existente
  const key = $("#set-openai-key").value.trim();
  if (key) payload.openai_api_key = key;
  return payload;
}

async function testLlm() {
  const out = $("#llm-test-result");
  out.textContent = "testando…";
  try {
    const res = await fetch("/api/llm/test", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(settingsPayload()),
    });
    const data = await res.json();
    out.textContent = `${data.ok ? "✅" : "⚠️"} ${data.message}`;
    out.style.color = data.ok ? "var(--ok)" : "var(--warn)";
  } catch {
    out.textContent = "⚠️ Falha ao testar.";
  }
}

async function saveSettings() {
  try {
    const res = await fetch("/api/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(settingsPayload()),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Falha ao salvar");
    state.settings = data.settings;
    state.ollama = data.ollama;
    refreshChatBadge();
    if (state.settings.resolved_llm !== "none" && state.view === "chat") {
      seedChatIfNeeded();
    }
    if ($("#set-provider").value === "ollama" && !state.ollama?.running) {
      await startOllama();
    }
    toast("Configurações salvas.");
  } catch (err) {
    toast(err.message || "Não foi possível salvar.");
  }
}

function seedChatIfNeeded() {
  if (state.chat.some((m) => m.role === "user")) return;
  state.chat = [];
  seedChat();
}

document.addEventListener("DOMContentLoaded", init);
