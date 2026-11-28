"use strict";

const TRIP_MODES = { air: "Avião", bus: "Ônibus" };
const QUOTES_PREFIX = "minha-viagem-ideal:quotes:v2";
const LEGACY_QUOTE_KEYS = [
  "minha-viagem-ideal:cnf-joi:2027-01-10:2027-01-25:v1",
  "passagens-familia:cnf-joi:2027-01-10:2027-01-25:v1",
  "meus-passeios:cnf-joi:2027-01-10:2027-01-25:v1",
];

function tripCents(raw) {
  const value = raw.trim();
  if (!/^(?:\d+|\d{1,3}(?:\.\d{3})+)(?:,\d{1,2})?$/.test(value)) return null;
  const [reais, cents = ""] = value.replaceAll(".", "").split(",");
  const result = Number(reais) * 100 + Number(cents.padEnd(2, "0"));
  return Number.isSafeInteger(result) ? result : null;
}

/* ------------------------------------------------------------------ */
/* preços anotados — uma lista por rota                                */
/* ------------------------------------------------------------------ */
function setupTripQuotes() {
  const form = document.querySelector("#trip-quote");
  const list = document.querySelector("#trip-quotes");
  const status = document.querySelector("#trip-status");
  const company = document.querySelector("#trip-provider");
  const mode = document.querySelector("#trip-mode");
  const outbound = document.querySelector("#trip-out");
  const inbound = document.querySelector("#trip-back");
  const currency = new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" });
  let quotes = [];
  let key = `${QUOTES_PREFIX}:belo-horizonte-mg:joinville-sc`;

  function parse(raw) {
    if (!Array.isArray(raw)) return [];
    return raw.filter((q) => q && typeof q.company === "string" &&
      Object.hasOwn(TRIP_MODES, q.mode) && Number.isSafeInteger(q.total) && q.total > 0);
  }

  function read(storageKey) {
    try {
      return parse(JSON.parse(localStorage.getItem(storageKey) || "[]"));
    } catch {
      return [];
    }
  }

  function migrate() {
    if (localStorage.getItem(key)) return;
    for (const legacy of LEGACY_QUOTE_KEYS) {
      const old = localStorage.getItem(legacy);
      if (!old) continue;
      localStorage.setItem(key, old);
      for (const id of LEGACY_QUOTE_KEYS) localStorage.removeItem(id);
      return;
    }
  }

  function save(next, message) {
    try {
      localStorage.setItem(key, JSON.stringify(next));
      status.textContent = message;
    } catch {
      status.textContent = `${message} Alteração não salva no navegador.`;
    }
    quotes = next;
    render();
  }

  function render() {
    list.replaceChildren();
    const sorted = [...quotes].sort((a, b) => a.total - b.total);
    for (const quote of sorted) {
      const row = document.createElement("li");
      const label = document.createElement("span");
      label.textContent = `${TRIP_MODES[quote.mode]} · ${quote.company} · ${currency.format(quote.total / 100)}`;
      const remove = document.createElement("button");
      remove.className = "ghost";
      remove.type = "button";
      remove.textContent = "Remover";
      remove.setAttribute("aria-label", `Remover: ${label.textContent}`);
      remove.addEventListener("click", () => {
        const index = sorted.indexOf(quote);
        save(quotes.filter((entry) => entry !== quote), "Preço removido.");
        const remaining = list.querySelectorAll("button");
        (remaining[Math.min(index, remaining.length - 1)] || company).focus();
      });
      row.append(label, remove);
      list.append(row);
    }
  }

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const name = company.value.trim();
    if (!name) {
      status.textContent = "Informe a empresa ou o site onde encontrou o preço.";
      company.focus();
      return;
    }
    const out = tripCents(outbound.value);
    const back = inbound.value.trim() ? tripCents(inbound.value) : 0;
    if (!out || back === null || !Number.isSafeInteger(out + back)) {
      status.textContent = "Informe um valor válido em reais, como 1.250,50 ou 980.";
      (!out || back !== null ? outbound : inbound).focus();
      return;
    }
    save([...quotes, { company: name, mode: mode.value, total: out + back }], "Preço adicionado à comparação.");
    form.reset();
    company.focus();
  });

  window.TripQuotes = {
    setRoute(origin, destination) {
      key = `${QUOTES_PREFIX}:${origin}:${destination}`;
      migrate();
      quotes = read(key);
      render();
    },
  };

  render();
}

/* ------------------------------------------------------------------ */
/* painel "Sua viagem": tudo selecionável                              */
/* ------------------------------------------------------------------ */
const TripPanel = (() => {
  const $ = (selector) => document.querySelector(selector);
  const iso = (value) => (value ? String(value).slice(0, 10) : "");
  let meta = null;
  let cities = [];
  let trip = null;
  let saveTimer = null;
  let saving = false;

  function cityById(id) {
    return cities.find((city) => city.id === id);
  }

  function agesList() {
    return String(trip?.ages || "")
      .split(",")
      .map((part) => part.trim())
      .filter((part) => /^\d{1,2}$/.test(part))
      .map(Number)
      .slice(0, 17);
  }

  function kidsAges(count) {
    const ages = agesList().slice(0, count);
    while (ages.length < count) ages.push(10);
    return ages;
  }

  function daysUntil(isoDate) {
    const today = new Date(`${meta.today}T12:00:00`);
    const target = new Date(`${isoDate}T12:00:00`);
    return Math.round((target - today) / 86400000);
  }

  function countdown() {
    const out = $("#trip-count");
    if (!out || !trip?.depart) return;
    const days = daysUntil(trip.depart);
    let text;
    if (days > 1) text = `faltam ${days} dias`;
    else if (days === 1) text = "falta 1 dia";
    else if (days === 0) text = "embarque hoje";
    else if (trip.ret && trip.ret >= meta.today) text = "viajando agora";
    else text = "viagem concluída";
    out.textContent = text;
  }

  function qs(params) {
    return new URLSearchParams(params).toString();
  }

  function buildSites(t) {
    const origin = cityById(t.origin);
    const destination = cityById(t.destination);
    if (!origin || !destination) return [];
    const ages = kidsAges(t.children);
    const kids = ages.length;
    const ymd = (value) => value.replaceAll("-", "");
    const cityLabel = destination.label || destination.name;
    const air = (code) => String(code || "").toLowerCase();

    const kayakChildren = kids ? `/children-${ages.join("-")}` : "";

    return [
      {
        key: "google",
        kind: "Voos",
        name: "Google Flights",
        note: "metabusca",
        href: `https://www.google.com/travel/flights?hl=pt-BR&curr=BRL&q=${encodeURIComponent(
          `Voos de ${origin.air} para ${destination.air} em ${t.depart} até ${t.ret} para ${t.adults} adulto(s)` +
            (kids ? ` e ${kids} criança(s)` : "") + " em classe econômica"
        )}`,
      },
      {
        key: "kayak",
        kind: "Voos",
        name: "Kayak",
        note: "metabusca",
        href: `https://www.kayak.com.br/flights/${origin.air}-${destination.air}/${t.depart}/${t.ret}/${t.adults}adults${kayakChildren}`,
      },
      {
        key: "skyscanner",
        kind: "Voos",
        name: "Skyscanner",
        note: "metabusca",
        href: `https://www.skyscanner.com.br/transport/flights/${air(origin.air)}/${air(destination.air)}/${ymd(t.depart)}/${ymd(t.ret)}/?adultsv2=${t.adults}` +
          (kids ? `&childrenv2=${ages.join("%2C")}` : "") + "&cabinclass=economy&rtn=1",
      },
      {
        key: "decolar",
        kind: "Voos",
        name: "Decolar",
        note: "voos + hotéis",
        href: `https://www.decolar.com/shop/flights/results/roundtrip/${origin.air}/${destination.air}/${t.depart}/${t.ret}/${t.adults}/${kids}/${t.infants}?from=SB`,
      },
      {
        key: "clickbus",
        kind: "Ônibus",
        name: "ClickBus",
        note: "passagens rodoviárias",
        href: `https://www.clickbus.com.br/onibus/${t.origin}/${t.destination}`,
      },
      {
        key: "buser",
        kind: "Ônibus",
        name: "Buser",
        note: "passagens rodoviárias",
        href: `https://www.buser.com.br/onibus/${t.origin}/${t.destination}`,
      },
      {
        key: "trivago",
        kind: "Hospedagem",
        name: "Trivago",
        note: "comparador de hotéis",
        href: `https://www.trivago.com.br/pt-BR/srl?query=${encodeURIComponent(cityLabel)}&aDateRange%5Barr%5D=${t.depart}&aDateRange%5Bdep%5D=${t.ret}`,
      },
      {
        key: "booking",
        kind: "Hospedagem",
        name: "Booking.com",
        note: "hotéis e pousadas",
        href: `https://www.booking.com/searchresults.pt-br.html?ss=${encodeURIComponent(cityLabel)}&checkin=${t.depart}&checkout=${t.ret}&group_adults=${t.adults}` +
          (kids ? `&group_children=${kids}${ages.map((age) => `&age=${age}`).join("")}` : "") +
          "&no_rooms=1&selected_currency=BRL",
      },
      {
        key: "airbnb",
        kind: "Hospedagem",
        name: "Airbnb",
        note: "casas e apartamentos",
        href: `https://www.airbnb.com.br/s/${encodeURIComponent(cityLabel)}/homes?${qs({
          checkin: t.depart,
          checkout: t.ret,
          adults: t.adults,
          ...(kids ? { children: kids } : {}),
          ...(t.infants ? { infants: t.infants } : {}),
        })}`,
      },
    ];
  }

  function renderSites() {
    const wrap = $("#trip-sites");
    if (!wrap || !trip) return;
    const sites = buildSites(trip);
    wrap.innerHTML = sites
      .map(
        (site) => `<a class="trip-site" data-site="${site.key}" href="${site.href}" target="_blank" rel="noopener">
          <span class="trip-site-kind">${site.kind}</span>
          <strong>${site.name}</strong>
          <small>${site.note}</small>
        </a>`
      )
      .join("");
  }

  function renderCities() {
    const origin = cityById(trip?.origin);
    const destination = cityById(trip?.destination);
    const originValue = $("#trip-origin-value");
    const destinationValue = $("#trip-destination-value");
    if (originValue) originValue.textContent = origin?.label || "";
    if (destinationValue) destinationValue.textContent = destination?.label || "";
  }

  function render() {
    countdown();
    renderCities();
    const agesField = $("#trip-ages-field");
    if (agesField) agesField.hidden = !trip.children;
    const agesInput = $("#trip-ages");
    if (agesInput && document.activeElement !== agesInput) {
      agesInput.value = Array.isArray(trip.ages) ? trip.ages.join(", ") : trip.ages;
    }
    renderSites();
  }

  function collect() {
    const children = Number($("#trip-children").value) || 0;
    const ages = agesList().slice(0, children);
    return {
      origin: $("#trip-origin").value,
      destination: $("#trip-destination").value,
      depart: $("#trip-depart").value,
      ret: $("#trip-return").value,
      adults: Number($("#trip-adults").value) || 1,
      children,
      infants: Number($("#trip-infants").value) || 0,
      ages,
      period: $("#trip-period").value,
    };
  }

  function syncSearchFields(previous, next) {
    const pairs = [
      ["#depart", "#ret"],
      ["#route-arrive", "#route-leave"],
    ];
    for (const [departSel, retSel] of pairs) {
      const departEl = $(departSel);
      const retEl = $(retSel);
      if (!departEl) continue;
      if (!departEl.value || departEl.value === previous.depart) departEl.value = next.depart;
      if (retEl && (!retEl.value || retEl.value === previous.ret)) retEl.value = next.ret;
    }
  }

  async function save(silent = false) {
    if (!trip) return;
    saving = true;
    try {
      const payload = { ...trip };
      if (payload.ages.length !== payload.children) delete payload.ages;
      else payload.ages = payload.ages.join(",");
      const res = await fetch("/api/trip", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Não consegui salvar a viagem.");
      if (data.meta) meta = data.meta;
      if (data.trip) {
        const ages = String(data.trip.ages || "");
        trip.ages = ages.split(",").filter(Boolean).map(Number);
      }
      render();
      if (!silent) toast("Viagem atualizada.");
    } catch (err) {
      toast(err.message || "Não consegui salvar a viagem.");
    } finally {
      saving = false;
    }
  }

  function queueSave() {
    clearTimeout(saveTimer);
    saveTimer = setTimeout(() => save(), 450);
  }

  function commit({ silent = false } = {}) {
    if (!trip) return;
    const next = collect();
    if (!next.depart || !next.ret) return;

    if (next.ret < next.depart) {
      next.ret = next.depart;
      $("#trip-return").value = next.ret;
      toast("A volta foi ajustada para depois da ida.");
    }
    if (next.origin === next.destination) {
      toast("Escolha cidades diferentes para origem e destino.");
      return;
    }
    const previous = trip;
    trip = next;
    syncSearchFields(previous, next);
    window.syncFormPax?.(previous, next);
    if (previous.origin !== next.origin || previous.destination !== next.destination) {
      window.TripQuotes?.setRoute(next.origin, next.destination);
    }
    render();
    if (silent) return;
    if (next.ages.length !== next.children) {
      toast(`Informe a idade de ${next.children === 1 ? "criança" : "cada criança"} (ex.: 4, 8).`);
    }
    queueSave();
  }

  function fillCities() {
    const options = cities
      .map((city) => `<option value="${city.id}">${city.label}</option>`)
      .join("");
    $("#trip-origin").innerHTML = options;
    $("#trip-destination").innerHTML = options;
  }

  function wire() {
    const depart = $("#trip-depart");
    const ret = $("#trip-return");

    $("#trip-origin").addEventListener("change", () => commit());
    $("#trip-destination").addEventListener("change", () => commit());
    $("#trip-adults").addEventListener("change", () => commit());
    $("#trip-children").addEventListener("change", () => commit());
    $("#trip-infants").addEventListener("change", () => commit());
    $("#trip-period").addEventListener("change", () => commit());

    depart.addEventListener("change", () => {
      const previousSpan =
        trip?.depart && trip?.ret
          ? Math.round((new Date(`${trip.ret}T12:00:00`) - new Date(`${trip.depart}T12:00:00`)) / 86400000)
          : 0;
      const retInput = $("#trip-return");
      if (depart.value && retInput.value && retInput.value < depart.value) {
        const next = new Date(`${depart.value}T12:00:00`);
        next.setDate(next.getDate() + Math.max(previousSpan, 0));
        retInput.value = next.toISOString().slice(0, 10);
      }
      ret.min = depart.value;
      commit();
    });
    ret.addEventListener("change", () => commit());

    $("#trip-ages").addEventListener("input", (event) => {
      const digits = event.target.value
        .replace(/[^\d,\s]/g, "")
        .replace(/\s*,\s*/g, ", ");
      if (digits !== event.target.value) event.target.value = digits;
      const children = Number($("#trip-children").value) || 0;
      const typed = digits
        .split(",")
        .map((part) => part.trim())
        .filter((part) => /^\d{1,2}$/.test(part))
        .map(Number)
        .filter((age) => age <= 17)
        .slice(0, children);
      trip = { ...collect(), ages: typed };
      renderSites();
      // só salva quando todas as idades foram digitadas
      if (typed.length === children) {
        if (children) trip.ages = typed;
        queueSave();
      }
    });

    $("#trip-swap").addEventListener("click", () => {
      const origin = $("#trip-origin").value;
      $("#trip-origin").value = $("#trip-destination").value;
      $("#trip-destination").value = origin;
      commit();
    });

    $("#trip-open-all")?.addEventListener("click", () => {
      const keys = ["google", "kayak", "clickbus", "booking"];
      const opened = keys
        .map((key) => document.querySelector(`.trip-site[data-site="${key}"]`))
        .filter(Boolean)
        .map((link) => window.open(link.href, "_blank", "noopener"));
      if (opened.some((win) => !win)) {
        toast("O navegador bloqueou algumas abas. Permita pop-ups para abrir todas de uma vez.");
      }
    });

    $("#trip-search")?.addEventListener("click", () => {
      if (!trip) return;
      window.startTripSearch?.(collect());
    });
  }

  function init(metaData) {
    meta = metaData;
    cities = (meta.meta?.cities) || metaData.cities || [];
    const saved = metaData.trip || {
      origin: metaData.defaults.origin,
      destination: metaData.defaults.destination,
      depart: iso(metaData.defaults.depart),
      ret: iso(metaData.defaults.ret),
      adults: metaData.defaults.adults ?? 2,
      children: metaData.defaults.children ?? 1,
      infants: metaData.defaults.infants ?? 0,
      ages: "4",
      period: metaData.defaults.period || "any",
    };

    fillCities();
    $("#trip-origin").value = saved.origin;
    $("#trip-destination").value = saved.destination;
    $("#trip-depart").value = iso(saved.depart);
    $("#trip-depart").min = metaData.today;
    $("#trip-return").value = iso(saved.ret);
    $("#trip-return").min = iso(saved.depart);
    $("#trip-adults").value = String(saved.adults);
    $("#trip-children").value = String(saved.children);
    $("#trip-infants").value = String(saved.infants);
    $("#trip-ages").value = saved.ages || "";
    $("#trip-period").value = saved.period || "any";

    trip = {
      ...saved,
      ages: String(saved.ages || "").split(",").filter(Boolean).map(Number),
    };

    // sem roteiro salvo, o roteiro começa com a viagem do painel
    const savedRoute = localStorage.getItem("minha-viagem-ideal:roteiro") || localStorage.getItem("meus-passeios:roteiro");
    if (!savedRoute) {
      const city = $("#route-city");
      const adults = $("#route-adults");
      const children = $("#route-children");
      if (city) city.value = trip.destination;
      if (adults) adults.value = String(Math.min(Math.max(trip.adults, 1), 6));
      if (children) children.value = String(Math.min(Math.max(trip.children, 0), 4));
    }

    wire();
    render();
    if (window.TripQuotes) window.TripQuotes.setRoute(trip.origin, trip.destination);
  }

  return {
    init,
    values() {
      return trip ? collect() : null;
    },
    period() {
      return trip?.period || "any";
    },
    route() {
      return trip ? { origin: trip.origin, destination: trip.destination } : null;
    },
  };
})();

window.TripPanel = TripPanel;
document.addEventListener("DOMContentLoaded", setupTripQuotes);
