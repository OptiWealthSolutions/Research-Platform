const API = 'http://localhost:8001/api';

const FILTERS = {
    horizon: {
        opts: [['7', '7 jours'], ['14', '14 jours'], ['30', '30 jours'], ['90', '90 jours'], ['365', '1 an'], ['', 'Toute la période']],
        def: '30',
    },
    category: {
        opts: [
            ['', 'Tous les types'],
            ['central_bank', 'Banques centrales'],
            ['commercial_bank', 'Banques commerciales'],
            ['fund', 'Fonds'],
            ['multilateral', 'Organisations internationales'],
            ['academic', 'Universitaire'],
            ['macro_news', 'Actualité macro'],
        ],
        def: '',
    },
    source: {
        opts: [
            ['', 'Toutes les sources'],
            ['Fed', 'Fed'],
            ['ECB', 'BCE'],
            ['Bank of England', 'Banque d\'Angleterre'],
            ['Bank of Japan', 'Banque du Japon'],
            ['Bank of Canada', 'Banque du Canada'],
            ['SNB', 'BNS'],
            ['Riksbank', 'Riksbank'],
            ['RBI', 'RBI'],
            ['BIS', 'BRI'],
            ['BEA', 'BEA'],
            ['Eurostat', 'Eurostat'],
            ['ING', 'ING Think'],
            ['Wells Fargo', 'Wells Fargo'],
            ['Goldman Sachs', 'Goldman Sachs'],
            ['J.P. Morgan', 'J.P. Morgan'],
            ['HSBC', 'HSBC'],
            ['Danske Bank', 'Danske Bank'],
            ['Man Institute', 'Man Group'],
            ['Robeco', 'Robeco'],
            ['Amundi', 'Amundi'],
            ['NBER', 'NBER'],
            ['NEP', 'RePEc / NEP'],
            ['PIIE', 'PIIE'],
            ['Bruegel', 'Bruegel'],
            ['SSRN', 'SSRN'],
            ['CNBC', 'CNBC'],
            ['WSJ', 'WSJ'],
            ['FT', 'FT'],
            ['Financial Times', 'Financial Times'],
            ['MarketWatch', 'MarketWatch'],
            ['Seeking Alpha', 'Seeking Alpha'],
            ['Investing', 'Investing.com'],
            ['FXStreet', 'FXStreet'],
            ['ForexLive', 'ForexLive'],
            ['Calculated Risk', 'Calculated Risk'],
        ],
        def: '',
    },
    thematic: {
        opts: [
            ['', 'Tous les thèmes'],
            ['Monetary Policy', 'Politique monétaire'],
            ['Inflation', 'Inflation'],
            ['Financial Stability', 'Stabilité financière'],
            ['Liquidity', 'Liquidité'],
            ['Labor Market', 'Emploi'],
            ['Fiscal Policy', 'Budget'],
            ['Digital Currency', 'Monnaie numérique'],
            ['Macro-Finance', 'Macro-finance'],
        ],
        def: '',
    },
    region: {
        opts: [
            ['', 'Toutes les zones'],
            ['US', 'États-Unis (USD)'],
            ['EU', 'Zone euro (EUR)'],
            ['UK', 'Royaume-Uni (GBP)'],
            ['Japan', 'Japon (JPY)'],
            ['China', 'Chine (CNY)'],
            ['Switzerland', 'Suisse (CHF)'],
            ['Canada', 'Canada (CAD)'],
            ['Australia', 'Australie (AUD)'],
            ['New Zealand', 'Nouvelle-Zélande (NZD)'],
            ['Sweden', 'Suède (SEK)'],
            ['India', 'Inde (INR)'],
            ['Global', 'Monde'],
        ],
        def: '',
    },
    pair: {
        opts: [
            ['', 'Toutes les paires'],
            ['EUR/USD', 'EUR/USD'],
            ['USD/JPY', 'USD/JPY'],
            ['GBP/USD', 'GBP/USD'],
            ['USD/CHF', 'USD/CHF'],
            ['USD/CAD', 'USD/CAD'],
            ['AUD/USD', 'AUD/USD'],
            ['USD/CNY', 'USD/CNY'],
            ['EUR/GBP', 'EUR/GBP'],
            ['EUR/JPY', 'EUR/JPY'],
            ['GBP/JPY', 'GBP/JPY'],
            ['DXY', 'DXY'],
        ],
        def: '',
    },
    sentiment: {
        opts: [
            ['', 'Tous les tons'],
            ['positive', 'Favorable'],
            ['neutral', 'Neutre'],
            ['negative', 'Défavorable'],
            ['error', 'Erreur de lecture'],
        ],
        def: '',
    },
};

const SORT_OPTIONS = [
    ['published_date', 'Tri : date'],
    ['interest_score', 'Tri : intérêt'],
    ['impact_score', 'Tri : importance'],
    ['sentiment_score', 'Tri : ton du risque'],
    ['sentiment_abs', 'Tri : conviction'],
    ['source', 'Tri : source A-Z'],
    ['title', 'Tri : titre A-Z'],
];

const BLOC_ORDER = [['US', 'USD'], ['EU', 'EUR'], ['UK', 'GBP'], ['Japan', 'JPY'], ['China', 'CNY'], ['Global', 'GLB']];

const SAVE_KEY = 'mrt_saved';
const VISIT_KEY = 'mrt_last_visit';

const state = {
    papers: [],
    sort: 'published_date',
    savedOnly: false,
    saved: loadSaved(),
    tab: 'feed',
    lastVisit: readVisit(),
    autoTimer: null,
    statusPollTimer: null,
    lastIngestFinished: null,
    syncing: false,
    catalog: null,
    selectedId: null,
    viewMode: 'list',
    quantPapers: [],
    quantCat: 'q-fin.TR',
    quantReady: false,
};

const $ = (id) => document.getElementById(id);

function loadSaved() {
    try { return new Set(JSON.parse(localStorage.getItem(SAVE_KEY) || '[]')); }
    catch { return new Set(); }
}

function persistSaved() {
    localStorage.setItem(SAVE_KEY, JSON.stringify([...state.saved]));
    fetch(`${API}/watchlist`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ids: [...state.saved] }),
    }).catch(() => {});
}

function readVisit() {
    const prev = parseInt(localStorage.getItem(VISIT_KEY) || '0', 10);
    localStorage.setItem(VISIT_KEY, Date.now().toString());
    return prev || Date.now();
}

function isNew(p) {
    return p.created_at && Date.parse(p.created_at) > state.lastVisit;
}

function parseLocalDate(d) {
    if (!d) return null;
    // Heures servies en UTC : retirer le Z les affichait comme des heures locales. Minuit pile = date seule, sans fuseau.
    let s = String(d).replace(/Z$/, '');
    if (/T(?!00:00(:00)?(\.0+)?$)\d/.test(s) && !/[+-]\d\d:?\d\d$/.test(s)) s += 'Z';
    const dt = new Date(s);
    return isNaN(dt.getTime()) ? null : dt;
}

function fmtDate(d) {
    const dt = parseLocalDate(d);
    if (!dt) return d ? String(d).slice(0, 10) : 'date inconnue';
    return dt.toLocaleDateString('fr-FR', { year: 'numeric', month: 'short', day: 'numeric' });
}

function fmtTime(d) {
    const dt = parseLocalDate(d);
    if (!dt) return '';
    const h24 = String(dt.getHours()).padStart(2, '0');
    const mStr = String(dt.getMinutes()).padStart(2, '0');
    return `${h24}:${mStr}`;
}

function fmtDateTime(d) {
    const dt = parseLocalDate(d);
    if (!dt) return fmtDate(d);
    return `${fmtDate(d)} ${fmtTime(d)}`;
}

function esc(s) {
    let t = String(s ?? '');
    t = t.replace(/[\u{1F600}-\u{1F64F}\u{1F300}-\u{1F5FF}\u{1F680}-\u{1F6FF}\u{1F1E0}-\u{1F1FF}\u{2600}-\u{26FF}\u{2700}-\u{27BF}\u{FE00}-\u{FE0F}\u{1F900}-\u{1F9FF}\u{1FA70}-\u{1FAFF}\u{1F000}-\u{1F02F}\u{1F0A0}-\u{1F0FF}\u{1F100}-\u{1F1FF}]/gu, '');
    t = t.replace(/·\s*[▲■▼▶▪▫●◆◆✓✗✔✕★☆]\s*\d+/g, '');
    t = t.replace(/\s*·\s*/g, ' ').replace(/\s{2,}/g, ' ').trim();
    return t.replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
}

// Liens venus des flux : http et https seulement (javascript:, data:… deviennent '').
// L'apostrophe et l'antislash sont encodés : l'adresse reste enfermée dans url('…').
function safeUrl(u) {
    try {
        const url = new URL(String(u ?? '').trim());
        if (url.protocol !== 'http:' && url.protocol !== 'https:') return '';
        return url.href.replace(/'/g, '%27').replace(/\\/g, '%5C');
    } catch { return ''; }
}

// Préfixe technique posé par l'indexation (« [Vector-scored] [Source] Titre ») : masqué à l'affichage, la donnée reste telle quelle.
function textOf(p) {
    let summary = String(p.summary || '').replace(/^\s*\[Vector-[a-z]+\]\s*(\[[^\]]*\]\s*)?/i, '').trim();
    // message interne du tri, pas un résumé
    if (/^Filtered out by Stage \d/i.test(summary)) summary = '';
    const title = String(p.title || '').trim();
    if (title && summary.startsWith(title)) summary = summary.slice(title.length).trim();
    let abstract = String(p.abstract || '').trim();
    if (/^Filtered out by Stage \d/i.test(abstract)) abstract = '';
    const flat = (t) => t.replace(/\s+/g, ' ').replace(/(\.\.\.|…)\s*$/, '').trim();
    // un résumé qui n'est que le début de l'abstract (ou l'inverse) n'est montré qu'une fois
    if (summary && abstract && (flat(abstract).startsWith(flat(summary)) || flat(summary).startsWith(flat(abstract)))) {
        return abstract.length >= summary.length ? { summary: '', abstract } : { summary, abstract: '' };
    }
    return { summary, abstract };
}

function srcMeta(name) {
    if (!state.catalog || !state.catalog.sources) return null;
    return state.catalog.sources.find(s => s.name === name) || null;
}

function categoryLabelOf(p) {
    const meta = srcMeta(p.source);
    if (meta && state.catalog && state.catalog.categories) {
        return state.catalog.categories[meta.category] || meta.category || 'Research';
    }
    if (p.category) return p.category;
    return (p.thematic_tags && p.thematic_tags[0]) || 'Macro Research';
}

function blocOf(p) {
    if (p.area && p.area.length) return p.area.join(' · ');
    const t = p.country_tags || [];
    for (const [r, c] of BLOC_ORDER) if (t.includes(r)) return c;
    return 'GLB';
}

/* ---------- LECTURE DU MOTEUR (Qwen3) ----------
   Le ton se déduit du score. Deux lectures contradictoires = erreur affichée, sans chiffre, hors de tout calcul. */
const THEME_FR = {
    inflation: 'Inflation', growth: 'Croissance', labour: 'Emploi', central_bank: 'Banque centrale', rates: 'Taux', fx: 'Change',
    energy: 'Énergie', metals: 'Métaux', trade: 'Commerce', fiscal_politics: 'Budget et politique', geopolitics: 'Géopolitique',
    flows_risk: 'Flux et risque', financial_stability: 'Stabilité financière', housing: 'Immobilier', research: 'Recherche',
    company: 'Entreprises', crypto: 'Crypto', lifestyle: 'Divers',
};
const themeFr = (t) => THEME_FR[t] || String(t || '').replace(/_/g, ' ');
const BASIS_FR = { texte: 'Texte lu', chapo: 'Extrait lu', titre: 'Titre seul' };
const signed = (v, d = 2) => {
    if (v == null) return 'n/d';
    const t = Math.abs(v).toFixed(d);
    return `${Number(t) === 0 ? '' : v > 0 ? '+' : '\u2212'}${t}`;
};
const toneCls = (lbl) => (lbl === 'positive' ? 'up' : lbl === 'negative' ? 'down' : lbl === 'error' ? 'err' : '');
const toneArrow = (lbl) => (lbl === 'positive' ? '\u25B2' : lbl === 'negative' ? '\u25BC' : '=');

// moteurs de l'actualité (backend/drivers.py) : nom, sens + et sens -
const DRV = {
    cb: ['Banque centrale', 'restrictive', 'accommodante'], inf: ['Inflation', 'plus chaude', 'plus froide'],
    act: ['Activité', 'plus forte', 'plus faible'], fis: ['Budget et dette', 'dérapage', 'consolidation'],
    pol: ['Politique intérieure', 'instabilité', 'stabilisation'], fxi: ['Intervention de change', 'soutien de la devise', 'devise affaiblie'],
    trade: ['Droits de douane', 'durcissement', 'apaisement'], 'geo.me': ['Moyen-Orient', 'escalade', 'désescalade'],
    'geo.ru': ['Russie-Ukraine', 'escalade', 'désescalade'], 'geo.as': ['Chine-Taïwan-Corée', 'escalade', 'désescalade'],
    'geo.ot': ['Autres conflits', 'escalade', 'désescalade'], nrj: ['Énergie', 'offre tendue', 'offre abondante'],
    fin: ['Stabilité financière', 'tension', 'détente'],
};
const drvName = (d) => (DRV[d] ? DRV[d][0] : d);
// le sens est celui du moteur (banque centrale plus restrictive...), jamais celui d'un prix
function drvWord(x) {
    if (x.sens === false || x.label == null) return x.sens === false ? 'sens non mesuré' : 'illisible';
    if (x.label === 'error') return 'illisible';
    const w = DRV[x.d] || [x.d, '+', '-'];
    return x.label === 'positive' ? w[1] : x.label === 'negative' ? w[2] : 'sans sens net';
}
function drvChip(x) {
    const zone = x.z && x.z !== 'GLB' ? ` ${x.z}` : '';
    const cls = x.label === 'error' ? 'err' : '';
    const arrow = x.label === 'positive' ? '\u25B2 ' : x.label === 'negative' ? '\u25BC ' : '';
    const t = `${drvName(x.d)}${zone} : ${drvWord(x)}${x.score != null ? ` (${signed(x.score)})` : ''} , probabilité ${Math.round(100 * x.p)} %`;
    return `<span class="ne-chip dv-chip ${cls}" title="${esc(t)}">${arrow}${esc(drvName(x.d))}${esc(zone)}</span>`;
}

function basisOf(p) {
    const rd = p.news_read;
    if (!rd) return 'Pas encore lu';
    if (rd.basis === 'texte') return BASIS_FR.texte;
    return p.text_access === 'paywall' ? 'Paywall, extrait seul' : (BASIS_FR[rd.basis] || rd.basis);
}

function impactChip(p) {
    const v = p.impact_score != null ? Number(p.impact_score) : null;
    if (v == null) return '';
    return `<span class="ne-chip ne-imp${v >= 70 ? ' hi' : ''}" title="Importance pour la macro et le change, 0 à 100">${v.toFixed(0)}</span>`;
}

// sens de chaque devise citée, puis ton du risque ; les lectures sans sens net ne prennent pas de place
function readChips(p) {
    const rd = p.news_read;
    if (!rd || rd.status === 'dataset') return '';
    const fx = Object.entries(rd.fx || {}).filter(([, s]) => s.label !== 'neutral').map(([c, s]) =>
        s.label === 'error'
            ? `<span class="ne-chip err" title="${esc(s.error || 'lecture contradictoire')}">${esc(c)} erreur</span>`
            : `<span class="ne-chip ${toneCls(s.label)}" title="${esc(c)} ${signed(s.score)} : devise plus ${s.score > 0 ? 'forte' : 'faible'}${forceTxt(s)}">${toneArrow(s.label)} ${esc(c)}${s.z != null ? ` ${signed(s.z, 1)}` : ''}</span>`);
    const r = rd.risk || {};
    if (r.label === 'error') fx.push(`<span class="ne-chip err" title="${esc(r.error || '')}">Risque erreur</span>`);
    else if (r.label === 'positive' || r.label === 'negative') fx.push(`<span class="ne-chip ${toneCls(r.label)}" title="Ton du risque ${signed(r.score)}">Risque ${signed(r.score, 1)}</span>`);
    const th = rd.themes && rd.themes[0];
    const dv = (rd.drivers || []).map(drvChip).join('');
    return `${dv || (th ? `<span class="ne-chip">${esc(themeFr(th.theme))}</span>` : '')}${fx.join('')}<span class="ne-basis${rd.basis === 'texte' ? ' full' : ''}">${esc(basisOf(p))}</span>`;
}

function sentimentChip(p) {
    if (p.news_read) return readChips(p);
    const lbl = p.sentiment_label;
    if (!lbl) return '';
    if (lbl === 'error' || p.sentiment_score == null) return '<span class="ne-chip err">Erreur de lecture</span>';
    return `<span class="ne-chip ${toneCls(lbl)}" title="Ton du texte">Ton ${signed(Number(p.sentiment_score))}</span>`;
}

// barre -1 à +1 : intervalle de confiance, repère au net, filet central à zéro
function ciBar(net, lo95, hi95, cls) {
    if (net == null) return '<span class="ne-ci"></span>';
    const x = (v) => ((Math.max(-1, Math.min(1, v)) + 1) * 50).toFixed(1);
    const lo = x(lo95 ?? net), hi = x(hi95 ?? net);
    return `<span class="ne-ci ${cls}"><i style="left:${lo}%;width:${(hi - lo).toFixed(1)}%"></i><b style="left:${x(net)}%"></b></span>`;
}

const ciTxt = (m) => (m && m.lo != null ? `[${signed(m.lo)} ; ${signed(m.hi)}]` : 'n/d');
// le signe n'est dit que si l'intervalle à 95 % exclut zéro
const SIGN_FR = { hausse: 'signe établi', baisse: 'signe établi', 'partagé': 'signe non établi', 'trop peu': 'trop peu d\'articles', muet: 'muet' };
// force d'un article, sur une échelle commune à toutes les devises
const forceTxt = (s) => (s.z == null ? '' : ` · force ${signed(s.z, 1)} fois l'article habituel`);

function pairsHtml(p) {
    const pairs = (p.currency_pairs || []).slice(0, 4).map(fx => `<span class="pair-chip">${esc(fx)}</span>`).join('');
    return pairs;
}

const themeOf = (p) => {
    const th = p.news_read && p.news_read.themes && p.news_read.themes[0];
    if (th) return themeFr(th.theme);
    return (p.thematic_tags && p.thematic_tags[0]) || categoryLabelOf(p);
};

// ton du risque et sens des devises citées : seules les lectures qui ont un sens prennent une couleur
function toneHtml(p) {
    const rd = p.news_read;
    if (!rd) return sentimentChip(p) || '<span class="muet">non lu</span>';
    if (rd.status === 'dataset') return '<span class="muet">statistique</span>';
    const out = Object.entries(rd.fx || {}).filter(([, x]) => x.label !== 'neutral').map(([c, x]) => (x.label === 'error'
        ? `<span class="ne-chip err" title="${esc(x.error || 'lecture contradictoire')}">${esc(c)} erreur</span>`
        : `<span class="ne-chip ${toneCls(x.label)}" title="${esc(c)} ${signed(x.score)} : devise plus ${x.score > 0 ? 'forte' : 'faible'}${forceTxt(x)}">${toneArrow(x.label)} ${esc(c)}</span>`));
    const r = rd.risk || {};
    if (r.label === 'error') out.push(`<span class="ne-chip err" title="${esc(r.error || '')}">Risque erreur</span>`);
    else if (r.label === 'positive' || r.label === 'negative') out.push(`<span class="ne-chip ${toneCls(r.label)}" title="Ton du risque ${signed(r.score)}">Risque ${signed(r.score, 1)}</span>`);
    return out.join('') || '<span class="muet">neutre</span>';
}

function pairsShort(p, n = 2) {
    const all = p.currency_pairs || [];
    const more = all.length > n ? `<span class="muet" title="${esc(all.slice(n).join(', '))}">+${all.length - n}</span>` : '';
    return all.slice(0, n).map(fx => `<span class="pair-chip">${esc(fx)}</span>`).join('') + more;
}

const dayKey = (d) => { const dt = parseLocalDate(d); return dt ? dt.toDateString() : ''; };

function dayLabel(d) {
    const dt = parseLocalDate(d);
    if (!dt) return 'Sans date';
    const now = new Date(), y = new Date(now); y.setDate(now.getDate() - 1);
    if (dt.toDateString() === now.toDateString()) return 'Aujourd\'hui';
    if (dt.toDateString() === y.toDateString()) return 'Hier';
    const t = dt.toLocaleDateString('fr-FR', { weekday: 'long', day: 'numeric', month: 'long', ...(dt.getFullYear() !== now.getFullYear() && { year: 'numeric' }) });
    return t.charAt(0).toUpperCase() + t.slice(1);
}

// heure dans un fil trié par date ; jour et mois sinon. Minuit pile = date seule, sans heure.
function whenShort(d) {
    const dt = parseLocalDate(d);
    if (!dt) return '';
    const hasTime = !/T00:00(:00)?(\.0+)?Z?$/.test(String(d)) && String(d).includes('T');
    const day = dt.toLocaleDateString('fr-FR', { day: '2-digit', month: '2-digit' });
    if (state.sort === 'published_date') return hasTime ? fmtTime(d) : '—';
    return hasTime ? `${day} ${fmtTime(d)}` : day;
}

function rowHtml(p) {
    const cls = `ligne${p.id === state.selectedId ? ' active' : ''}`;
    const v = p.impact_score != null ? Number(p.impact_score) : null;
    return `
        <button type="button" class="${cls}" data-id="${esc(p.id)}">
            <span class="c-heure">${esc(whenShort(p.published_date))}</span>
            <span class="c-source">${esc(p.source || 'Source')}</span>
            <span class="c-titre">${state.saved.has(p.id) ? '<span class="ho-badge ink">Enregistré</span> ' : ''}${esc(p.title || '')}${p.thesis ? ` <span class="ho-badge">${esc(p.thesis)}</span>` : ''}</span>
            <span class="c-theme">${esc(themeOf(p))}</span>
            <span class="c-paires">${pairsShort(p)}</span>
            <span class="c-ton">${toneHtml(p)}</span>
            <span class="c-imp${v != null && v >= 70 ? ' fort' : ''}" title="Importance pour la macro et le change, 0 à 100">${v != null ? v.toFixed(0) : ''}</span>
        </button>`;
}

function listHtml(list) {
    const byDay = state.sort === 'published_date';
    let day = null;
    const rows = list.map(p => {
        let head = '';
        if (byDay && dayKey(p.published_date) !== day) {
            day = dayKey(p.published_date);
            head = `<div class="jour">${esc(dayLabel(p.published_date))}</div>`;
        }
        return head + rowHtml(p);
    }).join('');
    return `<div class="depeches">
        <div class="ligne entete" aria-hidden="true"><span class="c-heure">${byDay ? 'Heure' : 'Date'}</span><span class="c-source">Source</span><span class="c-titre">Titre</span><span class="c-theme">Thème</span><span class="c-paires">Paires</span><span class="c-ton">Ton</span><span class="c-imp" title="Importance, 0 à 100">Imp.</span></div>
        ${rows}</div>`;
}

// grille : une image seulement quand l'article en a une ; une image refusée par l'éditeur est retirée
function gridCard(p) {
    const img = safeUrl(p.image_url);
    const t = textOf(p);
    return `
        <button type="button" class="carte${p.id === state.selectedId ? ' active' : ''}" data-id="${esc(p.id)}">
            ${img ? `<img src="${esc(img)}" alt="" referrerpolicy="no-referrer">` : ''}
            <span class="carte-tete"><span>${esc(p.source || 'Source')}</span><span>${esc(fmtDateTime(p.published_date))}</span></span>
            <span class="carte-titre">${state.saved.has(p.id) ? '<span class="ho-badge ink">Enregistré</span> ' : ''}${esc(p.title || '')}</span>
            ${t.summary || t.abstract ? `<span class="carte-resume">${esc(t.summary || t.abstract)}</span>` : ''}
            <span class="carte-pied"><span class="ho-badge">${esc(themeOf(p))}</span>${pairsShort(p, 3)}${toneHtml(p)}</span>
        </button>`;
}

// une image n'occupe de place qu'une fois chargée : refusée par l'éditeur, elle ne laisse aucun cadre vide
function showLoadedImages(root) {
    root.querySelectorAll('img').forEach(i => {
        const ok = () => i.classList.add('ok');
        if (i.complete && i.naturalWidth) ok();
        else i.addEventListener('load', ok);
        i.addEventListener('error', () => i.remove());
    });
}

/* ---------- FENÊTRE DE LECTURE ---------- */
let readerBack = null;

function openReader(kicker, html) {
    const box = $('reader'), body = $('feed-preview');
    if (box.classList.contains('hidden')) readerBack = document.activeElement;
    $('reader-kicker').textContent = kicker;
    body.innerHTML = html;
    body.scrollTop = 0;
    box.classList.remove('hidden');
    document.documentElement.classList.add('lecture');
    $('btn-reader-close').focus({ preventScroll: true });
}

function closeReader() {
    if ($('reader').classList.contains('hidden')) return;
    $('reader').classList.add('hidden');
    document.documentElement.classList.remove('lecture');
    // le fil a pu être redessiné pendant la lecture : le clavier revient sur la ligne de l'article
    if (readerBack && !readerBack.isConnected) readerBack = document.querySelector(`#feed-list [data-id="${CSS.escape(String(state.selectedId))}"]`);
    state.selectedId = null;
    zoneOpen = drvOpen = null;
    document.querySelectorAll('.ligne.active, .carte.active, .sig.on').forEach(x => x.classList.remove('active', 'on'));
    if (readerBack && readerBack.isConnected) readerBack.focus({ preventScroll: true });
}

function buildFilters() {
    for (const [key, cfg] of Object.entries(FILTERS)) {
        const el = $(`filter-${key}`);
        if (el) {
            el.innerHTML = cfg.opts
                .map(([v, l]) => `<option value="${v}"${v === cfg.def ? ' selected' : ''}>${esc(l)}</option>`)
                .join('');
        }
    }
    const sortEl = $('sort-select');
    if (sortEl && !sortEl.options.length) {
        sortEl.innerHTML = SORT_OPTIONS
            .map(([v, l]) => `<option value="${v}"${v === state.sort ? ' selected' : ''}>${l}</option>`)
            .join('');
    }
}

// les filtres repliés disent combien d'entre eux sont actifs : rien ne filtre en silence
const MORE_IDS = ['filter-category', 'filter-source', 'filter-region', 'filter-sentiment', 'filter-author', 'filter-domain', 'filter-doi', 'filter-date-from', 'filter-date-to'];
function countMore() {
    const n = MORE_IDS.filter(id => $(id) && $(id).value).length;
    const open = !$('filter-more').classList.contains('hidden');
    $('btn-more').textContent = `${open ? 'Moins de filtres' : 'Plus de filtres'}${n ? ` (${n})` : ''}`;
    $('btn-more').setAttribute('aria-expanded', String(open));
}

function showMore(open) {
    $('filter-more').classList.toggle('hidden', !open);
    countMore();
}

function wireEvents() {
    const debounce = (fn) => { let t; return () => { clearTimeout(t); t = setTimeout(fn, 250); }; };
    const feed = debounce(() => { countMore(); loadPapers(); });
    const quant = debounce(() => loadQuantPapers());

    ['filter-search', 'filter-author', 'filter-doi', 'filter-domain'].forEach(id => $(id).addEventListener('input', feed));
    ['filter-date-from', 'filter-date-to'].forEach(id => $(id).addEventListener('change', feed));
    ['horizon', 'category', 'source', 'thematic', 'region', 'pair', 'sentiment'].forEach(k => {
        $(`filter-${k}`).addEventListener('change', () => { countMore(); loadPapers(); });
    });
    $('quant-search').addEventListener('input', quant);
    ['quant-cat', 'quant-asset', 'quant-strategy'].forEach(id => $(id).addEventListener('change', () => loadQuantPapers()));

    $('btn-more').addEventListener('click', () => showMore($('filter-more').classList.contains('hidden')));
    $('btn-refresh').addEventListener('click', () => syncAndRefresh());
    $('btn-analyze').addEventListener('click', runEmbeddingProp);
    $('btn-auto').addEventListener('click', toggleAuto);
    $('btn-compare-run').addEventListener('click', loadCompare);
    $('btn-export').addEventListener('click', exportCsv);
    $('btn-reader-close').addEventListener('click', closeReader);
    $('reader-backdrop').addEventListener('click', closeReader);

    document.querySelectorAll('[data-view]').forEach(b => b.addEventListener('click', () => {
        state.viewMode = b.dataset.view;
        document.querySelectorAll('[data-view]').forEach(x => x.setAttribute('aria-pressed', String(x === b)));
        renderCards();
    }));

    document.querySelectorAll('.tab').forEach(tabEl => {
        tabEl.addEventListener('click', (e) => {
            e.preventDefault();
            switchTab(tabEl.dataset.tab);
        });
    });

    $('sort-select').addEventListener('change', (e) => {
        state.sort = e.target.value;
        renderCards();
    });

    $('btn-saved').addEventListener('click', () => {
        state.savedOnly = !state.savedOnly;
        $('btn-saved').setAttribute('aria-pressed', String(state.savedOnly));
        renderCards();
    });

    document.addEventListener('keydown', (e) => {
        const typing = ['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement.tagName);
        const reading = !$('reader').classList.contains('hidden');
        if (e.key === 'Escape') {
            if (reading) closeReader();
            else document.activeElement.blur();
        } else if (reading && e.key === 'Tab') {
            // le clavier reste dans la fenêtre de lecture tant qu'elle est ouverte
            const f = [...document.querySelectorAll('.reader-panel :is(a[href], button:not(:disabled), input, summary)')];
            const first = f[0], last = f[f.length - 1];
            if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
            else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
        } else if (typing || reading || e.metaKey || e.ctrlKey || e.altKey) {
            return;
        } else if (e.key === '/' && state.tab !== 'compare') {
            e.preventDefault();
            $(state.tab === 'quant' ? 'quant-search' : 'filter-search').focus();
        } else if (e.key === 'r') {
            refreshAll(true);
        }
    });
}

function startClock() {
    const clockEl = $('clock');
    const badgesEl = $('session-badges');
    if (!clockEl && !badgesEl) return;
    const sessions = [['SYD', 22, 7], ['TOK', 0, 9], ['LDN', 8, 17], ['NYC', 13, 22]];
    const tick = () => {
        const now = new Date(), h = now.getUTCHours(), pad = (n) => String(n).padStart(2, '0');
        if (clockEl) clockEl.textContent = `${pad(h)}:${pad(now.getUTCMinutes())}:${pad(now.getUTCSeconds())} UTC`;
        if (badgesEl) {
            badgesEl.innerHTML = sessions.map(([name, o, c]) => {
                const open = o < c ? (h >= o && h < c) : (h >= o || h < c);
                return `<span class="px-1 rounded-sm border ${open ? 'text-brand-up border-brand-up/40 bg-brand-up/10' : 'text-brand-textMuted border-brand-border'}">${name}</span>`;
            }).join('');
        }
    };
    tick();
    setInterval(tick, 1000);
}

async function refreshAll(spin) {
    const btn = $('btn-refresh');
    if (spin && btn) btn.classList.add('busy');
    try {
        // independent panels: fetched in parallel (the page waited for the sum of the four)
        await Promise.all([
            state.tab === 'quant' ? loadQuantPapers() : loadPapers(),
            loadMarketSentiment(),
            loadDrivers(),
            loadBoard(),
            loadStats(),
        ]);
    } finally {
        if (btn && !state.syncing) btn.classList.remove('busy');
    }
}

async function waitForIngestDone(maxWaitMs = 240000) {
    const deadline = Date.now() + maxWaitMs;
    await new Promise(r => setTimeout(r, 900));
    while (Date.now() < deadline) {
        try {
            const res = await fetch(`${API}/ingest/status`);
            if (res.ok) {
                const st = await res.json();
                if (st.last && st.last.finished_at) {
                    state.lastIngestFinished = st.last.finished_at;
                }
                if (!st.running) return st;
            }
        } catch (e) { /* keep polling until deadline */ }
        await new Promise(r => setTimeout(r, 1500));
    }
    return null;
}

async function syncAndRefresh() {
    if (state.syncing) return;
    state.syncing = true;
    const btn = $('btn-refresh');
    if (btn) {
        btn.classList.add('busy');
        btn.textContent = 'Synchronisation…';
    }
    try {
        await fetch(`${API}/ingest?analyze=true`, { method: 'POST' }).catch(() => {});
        await waitForIngestDone();
        await refreshAll(false);
    } finally {
        state.syncing = false;
        if (btn) {
            btn.classList.remove('busy');
            btn.textContent = 'Synchroniser';
        }
    }
}

function setStatus(text, cls) {
    const el = $('status-indicator');
    if (!el) return;
    el.textContent = text;
    el.className = `text-[11px] ${cls}`;
}

async function loadStats() {
    const el = $('stats-line');
    try {
        const s = await (await fetch(`${API}/stats`)).json();
        if (el) {
            el.textContent = `${s.total} docs`;
        }
        const existingKpi = document.getElementById('header-stats-kpi');
        if (existingKpi) existingKpi.remove();
    } catch (e) { /* silent */ }
}

const ZONE_CLS = { hausse: 'up', baisse: 'down' };
const SIGN_SHORT = { hausse: 'établi', baisse: 'établi', 'partagé': 'non établi', 'trop peu': 'trop peu', muet: 'muet' };
const REGION_OF = {
    USD: 'US', EUR: 'EU', GBP: 'UK', JPY: 'Japan', CNY: 'China', CHF: 'Switzerland', CAD: 'Canada', AUD: 'Australia', NZD: 'New Zealand',
};
let zoneOpen = null;

/* Sens de chaque devise dans les news (48 h) : net, intervalle à 95 %, ce qui a été lu, ce qui est en erreur. */
async function loadMarketSentiment() {
    const strip = $('market-sentiment-strip');
    if (!strip) return;
    try {
        const r = await fetch(`${API}/news/zones?hours=48`);
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        renderZones(strip, await r.json());
    } catch (e) {
        strip.innerHTML = `<div class="ne-foot err">Sens des devises indisponible : ${esc(e.message)}</div>`;
    }
}

function renderZones(strip, b) {
    const pc = (n) => (b.events ? `${Math.round(100 * n / b.events)} %` : 'n/d');
    strip.innerHTML = `
        <div class="sigs devises">
            <div class="sig entete" aria-hidden="true"><span class="g-nom">Devise</span><span class="g-n">Actus</span><span class="g-net">Net</span><span class="g-barre">−1 à +1</span><span class="g-ic">Intervalle 95 %</span><span class="g-lecture">Signe</span></div>
            ${b.zones.map(z => `
            <button type="button" class="sig${zoneOpen === z.zone ? ' on' : ''}" data-z="${esc(z.zone)}">
                <span class="g-nom">${esc(z.zone)}</span>
                <span class="g-n">${z.n}</span>
                <span class="g-net ${ZONE_CLS[z.label] || ''}">${signed(z.net)}</span>
                <span class="g-barre">${ciBar(z.net, z.lo, z.hi, ZONE_CLS[z.label] || '')}</span>
                <span class="g-ic">${ciTxt(z)}</span>
                <span class="g-lecture">${esc(SIGN_SHORT[z.label] || z.label)}${(z.coverage || {}).erreurs ? ` <span class="err">${z.coverage.erreurs} err.</span>` : ''}</span>
            </button>`).join('')}
        </div>
        <p class="bloc-pied"><span>${b.events} actualités</span><span>${pc(b.read)} lues sur le texte entier</span><span class="${b.errors ? 'err' : ''}">${b.errors} en erreur, hors calcul</span></p>`;
    strip.querySelectorAll('button.sig').forEach(btn => btn.addEventListener('click', () => {
        const z = b.zones.find(x => x.zone === btn.dataset.z);
        if (!z) return;
        zoneOpen = z.zone;
        strip.querySelectorAll('.sig').forEach(x => x.classList.toggle('on', x === btn));
        openReader(`Sens du ${z.zone}, 48 h`, zoneDetail(z, b));
        const f = $('feed-preview').querySelector('[data-region]');
        if (f) f.addEventListener('click', () => {
            $('filter-region').value = f.dataset.region;
            closeReader();
            showMore(true);
            loadPapers();
            $('feed-section').scrollIntoView({ behavior: 'smooth', block: 'start' });
        });
    }));
}

function zoneDetail(z, b) {
    const c = z.coverage || {}, rk = z.risk || {};
    const list = (xs) => (xs && xs.length ? xs.map(t => `<li><span class="${toneCls(t.label)}">${signed(t.score)}</span>
        <div><a href="${esc(safeUrl(t.url) || '#')}" target="_blank" rel="noopener">${esc(t.title)}</a>
        <em>${esc(t.source)} · ${esc(fmtDateTime(t.published))} · importance ${Math.round(t.importance)} · ${esc(BASIS_FR[t.basis] || t.basis)}${t.media > 1 ? ` · ${t.media} médias` : ''}</em></div></li>`).join('')
        : '<li class="none">Aucune actualité lue dans ce sens.</li>');
    const h = z.history || [], max = Math.max(0.1, ...h.map(d => Math.abs(d.net)));
    const th = (z.themes || []).map(t => `<li><span>${esc(themeFr(t.theme))}${t.emerging ? ' <span class="err">émergent</span>' : ''}</span>
        <span>${Math.round(t.share)} %${t.past != null ? ` <em>contre ${Math.round(t.past)} %</em>` : ''}</span></li>`).join('');
    return `<div class="ne-detail">
        <div><h4>${esc(z.zone)} plus forte</h4><ul class="ne-arts">${list(z.up)}</ul></div>
        <div><h4>${esc(z.zone)} plus faible</h4><ul class="ne-arts">${list(z.down)}</ul></div>
        <div><h4>Mesure</h4><ul class="ne-facts">
            <li><span>Net</span><span>${signed(z.net)} <em>${ciTxt(z)}</em></span></li>
            <li><span>Signe</span><span>${esc(SIGN_FR[z.label] || z.label)}</span></li>
            <li><span>Contre la médiane passée</span><span>${z.vs_past != null ? signed(z.vs_past) : `n/d <em>${z.days || 0} jours sur 10</em>`}</span></li>
            <li><span>Attention</span><span>${z.attention != null ? `×${z.attention.toFixed(2)}` : 'n/d'}</span></li>
            <li><span>Ton du risque</span><span>${signed(rk.net)} <em>${ciTxt(rk)}</em></span></li>
            <li><span>Textes lus · extraits · paywall</span><span>${c.lus || 0} · ${c.extrait || 0} · ${c.paywall || 0}</span></li></ul>
            <h4>Jour par jour</h4><div class="ne-hist">${h.map(d => `<span title="${esc(d.date)} : ${signed(d.net)} ${ciTxt(d)} sur ${d.n}${d.sign ? '' : ', signe non établi'}"><i class="${d.net >= 0 ? 'up' : 'down'}${d.sign ? '' : ' flat'}" style="height:${(Math.abs(d.net) / max * 50).toFixed(1)}%"></i></span>`).join('')}</div></div>
        <div><h4>Sujets</h4><ul class="ne-facts">${th || '<li class="none">n/d</li>'}</ul>
            ${(z.errors || []).length ? `<h4>En erreur</h4><ul class="ne-arts">${z.errors.map(e => `<li class="wide"><div>${esc(e.title)}<em class="err">${esc(e.error || '')}</em></div></li>`).join('')}</ul>` : ''}
            ${REGION_OF[z.zone] ? `<button type="button" class="ho-btn sm" data-region="${esc(REGION_OF[z.zone])}">Filtrer le fil sur cette zone</button>` : ''}</div>
        <details class="ne-method"><summary>Méthode</summary><ul>${Object.values(b.method || {}).map(m => `<li>${esc(m)}</li>`).join('')}</ul></details>
    </div>`;
}

/* Moteurs de l'actualité (48 h) : chaleur contre leur propre passé, sens du moteur quand il est mesuré, histoires. */
let drvOpen = null;
async function loadDrivers() {
    const el = $('drivers-strip');
    if (!el) return;
    try {
        const r = await fetch(`${API}/news/drivers?hours=48`);
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        const b = await r.json();
        if (b.ok === false) throw new Error(b.error);
        renderDrivers(el, b);
    } catch (e) {
        el.innerHTML = `<div class="ne-foot err">Moteurs indisponibles : ${esc(e.message)}</div>`;
    }
}

const heatTxt = (z) => (z == null ? 'n/d' : `${signed(z, 1)} σ`);

function renderDrivers(el, b) {
    el.innerHTML = `
        <div class="sigs moteurs">
            <div class="sig entete" aria-hidden="true"><span class="g-nom">Moteur</span><span class="g-n">Actus</span><span class="g-chaleur">Chaleur</span><span class="g-net">Net</span><span class="g-barre">−1 à +1</span><span class="g-lecture">Lecture</span></div>
            ${b.drivers.map(r => {
                const n = r.net || {}, cls = ZONE_CLS[n.label] || '';
                const lecture = !r.direction_read ? 'sens non mesuré' : n.sign ? (n.net > 0 ? r.plus : r.minus) : (SIGN_SHORT[n.label] || n.label || 'n/d');
                return `<button type="button" class="sig${drvOpen === r.driver ? ' on' : ''}" data-d="${esc(r.driver)}">
                    <span class="g-nom">${esc(r.name)}</span>
                    <span class="g-n">${r.n}</span>
                    <span class="g-chaleur${r.heat_z != null && r.heat_z >= 2 ? ' hot' : ''}" title="${r.share} % du flux">${heatTxt(r.heat_z)}</span>
                    <span class="g-net ${cls}">${r.direction_read && n.net != null ? signed(n.net) : '—'}</span>
                    <span class="g-barre">${r.direction_read ? ciBar(n.net, n.lo, n.hi, cls) : ''}</span>
                    <span class="g-lecture ${n.sign && r.direction_read ? cls : ''}">${esc(lecture)}</span>
                </button>`;
            }).join('')}
        </div>
        <p class="bloc-pied"><span>${b.events} actualités</span><span>chaleur contre les ${b.history_days} jours passés</span><span>modèle ${esc(b.model)}</span></p>`;
    el.querySelectorAll('button.sig').forEach(btn => btn.addEventListener('click', () => {
        const r = b.drivers.find(x => x.driver === btn.dataset.d);
        if (!r) return;
        drvOpen = r.driver;
        el.querySelectorAll('.sig').forEach(x => x.classList.toggle('on', x === btn));
        openReader(`${r.name}, ${b.hours} h`, driverDetail(r, b));
    }));
}

// mesure hors échantillon : [valeur, borne basse, borne haute] de l'IC à 95 %
const ciM = (v) => (Array.isArray(v) ? `${v[0].toFixed(2)} <em>[${v[1].toFixed(2)} ; ${v[2].toFixed(2)}]</em>` : v != null ? Number(v).toFixed(2) : 'n/d');

function driverDetail(r, b) {
    const m = (b.measures || {})[r.driver] || {};
    const story = (s) => `<li class="wide"><div><a href="${esc(safeUrl((s.items[0] || {}).url) || '#')}" target="_blank" rel="noopener">${esc(s.title)}</a>
        <em>${s.media} média${s.media > 1 ? 's' : ''} · ${s.articles} article${s.articles > 1 ? 's' : ''} · ${esc(s.zones.join(' '))} · ${esc(fmtDateTime(s.first))} à ${esc(fmtDateTime(s.last))}
        ${s.last_12h ? ` · ${s.last_12h} sur 12 h` : ''}${s.novelty != null ? ` · nouveauté ${s.novelty.toFixed(2)}` : ''}
        ${s.direction && s.direction.net != null ? ` · <span class="${ZONE_CLS[s.direction.label] || ''}">${signed(s.direction.net)}</span>` : ''}</em>
        ${s.items.length > 1 ? `<ul class="dv-items">${s.items.slice(1).map(i => `<li>${esc(i.title)} <em>${esc(i.source)}</em></li>`).join('')}</ul>` : ''}</div></li>`;
    const h = r.history || [], max = Math.max(1, ...h.map(d => d.n));
    const zones = (r.zones || []).map(z => `<li><span>${esc(z.zone)} <em>${z.n}</em></span><span class="${ZONE_CLS[z.label] || ''}">${signed(z.net)} <em>${ciTxt(z)}</em></span></li>`).join('');
    return `<div class="ne-detail">
        <div class="dv-stories"><h4>Histoires</h4><ul class="ne-arts">${r.stories.length ? r.stories.map(story).join('') : '<li class="none">Aucune actualité de ce moteur sur la fenêtre.</li>'}</ul></div>
        <div><h4>Mesure</h4><ul class="ne-facts">
            <li><span>Actualités</span><span>${r.n} <em>${r.share} % du flux</em></span></li>
            <li><span>Part habituelle</span><span>${r.past_share != null ? `${r.past_share} %` : 'n/d'} <em>${r.past_windows} fenêtres</em></span></li>
            <li><span>Chaleur</span><span>${heatTxt(r.heat_z)}</span></li>
            ${r.direction_read ? `<li><span>Sens net</span><span>${signed((r.net || {}).net)} <em>${ciTxt(r.net)}</em></span></li>
                <li><span>+ / −</span><span>${esc(r.plus)} / ${esc(r.minus)}</span></li>` : '<li><span>Sens</span><span>non mesuré : le modèle ne bat pas la réponse constante</span></li>'}
            <li><span>Repérage, AUC</span><span>${m.auc != null ? m.auc.toFixed(3) : 'n/d'} <em>${m.n || 0} exemples</em></span></li>
            <li><span>Précision</span><span>${ciM(m.precision)}</span></li>
            <li><span>Rappel</span><span>${ciM(m.recall)}</span></li>
            ${m.direction_ok != null ? `<li><span>Sens juste</span><span>${ciM(m.direction_ok)} <em>contre ${Number(m.base).toFixed(2)} constant</em></span></li>` : ''}</ul>
            <p class="ne-note">Mesures hors échantillon (validation croisée), intervalle à 95 %.</p>
            ${zones ? `<h4>Par zone</h4><ul class="ne-facts">${zones}</ul>` : ''}
            <h4>Jour par jour</h4><div class="ne-hist dv-hist">${h.map(d => `<span title="${esc(d.date)} : ${d.n} actualités${d.net != null ? `, sens ${signed(d.net)}` : ''}"><i class="${d.net == null ? 'flat' : d.net >= 0 ? 'up' : 'down'}" style="height:${(d.n / max * 100).toFixed(1)}%"></i></span>`).join('')}</div></div>
        <details class="ne-method"><summary>Méthode</summary><ul>${Object.values(b.method || {}).map(x => `<li>${esc(x)}</li>`).join('')}</ul></details>
    </div>`;
}

async function loadBoard() {
    const boardEl = $('board');
    if (!boardEl) return;
    const days = ($('filter-horizon') && $('filter-horizon').value) || '30';
    try {
        const b = await (await fetch(`${API}/board?days=${days}`)).json();
        if ($('board-window')) $('board-window').textContent = `window ${b.window_days}d`;
        const active = $('filter-region') ? $('filter-region').value : '';
        boardEl.innerHTML = b.blocs.map(bl => {
            const tot = bl.count || 1, w = (n) => `${(n / tot * 100).toFixed(0)}%`;
            const score = bl.count ? (bl.score >= 0 ? '+' : '') + bl.score.toFixed(2) : '-';
            const sc = bl.count === 0 ? 'score-neu' : bl.score > 0.03 ? 'score-pos' : bl.score < -0.03 ? 'score-neg' : 'score-neu';
            return `<div class="bloc ${bl.region === active ? 'active' : ''}" data-region="${bl.region}">
                <div class="flex items-center justify-between">
                    <span class="text-xs font-bold tracking-wide">${bl.bloc}</span>
                    <span class="text-sm font-bold ${sc} tabular-nums">${score}</span>
                </div>
                <div class="flex items-center justify-between mt-1 mb-1.5">
                    <span class="text-[9px] text-brand-textMuted">${bl.count} docs</span>
                    <span class="text-[9px] text-brand-textMuted tabular-nums"><span class="text-brand-up">${bl.positive}</span>/${bl.neutral}/<span class="text-brand-down">${bl.negative}</span></span>
                </div>
                <div class="bloc-bar">
                    <span style="width:${w(bl.positive)};background:var(--ho-pos)"></span>
                    <span style="width:${w(bl.neutral)};background:var(--ho-soft2)"></span>
                    <span style="width:${w(bl.negative)};background:var(--ho-neg)"></span>
                </div></div>`;
        }).join('');
        document.querySelectorAll('.bloc').forEach(el => el.addEventListener('click', () => {
            const sel = $('filter-region');
            if (!sel) return;
            sel.value = (sel.value === el.dataset.region) ? '' : el.dataset.region;
            loadPapers();
            document.querySelectorAll('.bloc').forEach(x => x.classList.toggle('active', x.dataset.region === sel.value));
        }));
    } catch (e) { /* board optional */ }
}

async function loadPapers() {
    skeleton();
    countMore();
    setStatus('FETCHING', 'text-brand-amber');
    try {
        const u = new URL(`${API}/papers`);
        const sv = $('filter-search') ? $('filter-search').value.trim() : '';
        if (sv) u.searchParams.set('search', sv);
        const au = $('filter-author') ? $('filter-author').value.trim() : '';
        if (au) u.searchParams.set('author', au);
        const doi = $('filter-doi') ? $('filter-doi').value.trim() : '';
        if (doi) u.searchParams.set('doi', doi);
        const dom = $('filter-domain') ? $('filter-domain').value.trim() : '';
        if (dom) u.searchParams.set('domain', dom);
        const df = $('filter-date-from') ? $('filter-date-from').value : '';
        if (df) u.searchParams.set('start_date', df);
        const dt = $('filter-date-to') ? $('filter-date-to').value : '';
        if (dt) u.searchParams.set('end_date', dt);
        const h = $('filter-horizon') ? $('filter-horizon').value : '';
        if (h) u.searchParams.set('horizon_days', h);
        const cat = $('filter-category') ? $('filter-category').value : '';
        if (cat) u.searchParams.set('category', cat);
        const src = $('filter-source') ? $('filter-source').value : '';
        if (src) u.searchParams.set('source', src);
        const th = $('filter-thematic') ? $('filter-thematic').value : '';
        if (th) u.searchParams.set('thematic_tags', th);
        const rg = $('filter-region') ? $('filter-region').value : '';
        if (rg) u.searchParams.set('country_tags', rg);
        const pr = $('filter-pair') ? $('filter-pair').value : '';
        if (pr) u.searchParams.set('pair', pr);
        const se = $('filter-sentiment') ? $('filter-sentiment').value : '';
        if (se) u.searchParams.set('sentiment', se);
        u.searchParams.set('limit', '200');

        let res;
        try { res = await fetch(u); }
        catch (e) { await new Promise(r => setTimeout(r, 600)); res = await fetch(u); }
        if (!res.ok) throw new Error('bad response');
        state.papers = await res.json();
        renderCards();
        setStatus('ONLINE', 'text-brand-up');
    } catch (e) {
        console.error(e);
        $('feed-list').innerHTML = '<div class="ho-note bad">API hors ligne : le service research-api (port 8001) ne répond pas.</div>';
        $('feed-count').textContent = '';
        setStatus('SYS_ERR', 'text-brand-down');
    } finally {
        $('feed-list').classList.remove('charge');
    }
}

async function runEmbeddingProp() {
    const btn = $('btn-analyze');
    if (btn) {
        btn.classList.add('busy');
        btn.textContent = 'Lecture…';
    }
    setStatus('LECTURE', 'text-brand-amber');
    try {
        await fetch(`${API}/analyze?days=30`, { method: 'POST' });
        await waitForIngestDone();
        await refreshAll(false);
    } catch (e) {
        console.error(e);
    } finally {
        if (btn) {
            btn.classList.remove('busy');
            btn.textContent = 'Noter';
        }
    }
}

// un rafraîchissement garde le fil à l'écran : seule la première charge montre un message
function skeleton() {
    const el = $('feed-list');
    if (state.papers.length) el.classList.add('charge');
    else el.innerHTML = '<div class="vide">Chargement des actualités…</div>';
}

function renderCards() {
    const list = currentList();
    const el = $('feed-list');
    $('feed-count').textContent = `${list.length} article${list.length > 1 ? 's' : ''}${state.papers.length >= 200 && !state.savedOnly ? ' (les 200 premiers)' : ''}`;
    if (!list.length) {
        el.innerHTML = `<div class="vide">${state.savedOnly ? 'Aucun article enregistré.' : 'Aucun article pour ces filtres. Élargissez la période ou synchronisez.'}</div>`;
        return;
    }
    el.innerHTML = state.viewMode === 'grid' ? `<div class="grille">${list.map(gridCard).join('')}</div>` : listHtml(list);
    showLoadedImages(el);
    el.querySelectorAll('[data-id]').forEach(x => x.addEventListener('click', () => selectPaper(x.dataset.id)));
}

function selectPaper(id) {
    state.selectedId = id;
    document.querySelectorAll('#feed-list [data-id]').forEach(c => c.classList.toggle('active', c.dataset.id === id));
    renderPreview(id);
}

/* Aperçu : ce que le moteur a lu, la correction (elle sert au prochain entraînement), les articles proches. */
function readingHtml(p) {
    const rd = p.news_read;
    if (!rd) return '';
    if (rd.status === 'dataset') return '<div class="section-label">Lecture du moteur</div><p class="ne-note">Mise à jour statistique : ni score ni ton.</p>';
    const row = (key, name, s) => `<li data-k="${key}"><span class="n">${esc(name)}</span>
        ${s.label === 'error' ? `<span class="err msg">${esc(s.error || 'lecture contradictoire')}</span><span class="err">erreur</span>`
            : `${ciBar(s.score, s.score, s.score, toneCls(s.label))}<span class="${toneCls(s.label)}" title="Sens, de −1 à +1${forceTxt(s)}">${signed(s.score)}${s.z != null ? ` <em class="fz">${signed(s.z, 1)}</em>` : ''}</span>`}
        <span class="fix">${[[-1, '\u25BC'], [0, '='], [1, '\u25B2']].map(([v, t]) => `<button data-v="${v}" title="Corriger : ${v > 0 ? 'hausse' : v < 0 ? 'baisse' : 'neutre'}">${t}</button>`).join('')}</span></li>`;
    const th = (rd.themes || []).map(t => `${themeFr(t.theme)} ${Math.round(t.p * 100)} %`).join(', ');
    return `<div class="section-label">Lecture du moteur <span class="ne-basis${rd.basis === 'texte' ? ' full' : ''}">${esc(basisOf(p))}</span></div>
        <div class="ne-read"><p class="ne-note">${esc(th)}${rd.pct != null ? ` · importance au-dessus de ${rd.pct} % des articles` : ''}</p>
            ${(rd.drivers || []).length ? `<ul class="ne-facts dv-read">${rd.drivers.map(x => `<li><span>${esc(drvName(x.d))}${x.z && x.z !== 'GLB' ? ` <em>${esc(x.z)}</em>` : ''} <em>${Math.round(100 * x.p)} %</em></span>
                <span class="${x.label === 'error' ? 'err' : ''}">${esc(drvWord(x))}${x.score != null ? ` <em>${signed(x.score)}</em>` : ''}</span></li>`).join('')}</ul>` : ''}
            <ul class="ne-rows">${Object.entries(rd.fx || {}).map(([c, s]) => row(c, c, s)).join('')}${row('risk', 'Risque', rd.risk || {})}</ul>
            <p class="ne-note" id="ne-fix-hint">Lecture fausse ? Cliquer sur le bon sens : la correction compte cinq fois plus au prochain entraînement.</p></div>
        <div class="section-label">Articles proches</div><ul class="ne-arts" id="ne-near"><li class="none">Recherche...</li></ul>`;
}

function bindReading(p) {
    const pv = $('feed-preview'), near = $('ne-near');
    pv.querySelectorAll('.ne-rows .fix button').forEach(b => b.addEventListener('click', async () => {
        const li = b.closest('li'), k = li.dataset.k, v = Number(b.dataset.v), hint = $('ne-fix-hint');
        try {
            const r = await fetch(`${API}/papers/${encodeURIComponent(p.id)}/label`, {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(k === 'risk' ? { risk: v } : { fx: { [k]: v } }),
            });
            if (!r.ok) throw new Error(`HTTP ${r.status}`);
            const out = await r.json();
            li.querySelectorAll('.fix button').forEach(x => x.classList.toggle('on', x === b));
            hint.textContent = `Correction enregistrée. ${out.labels} article(s) corrigé(s) attendent le prochain entraînement.`;
        } catch (e) { hint.textContent = `Correction non enregistrée : ${e.message}`; }
    }));
    if (!near) return;
    fetch(`${API}/papers/${encodeURIComponent(p.id)}/neighbours?k=6`).then(r => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`)))).then(d => {
        if (state.selectedId !== p.id) return;
        const xs = d.articles || [];
        near.innerHTML = xs.length ? xs.map(x => `<li><span title="proximité de sens">${Math.round(x.event * 100)} %</span><div>
            <a href="${esc(safeUrl(x.url) || '#')}" target="_blank" rel="noopener">${esc(x.title)}</a>
            <em>${esc(x.source)} · ${esc(fmtDateTime(x.published))} · ${x.before ? 'avant' : 'après'}${x.importance != null ? ` · importance ${Math.round(x.importance)}` : ''}</em></div></li>`).join('')
            : '<li class="none">Aucun article proche sur 14 jours.</li>';
    }).catch(e => { near.innerHTML = `<li class="none err">Recherche impossible : ${esc(e.message)}</li>`; });
}

function renderPreview(id) {
    const p = state.papers.find(x => x.id === id);
    if (!p) return;

    const t = textOf(p);
    const impVal = p.impact_score != null ? `${Number(p.impact_score).toFixed(0)} / 100` : '—';
    const interestTxt = p.interest_score ? `${p.interest_score} / 5` : '—';
    const pairs = (p.currency_pairs || []).map(fx => `<span class="pair-chip">${esc(fx)}</span>`).join(' ') || '—';
    const tags = [...(p.thematic_tags || []), ...(p.country_tags || []), ...(p.keywords || []).filter(k => !/vector[- ]?(scored|classified)/i.test(k))]
        .map(x => `<span class="ho-badge">${esc(x)}</span>`).join('');
    const isSaved = state.saved.has(p.id);
    const img = safeUrl(p.image_url);

    const det = p.sentiment_detail || {};
    const detStr = p.analysis_engine
        ? `${p.analysis_engine} (${p.analysis_tier || 'vec'})`
        : (Object.keys(det).length ? Object.entries(det).map(([k, v]) => `${k}: ${(v * 100).toFixed(0)}%`).join(', ') : '');

    const assetImpactsHtml = (!p.news_read && p.asset_impacts && p.asset_impacts.length)
        ? `<div class="section-label">Actifs touchés</div><div>${p.asset_impacts.map(a =>
            `<span class="quant-pill"><strong>${esc(a.asset)}</strong> ${esc(a.direction)} (${Number(a.conviction || 0).toFixed(2)}) ${esc(a.rationale || '')}</span>`
        ).join('')}</div>`
        : '';

    const qt = p.quant_taxonomy || {};
    const quantHtml = (qt.strategy_families && qt.strategy_families.length)
        ? `<div class="section-label">Familles quantitatives</div><div>${qt.strategy_families.map(f =>
            `<span class="quant-pill"><strong>${esc(f.family)}</strong> (${Number(f.score || 0).toFixed(2)})</span>`
        ).join('')}${(qt.quant_concepts || []).map(c => `<span class="quant-pill">${esc(c)}</span>`).join('')}</div>`
        : '';

    const timePart = /T00:00(:00)?/.test(String(p.published_date)) ? '' : fmtTime(p.published_date);
    const source = safeUrl(p.source_url);

    openReader('Article', `
        <p class="fiche-meta">${esc(p.source)} <span>${esc(categoryLabelOf(p))}</span> <span>${esc(fmtDate(p.published_date))}${timePart ? ` à ${esc(timePart)}` : ''}</span> <span class="ne-basis${p.news_read && p.news_read.basis === 'texte' ? ' full' : ''}">${esc(basisOf(p))}</span></p>
        <h2>${esc(p.title)}</h2>
        ${p.authors && p.authors !== p.source ? `<p class="fiche-auteur">${esc(p.authors)}</p>` : ''}
        <div class="actions-row">
            ${source ? `<a href="${esc(source)}" target="_blank" rel="noopener" class="ho-btn sm">Ouvrir l'article source</a>` : ''}
            <button id="pv-btn-save" class="ho-btn ghost sm" aria-pressed="${isSaved}">${isSaved ? 'Enregistré' : 'Enregistrer'}</button>
            <a href="${API}/papers/${encodeURIComponent(p.id)}/report?lang=fr" target="_blank" rel="noopener" class="ho-btn ghost sm">Compte rendu PDF</a>
            ${p.pdf_url ? `<a href="${API}/papers/${encodeURIComponent(p.id)}/download" target="_blank" rel="noopener" class="ho-btn ghost sm">PDF original</a>` : ''}
            <button id="pv-btn-analyze" class="ho-btn ghost sm">Relire</button>
        </div>
        ${img ? `<img class="fiche-image" src="${esc(img)}" alt="" referrerpolicy="no-referrer">` : ''}

        ${t.summary ? `<div class="section-label">Compte rendu</div><p>${esc(t.summary)}</p>` : ''}
        ${t.abstract ? `<div class="section-label">${t.summary ? 'Résumé d\'origine' : 'Résumé'}</div><p>${esc(t.abstract)}</p>` : ''}
        ${!t.summary && !t.abstract ? '<p class="muet">Le flux ne fournit que le titre. Ouvrez l\'article source pour le lire.</p>' : ''}

        <div class="kpi-row">
            <div class="kpi"><span class="label">Importance</span><span class="value">${esc(impVal)}</span></div>
            <div class="kpi"><span class="label">Intérêt trader</span><span class="value">${esc(interestTxt)}</span></div>
            <div class="kpi"><span class="label">Zones</span><span class="value">${esc(blocOf(p).split(' · ').join(', '))}</span></div>
            <div class="kpi"><span class="label">Paires</span><span class="value">${pairs}</span></div>
        </div>

        ${readingHtml(p)}
        ${assetImpactsHtml}
        ${quantHtml}

        ${tags ? `<div class="tags">${tags}</div>` : ''}
        ${detStr ? `<p class="ne-note">Moteur : ${esc(detStr)}</p>` : ''}

        <div class="thesis-section">
            <div class="section-label">Lier à une thèse macro du Hub</div>
            <div class="filter-row">
                <input type="text" id="pv-thesis-input" class="ho-input grow" aria-label="Thèse"
                    placeholder="Exemple : long USD, divergence Fed et BCE" value="${esc(p.thesis || '')}" />
                <button id="pv-thesis-btn" class="ho-btn sm">Enregistrer la thèse</button>
            </div>
            <div id="pv-thesis-hint" class="thesis-hint hidden">Thèse enregistrée sur cet article.</div>
        </div>
    `);
    showLoadedImages($('feed-preview'));
    bindReading(p);

    $('pv-btn-save').addEventListener('click', () => {
        if (state.saved.has(p.id)) state.saved.delete(p.id);
        else state.saved.add(p.id);
        persistSaved();
        renderCards();
        renderPreview(p.id);
    });

    const analyzeBtn = $('pv-btn-analyze');
    analyzeBtn.addEventListener('click', async () => {
        analyzeBtn.textContent = 'Lecture…';
        analyzeBtn.disabled = true;
        try {
            const updated = await (await fetch(`${API}/papers/${encodeURIComponent(p.id)}/analyze`, { method: 'POST' })).json();
            const idx = state.papers.findIndex(x => x.id === p.id);
            if (idx >= 0) state.papers[idx] = updated;
            renderCards();
            if (state.selectedId === p.id) renderPreview(p.id);
            loadStats();
        } catch (e) {
            analyzeBtn.textContent = 'Relire';
            analyzeBtn.disabled = false;
        }
    });

    $('pv-thesis-btn').addEventListener('click', async () => {
        const val = ($('pv-thesis-input').value || '').trim();
        try {
            const updated = await (await fetch(`${API}/papers/${encodeURIComponent(p.id)}/thesis`, {
                method: 'PATCH',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ thesis: val || null, thesis_tags: val ? [val] : [] }),
            })).json();
            const idx = state.papers.findIndex(x => x.id === p.id);
            if (idx >= 0) state.papers[idx] = updated;
            renderCards();
            renderPreview(p.id);
            $('pv-thesis-hint').classList.remove('hidden');
        } catch (e) {
            console.error(e);
        }
    });
}

function updateNewCount() {
    const el = $('new-count');
    if (!el) return;
    const n = state.papers.filter(isNew).length;
    if (n > 0) { el.textContent = `${n} NEW`; el.classList.remove('hidden'); }
    else el.classList.add('hidden');
}

function switchTab(tab) {
    state.tab = tab;
    closeReader();
    document.querySelectorAll('.tab').forEach(t => {
        t.classList.toggle('on', t.dataset.tab === tab);
        if (t.dataset.tab === tab) t.setAttribute('aria-current', 'page');
        else t.removeAttribute('aria-current');
    });
    $('signals').classList.toggle('hidden', tab !== 'feed');
    $('feed-section').classList.toggle('hidden', tab !== 'feed');
    $('quant-section').classList.toggle('hidden', tab !== 'quant');
    $('compare-section').classList.toggle('hidden', tab !== 'compare');
    if (tab === 'quant') setupQuantFilters().then(loadQuantPapers);
    if (tab === 'compare') loadCompare();
}

// remplis une seule fois : revenir sur l'onglet garde les choix
async function setupQuantFilters() {
    if (state.quantReady) return;
    let m;
    try {
        m = await (await fetch(`${API}/quant/meta`)).json();
        state.quantReady = true;
    } catch (e) {
        m = { categories: { 'q-fin.TR': 'Trading & Microstructure' }, assets: [], strategies: [] };
    }
    const fill = (id, opts, sel = '') => {
        $(id).innerHTML = opts.map(([v, l]) => `<option value="${esc(v)}"${v === sel ? ' selected' : ''}>${esc(l)}</option>`).join('');
    };
    fill('quant-cat', [['', 'Tout q-fin'], ...Object.entries(m.categories || {}).map(([k, v]) => [k, `${v} (${k})`])], state.quantCat);
    fill('quant-asset', [['', 'Tous les actifs'], ...(m.assets || []).map(a => [a, a.toUpperCase()])]);
    fill('quant-strategy', [['', 'Toutes les stratégies'], ...(m.strategies || []).map(x => [x, x])]);
}

async function loadQuantPapers() {
    const el = $('quant-list');
    if (state.quantPapers.length) el.classList.add('charge');
    else el.innerHTML = '<div class="vide">Recherche sur arXiv q-fin…</div>';
    try {
        const u = new URL(`${API}/quant/search`);
        const q = $('quant-search').value.trim();
        if (q) u.searchParams.set('q', q);
        const cat = $('quant-cat').value;
        if (cat) u.searchParams.append('cats', cat);
        const asset = $('quant-asset').value;
        if (asset) u.searchParams.append('assets', asset);
        const strat = $('quant-strategy').value;
        if (strat) u.searchParams.append('strategies', strat);
        u.searchParams.set('limit', '40');

        const res = await fetch(u);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        state.quantPapers = (await res.json()).papers || [];
        renderQuantCards();
    } catch (e) {
        state.quantPapers = [];
        $('quant-count').textContent = 'arXiv q-fin';
        el.innerHTML = '<div class="ho-note bad">La recherche arXiv q-fin n\'a pas répondu.</div>';
    } finally {
        el.classList.remove('charge');
    }
}

const quantChips = (p, n) => [...(p.assets || []), ...(p.strategies || []), ...(p.methods || [])].slice(0, n)
    .map(c => `<span class="pair-chip">${esc(c)}</span>`).join('');
const quantDate = (p) => (p.published ? fmtDate(String(p.published).slice(0, 10) + 'T00:00:00') : '');

function renderQuantCards() {
    const list = state.quantPapers || [];
    const el = $('quant-list');
    $('quant-count').textContent = `${list.length} papier${list.length > 1 ? 's' : ''} arXiv q-fin`;
    if (!list.length) {
        el.innerHTML = '<div class="vide">Aucun papier pour ces critères.</div>';
        return;
    }
    el.innerHTML = `<div class="papiers">${list.map(p => `
        <button type="button" class="papier" data-q="${esc(p.id)}">
            <span class="c-heure">${esc(quantDate(p))}</span>
            <span class="c-titre">${esc(p.title || '')}<span class="c-auteurs">${esc(p.authors || '')}</span></span>
            <span class="c-theme">${esc(p.primary_cat_label || p.primary_cat || 'arXiv')}</span>
            <span class="c-paires">${quantChips(p, 3)}</span>
        </button>`).join('')}</div>`;
    el.querySelectorAll('[data-q]').forEach(c => c.addEventListener('click', () => {
        const p = state.quantPapers.find(x => x.id === c.dataset.q);
        if (p) showQuant(p);
    }));
}

function showQuant(p) {
    const abs = safeUrl(p.abs_url), pdf = safeUrl(p.pdf_url);
    openReader('Papier arXiv', `
        <p class="fiche-meta">arXiv <span>${esc(p.primary_cat_label || p.primary_cat || '')}</span> <span>${esc(quantDate(p))}</span></p>
        <h2>${esc(p.title || '')}</h2>
        ${p.authors ? `<p class="fiche-auteur">${esc(p.authors)}</p>` : ''}
        <div class="actions-row">
            ${abs ? `<a href="${esc(abs)}" target="_blank" rel="noopener" class="ho-btn sm">Ouvrir sur arXiv</a>` : ''}
            ${pdf ? `<a href="${esc(pdf)}" target="_blank" rel="noopener" class="ho-btn ghost sm">PDF</a>` : ''}
        </div>
        <div class="section-label">Résumé</div><p>${esc(p.abstract || 'Pas de résumé.')}</p>
        <div class="tags">${quantChips(p, 20)}</div>
    `);
}

async function loadCompare() {
    const el = $('compare-results');
    const daysEl = $('compare-days');
    const zonesEl = $('compare-zones');
    if (!el) return;
    el.innerHTML = '<div class="vide">Chargement du comparateur…</div>';
    try {
        const days = daysEl ? daysEl.value : '30';
        const zones = zonesEl ? zonesEl.value : 'US,EU';
        const res = await fetch(`${API}/compare?days=${encodeURIComponent(days)}&zones=${encodeURIComponent(zones)}`);
        if (!res.ok) throw new Error('bad response');
        const data = await res.json();
        renderCompare(data);
    } catch (e) {
        console.error(e);
        el.innerHTML = '<div class="ho-note bad">Le comparateur n\'a pas répondu.</div>';
    }
}

function renderCompare(data) {
    const el = $('compare-results');
    if (!el) return;
    if (!data.sources || !data.sources.length) {
        el.innerHTML = '<div class="vide">Aucune donnée pour ces zones et cette période.</div>';
        return;
    }
    el.innerHTML = `<div class="comp">
        <div class="comp-ligne entete" aria-hidden="true"><span class="k-source">Source</span><span class="k-zone">Zone</span><span class="k-n">Articles</span><span class="k-lus">Analysés</span><span class="k-barre">Ton moyen</span><span class="k-solde">Solde</span><span class="k-fav">Favorables</span><span class="k-def">Défavorables</span><span class="k-neu">Neutres</span></div>
        ${data.sources.map(s => {
            // la barre part du neutre : à droite si le ton moyen est positif, à gauche s'il est négatif
            const ton = Math.max(-1, Math.min(1, Number(s.avg_sentiment) || 0));
            const cls = s.net_score > 0.03 ? 'up' : s.net_score < -0.03 ? 'down' : '';
            return `<div class="comp-ligne">
                <span class="k-source">${esc(s.source)}<em>${esc(s.institution)}</em></span>
                <span class="k-zone">${esc(s.zone)}</span>
                <span class="k-n" data-l="articles">${s.count}</span>
                <span class="k-lus" data-l="analysés">${s.analyzed}</span>
                <span class="k-barre"><span class="jauge ${ton > 0 ? 'up' : ton < 0 ? 'down' : ''}" title="Ton moyen ${signed(ton)}"><i style="left:${(ton < 0 ? 50 + ton * 50 : 50).toFixed(1)}%;width:${(Math.abs(ton) * 50).toFixed(1)}%"></i></span></span>
                <span class="k-solde ${cls}" data-l="solde">${signed(s.net_score)}</span>
                <span class="k-fav" data-l="favorables">${s.positive}</span>
                <span class="k-def" data-l="défavorables">${s.negative}</span>
                <span class="k-neu" data-l="neutres">${s.neutral}</span>
            </div>`;
        }).join('')}
    </div>`;
}

const AUTO_INTERVAL_MS = 30 * 60 * 1000;

function startAutoLoop() {
    if (state.autoTimer) clearInterval(state.autoTimer);
    state.autoTimer = setInterval(() => { syncAndRefresh(); }, AUTO_INTERVAL_MS);
    $('btn-auto').setAttribute('aria-pressed', 'true');
    $('btn-auto').textContent = 'Auto : 30 min';
}

function toggleAuto() {
    if (state.autoTimer) {
        clearInterval(state.autoTimer);
        state.autoTimer = null;
        $('btn-auto').setAttribute('aria-pressed', 'false');
        $('btn-auto').textContent = 'Auto : coupé';
    } else {
        startAutoLoop();
    }
}

function startIngestWatcher() {
    if (state.statusPollTimer) clearInterval(state.statusPollTimer);
    state.statusPollTimer = setInterval(async () => {
        if (state.syncing) return;
        try {
            const res = await fetch(`${API}/ingest/status`);
            if (!res.ok) return;
            const st = await res.json();
            const finished = st.last && st.last.finished_at;
            if (finished && state.lastIngestFinished && finished !== state.lastIngestFinished && !st.running) {
                state.lastIngestFinished = finished;
                await refreshAll(false);
            } else if (finished && !state.lastIngestFinished) {
                state.lastIngestFinished = finished;
            }
        } catch (e) { /* silent */ }
    }, 30000);
}

function exportCsv() {
    const list = currentList();
    if (!list.length) return;
    const head = ['date', 'time', 'source', 'region', 'sentiment', 'score', 'impact', 'title', 'authors', 'url'];
    const cell = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`;
    const rows = list.map(p => [
        p.published_date ? p.published_date.slice(0, 10) : '',
        fmtTime(p.published_date),
        p.source,
        blocOf(p),
        p.sentiment_label || '',
        p.sentiment_score ?? '',
        p.impact_score ?? '',
        p.title,
        p.authors || '',
        p.source_url || p.pdf_url || '',
    ].map(cell).join(','));
    const blob = new Blob([head.join(',') + '\n' + rows.join('\n')], { type: 'text/csv' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `macro-survey-${new Date().toISOString().slice(0, 10)}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
}

function currentList() {
    let list = state.papers || [];
    if (state.savedOnly) list = list.filter(p => state.saved.has(p.id));
    const k = state.sort;
    const dateOf = (p) => {
        const dt = parseLocalDate(p.published_date);
        return dt ? dt.getTime() : 0;
    };
    const val = (p) => k === 'sentiment_abs' ? Math.abs(p.sentiment_score ?? 0)
        : k === 'sentiment_score' ? (p.sentiment_score ?? -2)
        : k === 'impact_score' ? (p.impact_score ?? 0)
        : k === 'interest_score' ? (p.interest_score ?? 0)
        : k === 'published_date' ? dateOf(p)
        : (p[k] || '').toString().toLowerCase();
    const asc = (k === 'source' || k === 'title');
    return [...list].sort((a, b) => {
        const x = val(a), y = val(b);
        if (x !== y) return (x < y ? -1 : 1) * (asc ? 1 : -1);
        return dateOf(b) - dateOf(a);
    });
}

async function loadCatalog() {
    try {
        state.catalog = await (await fetch(`${API}/sources`)).json();
    } catch (e) { /* catalog optional */ }
}

document.addEventListener('DOMContentLoaded', () => {
    buildFilters();
    wireEvents();
    startClock();
    loadCatalog();
    startAutoLoop();
    startIngestWatcher();
    refreshAll();
});
