"use strict";

const TRIP_KEY = "minha-viagem-ideal:cnf-joi:2027-01-10:2027-01-25:v1";
const TRIP_MODES = { air: "Avião", bus: "Ônibus" };

function tripCents(raw) {
  const value = raw.trim();
  if (!/^(?:\d+|\d{1,3}(?:\.\d{3})+)(?:,\d{1,2})?$/.test(value)) return null;
  const [reais, cents = ""] = value.replaceAll(".", "").split(",");
  const result = Number(reais) * 100 + Number(cents.padEnd(2, "0"));
  return Number.isSafeInteger(result) ? result : null;
}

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

  try {
    // aproveita os preços salvos antes das trocas de nome do app
    const LEGACY_KEYS = [
      "passagens-familia:cnf-joi:2027-01-10:2027-01-25:v1",
      "meus-passeios:cnf-joi:2027-01-10:2027-01-25:v1",
    ];
    for (const key of LEGACY_KEYS) {
      const legacy = localStorage.getItem(key);
      if (!localStorage.getItem(TRIP_KEY) && legacy) localStorage.setItem(TRIP_KEY, legacy);
      if (legacy) localStorage.removeItem(key);
    }
    const saved = JSON.parse(localStorage.getItem(TRIP_KEY) || "[]");
    if (Array.isArray(saved)) {
      quotes = saved.filter((q) => q && typeof q.company === "string" &&
        Object.hasOwn(TRIP_MODES, q.mode) && Number.isSafeInteger(q.total) && q.total > 0);
    }
  } catch {
    status.textContent = "Não foi possível carregar os preços salvos neste navegador.";
  }

  function save(next, message) {
    try {
      localStorage.setItem(TRIP_KEY, JSON.stringify(next));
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

  render();
}

document.addEventListener("DOMContentLoaded", setupTripQuotes);
