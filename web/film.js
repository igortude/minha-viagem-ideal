"use strict";

/* ------------------------------------------------------------------ */
/* filme do app: abertura de primeira visita, botão Tour e vídeos      */
/* ambiente (loop) nos estados de carregamento                         */
/* ------------------------------------------------------------------ */
(() => {
  const SEEN_KEY = "minha-viagem-ideal:film:v1";
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
  const $ = (selector) => document.querySelector(selector);

  const dialog = $("#film-dialog");
  const video = $("#film-video");
  const soundBtn = $("#film-sound");
  const note = $("#film-note");
  const closeBtn = $("#film-close");
  const tourBtn = $("#tour-btn");
  if (!dialog || !video) return;

  let isOpen = false;
  let intro = false;

  function setSound(on) {
    video.muted = !on;
    video.volume = on ? 1 : 0;
    soundBtn.setAttribute("aria-pressed", on ? "true" : "false");
    soundBtn.textContent = on ? "🔊 Desligar som" : "🔈 Ativar som";
  }

  function open(asIntro = false) {
    if (isOpen) return;
    isOpen = true;
    intro = asIntro;
    note.textContent = asIntro ? "primeira visita · fecha quando quiser" : "5 segundos de inspiração";
    setSound(!asIntro);
    if (!dialog.open) dialog.showModal();
    video.currentTime = 0;
    const attempt = video.play();
    if (attempt && attempt.catch) attempt.catch(() => {});
    if (asIntro && !localStorage.getItem(SEEN_KEY)) {
      try {
        localStorage.setItem(SEEN_KEY, "1");
      } catch {
        /* modo privado: sem problema */
      }
    }
  }

  function close() {
    if (!isOpen) return;
    isOpen = false;
    video.pause();
    if (dialog.open) dialog.close();
    note.textContent = "um respiro antes de planejar";
    if (intro) intro = false;
    tourBtn?.focus({ preventScroll: true });
  }

  soundBtn.addEventListener("click", () => setSound(video.muted));
  closeBtn.addEventListener("click", close);

  video.addEventListener("ended", () => {
    if (isOpen && !intro) close();
  });

  // clique no fundo escuro fecha
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) close();
  });
  dialog.addEventListener("cancel", (event) => {
    event.preventDefault();
    close();
  });

  tourBtn?.addEventListener("click", () => open(false));

  // primeira visita: abre sozinho, sem som, uma única vez
  const firstVisit = !localStorage.getItem(SEEN_KEY);
  if (firstVisit) {
    const wait = window.setTimeout(() => {
      if (document.hidden || dialog.open) return;
      open(true);
    }, 1400);
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) return;
      window.clearTimeout(wait);
    });
  }

  /* vídeos ambiente: só tocam quando estão visíveis */
  const ambient = [...document.querySelectorAll("video.ambient")];
  if (ambient.length) {
    if (reduced.matches) {
      ambient.forEach((node) => node.pause());
    } else if ("IntersectionObserver" in window) {
      const io = new IntersectionObserver(
        (entries) => {
          for (const entry of entries) {
            const node = entry.target;
            if (entry.isIntersecting && node.offsetParent !== null) {
              const attempt = node.play();
              if (attempt && attempt.catch) attempt.catch(() => {});
            } else {
              node.pause();
            }
          }
        },
        { threshold: 0.15 }
      );
      ambient.forEach((node) => io.observe(node));
    }
  }

  // expõe para o roteiro ligar/desligar o vídeo de montagem
  window.FilmAmbient = {
    start() {
      const box = $("#route-film");
      if (!box || reduced.matches) return;
      box.hidden = false;
      const node = box.querySelector("video");
      if (node) {
        const attempt = node.play();
        if (attempt && attempt.catch) attempt.catch(() => {});
      }
    },
    stop() {
      const box = $("#route-film");
      if (!box) return;
      box.hidden = true;
      box.querySelector("video")?.pause();
    },
  };
})();
