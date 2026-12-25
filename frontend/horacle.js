/* Horacle UI 1.8.1 — barre d'écosystème commune. Source : Horacle Orchestrator/design/horacle-ui/ (copie exacte
   dans chaque projet). Injecte en haut de <body> la MÊME barre partout : marque et sections du desk.
   Une section mène soit à une vue de l'orchestrateur (:8700/#…), soit directement à une application.
   La section active est reconnue par le port (ou <script data-app="…">) et, dans l'orchestrateur, par l'ancre.
   1.3 : une copie locale charge d'abord la version vivante servie par l'orchestrateur (:8700/ui/horacle.js et
   horacle.css) ; elle ne se dessine elle-même que si l'orchestrateur ne répond pas. La barre est donc identique
   dans toutes les applications, même quand une copie n'a pas été resynchronisée. Investissement et Trading
   deviennent des menus (Capitalis / Analyses / Doctrine ; PropFirm / Stratégies / Alpha & OOS).
   1.4 : chaque menu reprend exactement les onglets de sa page (même ordre, mêmes noms) ; les applications
   externes sont en pied de menu, marquées ↗. Système devient Réglages, derrière la roue crantée à droite.
   Thème blanc / gris / noir / auto (html[data-ho-theme]) dans l'orchestrateur ; window.HoracleTheme.
   1.8 : Macro Research devient Research (Vue d'ensemble + Papers Research ; liens World Monitor, Horacle Hub,
   Research Platform) ; Learning ne conserve que PolyGlot. */
(function () {
  var ORCH = "http://127.0.0.1:8700/";
  var cs = document.currentScript;
  var dataApp = cs && cs.dataset ? cs.dataset.app : "";
  var isLive = !!(cs && cs.src && cs.src.indexOf(ORCH + "ui/horacle.js") === 0);
  if (!isLive && location.port !== "8700" && dataApp !== "orchestrator" && !window.__horacleEcoTried) {
    window.__horacleEcoTried = true;
    var settled = false;
    var local = function () { if (settled) return; settled = true; boot(dataApp); };
    var live = document.createElement("script");
    live.src = ORCH + "ui/horacle.js";
    if (dataApp) live.setAttribute("data-app", dataApp);
    live.onload = function () { settled = true; if (!window.__horacleEco) boot(dataApp); };
    live.onerror = local;
    setTimeout(local, 1500);
    var css = document.createElement("link");
    css.rel = "stylesheet";
    css.href = ORCH + "ui/horacle.css";
    (document.head || document.documentElement).appendChild(css);
    (document.head || document.documentElement).appendChild(live);
    return;
  }
  boot(dataApp);

  function boot(me) {
  if (window.__horacleEco) return;
  window.__horacleEco = true;
  // Thème : orchestrateur seulement (les autres applications n'ont pas encore de palette sombre)
  var THEME_KEY = "horacle.theme";
  function themeGet() { try { return localStorage.getItem(THEME_KEY) || "auto"; } catch (e) { return "auto"; } }
  function themeApply() {
    var t = themeGet();
    if (t === "auto") {
      var h = new Date().getHours();
      t = (h >= 8 && h < 19) ? "blanc" : "noir";
    }
    if (t === "blanc") delete document.documentElement.dataset.hoTheme;
    else document.documentElement.dataset.hoTheme = t;
  }
  window.HoracleTheme = {
    get: themeGet,
    apply: themeApply,
    set: function (t) { try { if (t === "auto") localStorage.removeItem(THEME_KEY); else localStorage.setItem(THEME_KEY, t); } catch (e) { /* privé */ } themeApply(); },
  };
  var ITEMS = [
    { id: "overview", label: "Dashboard", hash: "" },
    { id: "research", label: "Research", ports: ["8000", "3001", "8001", "8850"], children: [
      { id: "research_home", label: "Vue d'ensemble", sub: "World Monitor, Hub, Papers, ML Lab", hash: "research/research_home" },
      { id: "papers", label: "Papers Research", sub: "lecture active, PDF, notes", hash: "research/papers" },
      { id: "ml_lab", label: "ML Lab", sub: "modèles, graphiques, De Prado", hash: "research/ml_lab" },
    ], apps: [
      { id: "monitor_app", label: "World Monitor", sub: "/monitor ↗", url: ORCH + "monitor" },
      { id: "hub", label: "Horacle Hub", sub: ":8000 ↗", url: "http://127.0.0.1:8000/", ports: ["8000"] },
      { id: "research_app", label: "Research Platform", sub: ":3001 ↗", url: "http://127.0.0.1:3001/", ports: ["3001"] },
      { id: "ml_lab_app", label: "ML Lab", sub: ":8850 ↗", url: "http://127.0.0.1:8850/", ports: ["8850"] },
    ] },
    { id: "trading", label: "Trading", children: [
      { id: "desk", label: "Desk", sub: "positions, ticket, journal", hash: "trading/desk" },
      { id: "comptes", label: "Comptes", sub: "MT5 en direct, FTMO", hash: "trading/comptes" },
      { id: "strategies", label: "Stratégies", sub: "usure de l'alpha, paniers", hash: "trading/strategies" },
      { id: "vps", label: "VPS & backtests", sub: "Honor, OVH", hash: "trading/vps" },
    ], apps: [
      { id: "thanos_app", label: "Thanos", sub: ":8050 ↗", url: "http://127.0.0.1:8050/", ports: ["8050"] },
      { id: "proplab_app", label: "PropFirm Lab", sub: ":8830 ↗", url: "http://127.0.0.1:8830/", ports: ["8830"] },
    ] },
    { id: "investissement", label: "Investissement", children: [
      { id: "portefeuille", label: "Portefeuille", sub: "plan et détenu", hash: "investissement/portefeuille" },
      { id: "capitalis", label: "Capitalis", sub: "proposition, tracker", hash: "investissement/capitalis" },
      { id: "equity", label: "Analyses", sub: "notes société", hash: "investissement/equity" },
      { id: "doctrine_invest", label: "Doctrine", sub: "méthode", hash: "investissement/doctrine_invest" },
    ], apps: [{ id: "capitalis_app", label: "Capitalis", sub: ":3002 ↗", url: "http://127.0.0.1:3002/", ports: ["3002", "8003"] }] },
    { id: "perso", label: "Perso", children: [
      { id: "agenda", label: "Agenda", sub: "calendrier, révisions, récurrences", hash: "perso/agenda" },
      { id: "taches", label: "Tâches", sub: "matrice, capture", hash: "perso/taches" },
      { id: "objectifs", label: "Objectifs", sub: "objectifs, habitudes", hash: "perso/objectifs" },
      { id: "activity", label: "Productivité", sub: "temps, livrables", hash: "perso/activity" },
      { id: "apply", label: "Apply Tracker", sub: "candidatures", hash: "perso/apply" },
    ], apps: [{ id: "apply_app", label: "Apply Tracker", sub: ":8002 ↗", url: "http://127.0.0.1:8002/", ports: ["8002", "5173"] }] },
    { id: "learning", label: "Learning", hash: "learning" },
  ];
  var GEAR = { id: "reglages", label: "Réglages", hash: "reglages" };
  // Ancres de l'orchestrateur → id d'item ou de sous-item ; les enfants s'ajoutent d'eux-mêmes plus bas.
  var ALIAS = { "": "overview", overview: "overview", digest: "overview",
    macro: "research", research: "research", research_home: "research_home", hub: "research",
    theses: "research_home", analyses: "research_home", recherche: "research_home", memoire: "research_home",
    hubdaily: "research_home", daily: "research_home", weekly: "research_home", fil: "research_home", bilan: "research_home",
    guide: "research_home", scoreboard: "research_home", modeles: "research_home", veille: "research_home", alertes: "research_home", news: "research_home",
    papers: "papers", apprendre: "papers", ml_lab: "ml_lab", polyglot: "learning",
    live: "comptes", track: "comptes", trade_record: "comptes", edge: "strategies", fonds_propres: "strategies", thanos: "strategies", proplab: "strategies",
    vps_bridge: "vps", vps_files: "vps", vps_backtest: "vps", vps_offload: "vps", vps_results: "vps",
    reglages: "reglages", systeme: "reglages", general: "reglages", variables: "reglages", surveillance: "reglages",
    code: "reglages", journal: "reglages", os: "reglages" };
  ITEMS.forEach(function (i) {
    ALIAS[i.id] = ALIAS[i.id] || i.id;
    (i.children || []).forEach(function (c) { ALIAS[c.id] = c.id; });
  });
  var APP_PORT = { orchestrator: "8700", thanos: "8050", proplab: "8830", research: "3001", apply: "8002", hub: "8000", capitalis: "3002", ml_lab: "8850" };
  var port = me && APP_PORT[me] ? APP_PORT[me] : location.port;
  // Sans data-app (Dash charge assets/ tout seul, sans attribut) : l'application se déduit du port, pour que
  // les règles html[data-ho-app="…"] de horacle.css (mise en page, responsive) s'appliquent quand même.
  if (!me) Object.keys(APP_PORT).forEach(function (k) { if (APP_PORT[k] === port) me = k; });
  var inOrch = port === "8700" || me === "orchestrator";
  if (inOrch) {
    themeApply();
  }
  function current() {
    if (inOrch) {
      var seg = location.hash.slice(1).split("/");
      return (seg[1] && ALIAS[seg[1]]) || ALIAS[seg[0]] || "overview";
    }
    var hit = null;
    ITEMS.forEach(function (i) {
      if ((i.ports || []).indexOf(port) >= 0) hit = i.id;
      (i.children || []).concat(i.apps || []).forEach(function (c) { if ((c.ports || []).indexOf(port) >= 0) hit = c.id; });
    });
    return hit || "";
  }
  function href(i) {
    if (i.url) return i.url;
    return inOrch ? "#" + (i.hash || "overview") : ORCH + (i.hash ? "#" + i.hash : "");
  }
  function build() {
    if (!document.body || document.querySelector(".ho-eco")) return;
    var bar = document.createElement("div");
    bar.className = "ho-eco";
    bar.setAttribute("role", "navigation");
    bar.setAttribute("aria-label", "Écosystème Horacle");
    var html = '<a class="ho-mark" href="' + (inOrch ? "#overview" : ORCH) + '" title="UMAMI : orchestrateur de l\'écosystème Horacle"><i></i>UMAMI</a><span class="ho-eco-sep"></span><nav class="ho-eco-nav">';
    ITEMS.forEach(function (i) {
      if (i.children && i.children.length) {
        html += '<div class="ho-dd" data-ho-group="' + i.id + '">' +
          '<button type="button" class="ho-dd-btn" data-ho-item="' + i.id + '" aria-expanded="false">' +
          '<span>' + i.label + '</span><span class="ho-dd-chev">▾</span></button></div>';
      } else {
        html += '<a href="' + href(i) + '" data-ho-item="' + i.id + '">' + i.label + "</a>";
      }
    });
    html += '</nav><span class="ho-eco-right" data-ho-slot></span>' +
      '<a class="ho-gear" href="' + href(GEAR) + '" data-ho-item="reglages" title="Réglages : apparence, variables, surveillance, code" aria-label="Réglages">' +
      '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"/><circle cx="12" cy="12" r="3"/></svg></a>';
    bar.innerHTML = html;
    document.body.insertBefore(bar, document.body.firstChild);

    // Menus déroulants flottants (évite tout rognage par overflow-x: auto de .ho-eco)
    var menus = {};
    var closeAll = function () {
      bar.querySelectorAll(".ho-dd.open").forEach(function (d) {
        d.classList.remove("open");
        var b = d.querySelector(".ho-dd-btn");
        if (b) b.setAttribute("aria-expanded", "false");
      });
      Object.keys(menus).forEach(function (k) { menus[k].classList.remove("open"); });
    };
    var openGroup = function (id) {
      var wrap = bar.querySelector('.ho-dd[data-ho-group="' + id + '"]');
      var m = menus[id];
      if (!wrap || !m) return;
      var wasOpen = m.classList.contains("open");
      closeAll();
      if (wasOpen) return;
      var rect = wrap.getBoundingClientRect();
      m.style.top = Math.round(rect.bottom) + "px";
      m.style.left = Math.round(Math.min(rect.left, window.innerWidth - 200)) + "px";
      m.classList.add("open");
      wrap.classList.add("open");
      var b = wrap.querySelector(".ho-dd-btn");
      if (b) b.setAttribute("aria-expanded", "true");
    };
    ITEMS.forEach(function (i) {
      if (!i.children || !i.children.length) return;
      var menu = document.createElement("div");
      menu.className = "ho-dd-menu";
      menu.setAttribute("data-ho-menu", i.id);
      var entry = function (c) {
        return '<a href="' + href(c) + '" data-ho-sub="' + c.id + '"><span>' + c.label + '</span>' +
          (c.sub ? '<span class="ho-dd-sub">' + c.sub + "</span>" : "") + "</a>";
      };
      menu.innerHTML = i.children.map(entry).join("") +
        ((i.apps || []).length ? '<div class="ho-dd-foot">Applications</div>' + i.apps.map(entry).join("") : "");
      document.body.appendChild(menu);
      menus[i.id] = menu;
      var wrap = bar.querySelector('.ho-dd[data-ho-group="' + i.id + '"]');
      var timer = null;
      var hoverAt = 0;
      var enter = function () {
        if (timer) { clearTimeout(timer); timer = null; }
        if (!menu.classList.contains("open")) { openGroup(i.id); hoverAt = Date.now(); }
      };
      var leave = function () {
        timer = setTimeout(function () {
          if (!menu.matches(":hover") && !wrap.matches(":hover")) closeAll();
        }, 120);
      };
      wrap.addEventListener("mouseenter", enter);
      wrap.addEventListener("mouseleave", leave);
      menu.addEventListener("mouseenter", enter);
      menu.addEventListener("mouseleave", leave);
      wrap.querySelector(".ho-dd-btn").addEventListener("click", function (ev) {
        ev.stopPropagation();
        // le survol vient d'ouvrir le menu : ce clic ne doit pas le refermer
        if (menu.classList.contains("open") && Date.now() - hoverAt < 600) return;
        openGroup(i.id);
      });
      menu.addEventListener("click", function () { closeAll(); });
    });
    document.addEventListener("click", function (ev) {
      if (!bar.contains(ev.target) && !ev.target.closest(".ho-dd-menu")) closeAll();
    });
    document.addEventListener("keydown", function (ev) { if (ev.key === "Escape") closeAll(); });
    window.addEventListener("scroll", closeAll, { passive: true });

    var mark = function () {
      var cur = current();
      var groupMap = {};
      ITEMS.forEach(function (i) {
        (i.children || []).concat(i.apps || []).forEach(function (c) { groupMap[c.id] = i.id; });
      });
      var activeGroup = groupMap[cur] || cur;
      bar.querySelectorAll("[data-ho-item]").forEach(function (a) {
        var id = a.getAttribute("data-ho-item");
        var on = id === cur || id === activeGroup;
        a.classList.toggle("on", on);
        if (on) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
      });
      Object.keys(menus).forEach(function (k) {
        menus[k].querySelectorAll("[data-ho-sub]").forEach(function (a) {
          a.classList.toggle("on", a.getAttribute("data-ho-sub") === cur);
        });
      });
    };
    mark();
    window.addEventListener("hashchange", mark);
    document.documentElement.classList.add("ho-has-eco");
    if (me) document.documentElement.dataset.hoApp = me;
    function syncHeaderHeight() {
      var hdr = document.querySelector("body > .ho-header, .page > .ho-header, .page > .header");
      if (!hdr) return false;
      var update = function () {
        var h = hdr.getBoundingClientRect().height;
        document.documentElement.style.setProperty("--ho-header-h", h.toFixed(2) + "px");
      };
      update();
      if (window.ResizeObserver && !hdr.__hoObserved) {
        hdr.__hoObserved = true;
        new ResizeObserver(update).observe(hdr);
      }
      return true;
    }
    if (!syncHeaderHeight() && !document.querySelector(".site-header, header.sticky") && window.MutationObserver) {
      var mo = new MutationObserver(function () {
        if (syncHeaderHeight()) mo.disconnect();
      });
      mo.observe(document.body, { childList: true, subtree: true });
    }
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", build);
  else build();
  }
})();
