const API = 'http://localhost:8001/api';

const FILTERS = {
    horizon: {
        opts: [['7', '7D'], ['14', '14D'], ['30', '30D'], ['90', '90D'], ['365', '1Y'], ['', 'ALL']],
        def: '30',
    },
    category: {
        opts: [
            ['', 'ALL TYPES'],
            ['central_bank', 'CENTRAL BANKS'],
            ['commercial_bank', 'COMMERCIAL BANKS'],
            ['fund', 'FUNDS'],
            ['multilateral', 'MULTILATERAL'],
            ['academic', 'ACADEMIC'],
            ['macro_news', 'MACRO NEWS'],
        ],
        def: '',
    },
    source: {
        opts: [
            ['', 'ALL SRC'],
            ['Fed', 'FED'],
            ['ECB', 'ECB'],
            ['Bank of England', 'BOE'],
            ['Bank of Japan', 'BOJ'],
            ['Bank of Canada', 'BOC'],
            ['SNB', 'SNB'],
            ['Riksbank', 'RIKSBANK'],
            ['RBI', 'RBI'],
            ['BIS', 'BIS'],
            ['BEA', 'BEA'],
            ['Eurostat', 'EUROSTAT'],
            ['ING', 'ING THINK'],
            ['Wells Fargo', 'WELLS FARGO'],
            ['Goldman Sachs', 'GOLDMAN SACHS'],
            ['J.P. Morgan', 'J.P. MORGAN'],
            ['HSBC', 'HSBC'],
            ['Danske Bank', 'DANSKE BANK'],
            ['Man Institute', 'MAN GROUP'],
            ['Robeco', 'ROBECO'],
            ['Amundi', 'AMUNDI'],
            ['NBER', 'NBER'],
            ['NEP', 'RePEc/NEP'],
            ['PIIE', 'PIIE'],
            ['Bruegel', 'BRUEGEL'],
            ['SSRN', 'SSRN'],
            ['CNBC', 'CNBC'],
            ['WSJ', 'WSJ'],
            ['FT', 'FT'],
            ['Financial Times', 'FINANCIAL TIMES'],
            ['MarketWatch', 'MARKETWATCH'],
            ['Seeking Alpha', 'SEEKING ALPHA'],
            ['Investing', 'INVESTING.COM'],
            ['FXStreet', 'FXSTREET'],
            ['ForexLive', 'FOREXLIVE'],
            ['Calculated Risk', 'CALCULATED RISK'],
        ],
        def: '',
    },
    thematic: {
        opts: [
            ['', 'ALL THEMES'],
            ['Monetary Policy', 'Monetary'],
            ['Inflation', 'Inflation'],
            ['Financial Stability', 'Fin. Stability'],
            ['Liquidity', 'Liquidity'],
            ['Labor Market', 'Labor'],
            ['Fiscal Policy', 'Fiscal'],
            ['Digital Currency', 'Digital FX'],
            ['Macro-Finance', 'Macro-Fin'],
        ],
        def: '',
    },
    region: {
        opts: [
            ['', 'ALL REGIONS'],
            ['US', 'USD'],
            ['EU', 'EUR'],
            ['UK', 'GBP'],
            ['Japan', 'JPY'],
            ['China', 'CNY'],
            ['Switzerland', 'CHF'],
            ['Sweden', 'SEK'],
            ['India', 'INR'],
            ['Global', 'GLOBAL'],
        ],
        def: '',
    },
    pair: {
        opts: [
            ['', 'ALL PAIRS'],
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
            ['', 'TON DU RISQUE'],
            ['positive', 'FAVORABLE'],
            ['neutral', 'NEUTRE'],
            ['negative', 'DÉFAVORABLE'],
            ['error', 'ERREUR'],
        ],
        def: '',
    },
};

const SORT_OPTIONS = [
    ['published_date', 'Date'],
    ['interest_score', 'Interest'],
    ['impact_score', 'Importance'],
    ['sentiment_score', 'Ton du risque'],
    ['sentiment_abs', 'Conviction'],
    ['source', 'Source A-Z'],
    ['title', 'Title A-Z'],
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
    viewMode: 'grid',
    quantMeta: null,
    quantPapers: [],
    quantCat: 'q-fin.TR',
    quantAsset: '',
    quantStrategy: '',
    quantSort: 'submittedDate',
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
    if (!dt) return d ? String(d).slice(0, 10) : 'Unknown';
    return dt.toLocaleDateString('en-US', { year: 'numeric', month: 'short', day: 'numeric' });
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
    const t = `${drvName(x.d)}${zone} : ${drvWord(x)}${x.score != null ? ` (${signed(x.score)})` : ''} · probabilité ${Math.round(100 * x.p)} %`;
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

function articleCard(p) {
    const { title, published_date, source } = p;
    const cat = categoryLabelOf(p);
    const displayDate = fmtDateTime(published_date);
    const summary = p.summary || p.abstract || '';
    const lbl = p.sentiment_label;
    const dotCls = lbl === 'positive' ? 'pos' : lbl === 'negative' ? 'neg' : 'neu';

    const cover = safeUrl(p.image_url);
    const coverHtml = cover
        ? `<div class="table-cover" style="background-image:url('${esc(cover)}')"></div>`
        : `<div class="table-cover table-cover-empty ${dotCls}" data-symbol="${dotCls === 'pos' ? '+' : dotCls === 'neg' ? '-' : 'o'}"></div>`;

    const savedTag = state.saved.has(p.id) ? '[SAVED] ' : '';

    return `
        <div class="table-card" data-id="${esc(p.id)}" data-src="${esc(p.source_url || p.pdf_url || '')}">
            ${coverHtml}
            <div class="table-body">
                <div class="table-head">
                    <span class="table-cat"><span class="dot ${dotCls}"></span>${esc(cat)}</span>
                    <span class="table-src">${esc(savedTag)}${esc(source || 'Source')}</span>
                </div>
                <div class="table-title">${esc(title || '')}</div>
                ${summary ? `<div class="table-summary">${esc(summary)}</div>` : ''}
                <div class="table-meta">
                    <span class="table-date">${esc(displayDate)}</span>
                    ${impactChip(p)}
                    ${sentimentChip(p)}
                </div>
                <div class="table-pairs">${pairsHtml(p)}</div>
            </div>
            <div class="table-sentiment-bar ${dotCls}"></div>
        </div>
    `;
}

function listCard(p) {
    const { title, published_date, source } = p;
    const cat = categoryLabelOf(p);
    const displayDate = fmtDateTime(published_date);
    const desc = p.summary || p.abstract || '';
    const activeCls = p.id === state.selectedId ? ' active' : '';
    const lbl = p.sentiment_label;
    const dotCls = lbl === 'positive' ? 'pos' : lbl === 'negative' ? 'neg' : 'neu';
    const pairs = (p.currency_pairs || []).slice(0, 3).map(fx => `<span class="pair-chip">${esc(fx)}</span>`).join('');
    const thesisBadge = p.thesis ? `<span class="pill pos-pill" title="These liee">${esc(p.thesis)}</span>` : '';
    const savedTag = state.saved.has(p.id) ? '[SAVED] ' : '';

    return `
        <div class="card${activeCls}" data-id="${esc(p.id)}">
            <div class="card-header">
                <span class="cat"><span class="dot ${dotCls}"></span>${esc(cat)}</span>
                <span class="lang">${esc(savedTag)}${esc(source || 'Source')}</span>
            </div>
            <div class="card-title">${esc(title || '')}</div>
            ${desc ? `<div class="card-desc">${esc(desc)}</div>` : ''}
            <div class="card-meta">
                <span>${esc(displayDate)}</span>
                ${impactChip(p)}
                ${sentimentChip(p)}
                ${pairs}
                ${thesisBadge}
            </div>
        </div>
    `;
}

function buildFilters() {
    for (const [key, cfg] of Object.entries(FILTERS)) {
        const el = $(`filter-${key}`);
        if (el) {
            el.innerHTML = cfg.opts
                .map(([v, l]) => `<option value="${v}"${v === cfg.def ? ' selected' : ''}>${l}</option>`)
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

function wireEvents() {
    let t;
    const debounced = () => {
        clearTimeout(t);
        t = setTimeout(() => {
            if (state.tab === 'quant') loadQuantPapers();
            else loadPapers();
        }, 250);
    };

    if ($('filter-search')) $('filter-search').addEventListener('input', debounced);

    ['horizon', 'category', 'source', 'thematic', 'region', 'pair', 'sentiment'].forEach(k => {
        const el = $(`filter-${k}`);
        if (el) {
            el.addEventListener('change', () => {
                if (state.tab === 'quant') loadQuantPapers();
                else {
                    loadPapers();
                    if (k === 'horizon') {
                        loadBoard();
                        loadMarketSentiment();
                    }
                }
            });
        }
    });

    if ($('filter-author')) $('filter-author').addEventListener('input', debounced);
    if ($('filter-doi')) $('filter-doi').addEventListener('input', debounced);
    if ($('filter-domain')) $('filter-domain').addEventListener('input', debounced);
    if ($('filter-date-from')) $('filter-date-from').addEventListener('change', debounced);
    if ($('filter-date-to')) $('filter-date-to').addEventListener('change', debounced);

    if ($('btn-refresh')) $('btn-refresh').addEventListener('click', () => syncAndRefresh());
    if ($('btn-analyze')) $('btn-analyze').addEventListener('click', runEmbeddingProp);
    if ($('btn-auto')) $('btn-auto').addEventListener('click', toggleAuto);
    if ($('btn-compare-run')) $('btn-compare-run').addEventListener('click', loadCompare);
    if ($('btn-reader-close')) $('btn-reader-close').addEventListener('click', () => {
        $('reader-modal').classList.add('hidden');
        $('reader-iframe').src = '';
    });
    if ($('reader-backdrop')) $('reader-backdrop').addEventListener('click', () => {
        $('reader-modal').classList.add('hidden');
        $('reader-iframe').src = '';
    });

    if ($('btn-view-toggle')) {
        $('btn-view-toggle').addEventListener('click', () => {
            state.viewMode = state.viewMode === 'grid' ? 'preview' : 'grid';
            $('btn-view-toggle').textContent = state.viewMode === 'grid' ? 'GRID' : 'LISTE';
            renderCards();
        });
    }

    document.querySelectorAll('.tab').forEach(tabEl => {
        tabEl.addEventListener('click', (e) => {
            e.preventDefault();
            switchTab(tabEl.dataset.tab);
        });
    });

    if ($('sort-select')) {
        $('sort-select').addEventListener('change', (e) => {
            state.sort = e.target.value;
            if (state.tab === 'quant') loadQuantPapers();
            else renderCards();
        });
    }

    if ($('btn-export')) $('btn-export').addEventListener('click', exportCsv);

    if ($('btn-saved')) {
        $('btn-saved').addEventListener('click', () => {
            state.savedOnly = !state.savedOnly;
            $('btn-saved').textContent = 'SAVED';
            $('btn-saved').classList.toggle('primary', state.savedOnly);
            renderCards();
        });
    }

    if ($('btn-close-preview')) {
        $('btn-close-preview').addEventListener('click', () => {
            state.selectedId = null;
            document.querySelectorAll('#feed-list .card').forEach(c => c.classList.remove('active'));
            const pv = $('feed-preview');
            if (pv) pv.innerHTML = `<div class="small" style="padding: 24px 0;">Sélectionnez un article dans la liste à gauche pour afficher son aperçu complet.</div>`;
        });
    }

    document.addEventListener('keydown', (e) => {
        const typing = ['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement.tagName);
        if (e.key === '/' && !typing && $('filter-search')) {
            e.preventDefault();
            $('filter-search').focus();
        } else if (e.key === 'Escape') {
            document.activeElement.blur();
            $('reader-modal').classList.add('hidden');
            $('reader-iframe').src = '';
        } else if (e.key === 'r' && !typing) {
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
        btn.textContent = 'SYNCING...';
    }
    try {
        await fetch(`${API}/ingest?analyze=true`, { method: 'POST' }).catch(() => {});
        await waitForIngestDone();
        await refreshAll(false);
    } finally {
        state.syncing = false;
        if (btn) {
            btn.classList.remove('busy');
            btn.textContent = 'SYNC';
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
        <div class="ne-zones">${b.zones.map(z => `
            <button class="ne-zone${zoneOpen === z.zone ? ' on' : ''}" data-z="${esc(z.zone)}">
                <span class="k"><b>${esc(z.zone)}</b><em>${z.n}</em></span>
                <span class="v ${ZONE_CLS[z.label] || ''}">${signed(z.net)}</span>
                ${ciBar(z.net, z.lo, z.hi, ZONE_CLS[z.label] || '')}
                <span class="s">${ciTxt(z)}</span>
                <span class="s">${esc(SIGN_FR[z.label] || z.label)}${(z.coverage || {}).erreurs ? ` · <span class="err">${z.coverage.erreurs} err</span>` : ''}</span>
            </button>`).join('')}</div>
        <div class="ne-foot"><b>Sens des devises dans les news, 48 h</b><span>${b.events} actualités</span>
            <span>${pc(b.read)} lues sur le texte entier</span>
            <span class="${b.errors ? 'err' : ''}">${b.errors} en erreur, hors calcul</span><span>intervalle de confiance à 95 %</span></div>
        <div id="ne-zone-detail"></div>`;
    const open = () => {
        const z = b.zones.find(x => x.zone === zoneOpen), el = $('ne-zone-detail');
        strip.querySelectorAll('.ne-zone').forEach(x => x.classList.toggle('on', x.dataset.z === zoneOpen));
        el.innerHTML = z ? zoneDetail(z, b) : '';
        const f = el.querySelector('[data-region]');
        if (f) f.addEventListener('click', () => {
            const sel = $('filter-region');
            if (!sel) return;
            sel.value = sel.value === f.dataset.region ? '' : f.dataset.region;
            loadPapers();
        });
    };
    strip.querySelectorAll('.ne-zone').forEach(btn => btn.addEventListener('click', () => {
        zoneOpen = zoneOpen === btn.dataset.z ? null : btn.dataset.z;
        open();
    }));
    open();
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
            <button class="f-btn" data-region="${esc(REGION_OF[z.zone] || '')}">Filtrer le flux</button></div>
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
        <div class="ne-zones dv-grid">${b.drivers.map(r => {
            const n = r.net || {}, cls = ZONE_CLS[n.label] || '';
            return `<button class="ne-zone${drvOpen === r.driver ? ' on' : ''}" data-d="${esc(r.driver)}">
                <span class="k"><b>${esc(r.name)}</b><em>${r.n}</em></span>
                <span class="s">chaleur <b class="${r.heat_z != null && r.heat_z >= 2 ? 'hot' : ''}">${heatTxt(r.heat_z)}</b> · ${r.share} % du flux</span>
                ${r.direction_read ? `<span class="v ${cls}">${n.net != null ? signed(n.net) : 'n/d'}</span>${ciBar(n.net, n.lo, n.hi, cls)}
                    <span class="s">${n.sign ? esc(n.net > 0 ? r.plus : r.minus) : esc(SIGN_FR[n.label] || n.label || 'n/d')}</span>`
                    : '<span class="s none">sens non mesuré</span>'}
            </button>`;
        }).join('')}</div>
        <div class="ne-foot"><b>Moteurs de l'actualité, ${b.hours} h</b><span>${b.events} actualités</span>
            <span>chaleur = part du flux contre ses ${b.history_days} jours passés</span><span>modèle ${esc(b.model)}</span></div>
        <div id="dv-detail"></div>`;
    const open = () => {
        const r = b.drivers.find(x => x.driver === drvOpen), d = $('dv-detail');
        el.querySelectorAll('.ne-zone').forEach(x => x.classList.toggle('on', x.dataset.d === drvOpen));
        d.innerHTML = r ? driverDetail(r, b) : '';
    };
    el.querySelectorAll('.ne-zone').forEach(btn => btn.addEventListener('click', () => {
        drvOpen = drvOpen === btn.dataset.d ? null : btn.dataset.d;
        open();
    }));
    open();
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
        const gridEl = $('grid-view');
        if (gridEl) gridEl.innerHTML = `<div class="small" style="grid-column: 1 / -1; text-align:center; padding: 40px 0;">[ERR] API hors-ligne. Vérifiez que le backend tourne sur :8001 (./start.sh).</div>`;
        const listEl = $('feed-list');
        if (listEl) listEl.innerHTML = `<div class="small" style="padding:16px;">[ERR] API hors-ligne.</div>`;
        showEmpty('[ERR] API offline. Backend must run on :8001 (./start.sh).', true);
        if ($('results-count')) $('results-count').textContent = 'ERR_CONN';
        setStatus('SYS_ERR', 'text-brand-down');
    }
}

async function runEmbeddingProp() {
    const btn = $('btn-analyze');
    if (btn) {
        btn.classList.add('busy');
        btn.textContent = 'LECTURE...';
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
            btn.textContent = 'NOTER';
        }
    }
}

function skeleton() {
    const emptyEl = $('empty-state');
    if (emptyEl) emptyEl.classList.add('hidden');
    const gridEl = $('grid-view');
    if (gridEl) {
        gridEl.innerHTML = `<div class="small" style="grid-column: 1 / -1; text-align:center; padding: 40px 0;">Chargement des flux macro…</div>`;
    }
    const listEl = $('feed-list');
    if (listEl) {
        listEl.innerHTML = `<div class="small" style="padding:12px;">Chargement des flux macro…</div>`;
    }
    if ($('results-count')) $('results-count').textContent = 'querying…';
}

function showEmpty(msg, isErr) {
    const el = $('empty-state');
    if (!el) return;
    el.textContent = msg;
    el.className = `text-xs p-10 text-center ${isErr ? 'text-brand-down' : 'text-brand-textMuted'}`;
    el.classList.remove('hidden');
}

function renderCards() {
    const list = currentList();
    const gridEl = $('grid-view');
    const listEl = $('feed-list');
    const previewEl = $('feed-preview');

    if (gridEl) gridEl.classList.add('hidden');
    const previewView = $('preview-view');
    if (previewView) previewView.classList.add('hidden');

    if (!list.length) {
        if (gridEl) {
            gridEl.classList.remove('hidden');
            gridEl.innerHTML = `<div class="small" style="grid-column: 1 / -1; text-align:center; padding: 40px 0;">${
                state.savedOnly
                    ? 'Aucun article sauvegardé.'
                    : 'Aucun article trouvé pour ces filtres. Élargissez la période (ALL / 90D) ou cliquez sur SYNC.'
            }</div>`;
        }
        if (listEl) {
            listEl.parentElement.classList.remove('hidden');
            listEl.innerHTML = `<div class="small" style="padding:16px;">Aucun article trouvé.</div>`;
        }
        if (previewEl) previewEl.innerHTML = `<div class="small" style="padding: 24px 0;">Aucun article sélectionné.</div>`;
        return;
    }

    if (!state.selectedId || !list.find(p => p.id === state.selectedId)) {
        state.selectedId = list[0].id;
    }

    if (state.viewMode === 'grid') {
        gridEl.classList.remove('hidden');
        gridEl.innerHTML = list.map(articleCard).join('');
        gridEl.querySelectorAll('.table-card').forEach(card => {
            card.addEventListener('click', () => {
                const id = card.dataset.id;
                const p = state.papers.find(x => x.id === id);
                if (p) openReader(p);
            });
        });
    } else {
        previewView.classList.remove('hidden');
        listEl.innerHTML = list.map(listCard).join('');
        listEl.querySelectorAll('.card').forEach(card => {
            card.addEventListener('click', () => selectPaper(card.dataset.id));
        });
        renderPreview(state.selectedId);
    }

    updateNewCount();
}

function selectPaper(id) {
    state.selectedId = id;
    document.querySelectorAll('#feed-list .card').forEach(c => {
        c.classList.toggle('active', c.dataset.id === id);
    });
    renderPreview(id);
}

/* Aperçu : ce que le moteur a lu, la correction (elle sert au prochain entraînement), les articles proches. */
function readingHtml(p) {
    const rd = p.news_read;
    if (!rd) return '';
    if (rd.status === 'dataset') return '<div class="section-label">LECTURE DU MOTEUR</div><p class="ne-note">Mise à jour statistique : ni score ni ton.</p>';
    const row = (key, name, s) => `<li data-k="${key}"><span class="n">${esc(name)}</span>
        ${s.label === 'error' ? `<span class="err msg">${esc(s.error || 'lecture contradictoire')}</span><span class="err">erreur</span>`
            : `${ciBar(s.score, s.score, s.score, toneCls(s.label))}<span class="${toneCls(s.label)}" title="Sens, de −1 à +1${forceTxt(s)}">${signed(s.score)}${s.z != null ? ` <em class="fz">${signed(s.z, 1)}</em>` : ''}</span>`}
        <span class="fix">${[[-1, '\u25BC'], [0, '='], [1, '\u25B2']].map(([v, t]) => `<button data-v="${v}" title="Corriger : ${v > 0 ? 'hausse' : v < 0 ? 'baisse' : 'neutre'}">${t}</button>`).join('')}</span></li>`;
    const th = (rd.themes || []).map(t => `${themeFr(t.theme)} ${Math.round(t.p * 100)} %`).join(' · ');
    return `<div class="section-label">LECTURE DU MOTEUR <span class="ne-basis${rd.basis === 'texte' ? ' full' : ''}">${esc(basisOf(p))}</span></div>
        <div class="ne-read"><p class="ne-note">${esc(th)}${rd.pct != null ? ` · importance au-dessus de ${rd.pct} % des articles` : ''}</p>
            ${(rd.drivers || []).length ? `<ul class="ne-facts dv-read">${rd.drivers.map(x => `<li><span>${esc(drvName(x.d))}${x.z && x.z !== 'GLB' ? ` <em>${esc(x.z)}</em>` : ''} <em>${Math.round(100 * x.p)} %</em></span>
                <span class="${x.label === 'error' ? 'err' : ''}">${esc(drvWord(x))}${x.score != null ? ` <em>${signed(x.score)}</em>` : ''}</span></li>`).join('')}</ul>` : ''}
            <ul class="ne-rows">${Object.entries(rd.fx || {}).map(([c, s]) => row(c, c, s)).join('')}${row('risk', 'Risque', rd.risk || {})}</ul>
            <p class="ne-note" id="ne-fix-hint">Lecture fausse ? Cliquer sur le bon sens : la correction compte cinq fois plus au prochain entraînement.</p></div>
        <div class="section-label">ARTICLES PROCHES</div><ul class="ne-arts" id="ne-near"><li class="none">Recherche...</li></ul>`;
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
    const pv = $('feed-preview');
    if (!p || !pv) return;

    const lang = 'fr';
    const L = {
        fr: {
            date: 'Publié le',
            author: 'Auteurs',
            impact: 'Importance',
            interest: 'Intérêt Trader',
            area: 'Zones / Devises',
            pairs: 'Paires FX',
            summary: 'Compte rendu & Synthèse',
            abstract: 'Résumé / Abstract original',
            keywords: 'Mots-clés & Thématiques',
            openArticle: 'Ouvrir l’article source',
            openReport: 'Compte-rendu PDF',
            openPdf: 'PDF Original',
            save: 'Sauvegarder',
            saved: 'Sauvegardé',
            analyze: 'Relire',
            thesisTitle: 'LIER À UNE THÈSE MACRO DU HUB',
            thesisPlaceholder: 'Ex: Long USD / Divergence Fed-BCE, Short JPY…',
            thesisSave: 'Enregistrer la thèse',
            thesisSaved: 'Thèse enregistrée sur cet article',
        },
    }[lang];

    const lbl = p.sentiment_label;
    const dotCls = lbl === 'positive' ? 'pos' : lbl === 'negative' ? 'neg' : 'neu';
    const sentBadge = `<span class="ne-basis${p.news_read && p.news_read.basis === 'texte' ? ' full' : ''}">${esc(basisOf(p))}</span>`;

    const impVal = p.impact_score != null ? `${Number(p.impact_score).toFixed(0)} / 100` : '-';
    const iv = p.interest_score || 0;
    const interestTxt = iv ? `${iv} / 5` : '-';
    const pairs = (p.currency_pairs || []).map(fx => `<span class="pair-chip">${esc(fx)}</span>`).join(' ') || '-';
    const tags = [...(p.thematic_tags || []), ...(p.country_tags || []), ...(p.keywords || [])]
        .map(t => `<span class="tag">${esc(t)}</span>`).join('');
    const isSaved = state.saved.has(p.id);

    const det = p.sentiment_detail || {};
    const detStr = p.analysis_engine
        ? `${p.analysis_engine} (${p.analysis_tier || 'vec'})`
        : (Object.keys(det).length ? Object.entries(det).map(([k, v]) => `${k}: ${(v * 100).toFixed(0)}%`).join(' · ') : '');

    const assetImpactsHtml = (!p.news_read && p.asset_impacts && p.asset_impacts.length)
        ? `<div class="section-label">ACTIFS IMPACTÉS</div><div>${p.asset_impacts.map(a =>
            `<span class="quant-pill"><strong>${esc(a.asset)}</strong> · ${esc(a.direction)} (${Number(a.conviction || 0).toFixed(2)}) — ${esc(a.rationale || '')}</span>`
        ).join('')}</div>`
        : '';

    const qt = p.quant_taxonomy || {};
    const quantHtml = (qt.strategy_families && qt.strategy_families.length)
        ? `<div class="section-label">TAXONOMIE QUANTITATIVE</div><div>${qt.strategy_families.map(f =>
            `<span class="quant-pill"><strong>${esc(f.family)}</strong> (${Number(f.score || 0).toFixed(2)})</span>`
        ).join('')}${(qt.quant_concepts || []).map(c => `<span class="quant-pill">${esc(c)}</span>`).join('')}</div>`
        : '';

    const timePart = fmtTime(p.published_date);

    pv.innerHTML = `
        <div class="source-bar">
            <span class="source">${esc(p.source)} · ${esc(categoryLabelOf(p))}</span>
            <span class="date">${esc(fmtDate(p.published_date))}${timePart ? ` ${esc(timePart)}` : ''}</span>
            ${sentBadge}
        </div>
        <h2>${esc(p.title)}</h2>
        <div class="meta-line">
            <div class="author">${L.author} : <strong>${esc(p.authors || p.source || 'Unknown')}</strong></div>
        </div>
        <div class="kpi-row">
            <div class="kpi"><span class="label">${L.impact}</span><span class="value">${esc(impVal)}</span></div>
            <div class="kpi"><span class="label">${L.interest}</span><span class="value">${esc(interestTxt)}</span></div>
            <div class="kpi"><span class="label">${L.area}</span><span class="value">${esc(blocOf(p))}</span></div>
            <div class="kpi"><span class="label">${L.pairs}</span><span class="value">${pairs}</span></div>
            ${detStr ? `<div class="kpi"><span class="label">Moteur</span><span class="value">${esc(detStr)}</span></div>` : ''}
        </div>
        <div class="actions-row">
            <button id="pv-btn-save" class="f-btn ${isSaved ? 'primary' : ''}">${isSaved ? L.saved : L.save}</button>
            ${safeUrl(p.source_url) ? `<a href="${esc(safeUrl(p.source_url))}" target="_blank" rel="noopener" class="f-btn primary">${L.openArticle}</a>` : ''}
            <a href="${API}/papers/${encodeURIComponent(p.id)}/report?lang=${lang}" target="_blank" rel="noopener" class="f-btn">${L.openReport}</a>
            ${p.pdf_url ? `<a href="${API}/papers/${encodeURIComponent(p.id)}/download" target="_blank" rel="noopener" class="f-btn">${L.openPdf}</a>` : ''}
            <button id="pv-btn-analyze" class="f-btn">${L.analyze}</button>
        </div>

        ${readingHtml(p)}
        ${assetImpactsHtml}
        ${quantHtml}

        ${p.summary ? `
            <div class="section-label">${L.summary}</div>
            <p>${esc(p.summary)}</p>
        ` : ''}

        ${p.abstract && p.abstract !== p.summary ? `
            <div class="section-label">${L.abstract}</div>
            <p>${esc(p.abstract)}</p>
        ` : ''}

        ${!p.summary && !p.abstract ? `<p class="small">Aucun résumé texte fourni par le flux RSS. Cliquez sur "${L.openArticle}" ou "${L.analyze}" pour extraire le contenu.</p>` : ''}

        ${tags ? `<div class="tags">${tags}</div>` : ''}

        <div class="thesis-section">
            <div class="section-label">${L.thesisTitle}</div>
            <div style="display:flex; gap:8px; align-items:center; flex-wrap:wrap;">
                <input type="text" id="pv-thesis-input" class="thesis-input" style="margin-bottom:0;"
                    placeholder="${esc(L.thesisPlaceholder)}" value="${esc(p.thesis || '')}" />
                <button id="pv-thesis-btn" class="thesis-btn">${L.thesisSave}</button>
            </div>
            <div id="pv-thesis-hint" class="thesis-hint hidden">${L.thesisSaved}</div>
        </div>
    `;

    bindReading(p);

    const saveBtn = document.getElementById('pv-btn-save');
    if (saveBtn) {
        saveBtn.addEventListener('click', () => {
            if (state.saved.has(p.id)) state.saved.delete(p.id);
            else state.saved.add(p.id);
            persistSaved();
            renderCards();
        });
    }

    const analyzeBtn = document.getElementById('pv-btn-analyze');
    if (analyzeBtn) {
        analyzeBtn.addEventListener('click', async () => {
            analyzeBtn.textContent = 'Lecture...';
            analyzeBtn.disabled = true;
            try {
                const updated = await (await fetch(`${API}/papers/${encodeURIComponent(p.id)}/analyze`, { method: 'POST' })).json();
                const idx = state.papers.findIndex(x => x.id === p.id);
                if (idx >= 0) state.papers[idx] = updated;
                renderCards();
                loadStats();
            } catch (e) {
                analyzeBtn.textContent = L.analyze;
                analyzeBtn.disabled = false;
            }
        });
    }

    const thesisBtn = document.getElementById('pv-thesis-btn');
    if (thesisBtn) {
        thesisBtn.addEventListener('click', async () => {
            const val = (document.getElementById('pv-thesis-input').value || '').trim();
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
                const hint = document.getElementById('pv-thesis-hint');
                if (hint) hint.classList.remove('hidden');
            } catch (e) {
                console.error(e);
            }
        });
    }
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
    document.querySelectorAll('.tab').forEach(t => t.classList.toggle('tab-active', t.dataset.tab === tab));

    const secTitle = document.querySelector('.section-title');
    const msStrip = $('market-sentiment-strip');
    const filterBar = $('filter-bar');
    const gridEl = $('grid-view');
    const previewView = $('preview-view');
    const compareSec = $('compare-section');

    if (msStrip) msStrip.classList.add('hidden');
    if (filterBar) filterBar.classList.add('hidden');
    if (gridEl) gridEl.classList.add('hidden');
    if (previewView) previewView.classList.add('hidden');
    if (compareSec) compareSec.classList.add('hidden');

    if (tab === 'quant') {
        if (secTitle) secTitle.textContent = 'QUANT / ALGO RESEARCH (arXiv q-fin)';
        setupQuantFilters();
        loadQuantPapers();
        if (filterBar) filterBar.classList.remove('hidden');
        if (gridEl) gridEl.classList.remove('hidden');
        return;
    }

    if (tab === 'compare') {
        if (secTitle) secTitle.textContent = 'COMPARATEUR DE SOURCES';
        if (compareSec) compareSec.classList.remove('hidden');
        loadCompare();
        return;
    }

    if (secTitle) secTitle.textContent = 'FLUX';
    if (msStrip) msStrip.classList.remove('hidden');
    if (filterBar) filterBar.classList.remove('hidden');
    if (state.viewMode === 'grid') {
        if (gridEl) gridEl.classList.remove('hidden');
    } else {
        if (previewView) previewView.classList.remove('hidden');
    }
    buildFilters();
    renderCards();
}

async function setupQuantFilters() {
    if (!state.quantMeta) {
        try {
            state.quantMeta = await (await fetch(`${API}/quant/meta`)).json();
        } catch (e) {
            state.quantMeta = { categories: { 'q-fin.TR': 'Trading & Microstructure' }, assets: [], strategies: [] };
        }
    }
    const m = state.quantMeta;
    if ($('filter-category')) {
        const catOpts = [['', 'ALL q-fin'], ...Object.entries(m.categories || {}).map(([k, v]) => [k, `${v} (${k})`])];
        $('filter-category').innerHTML = catOpts.map(([v, l]) => `<option value="${v}"${v === state.quantCat ? ' selected' : ''}>${l}</option>`).join('');
    }
    if ($('filter-region')) {
        const assetOpts = [['', 'ALL ASSETS'], ...(m.assets || []).map(a => [a, a.toUpperCase()])];
        $('filter-region').innerHTML = assetOpts.map(([v, l]) => `<option value="${v}">${l}</option>`).join('');
    }
    if ($('filter-thematic')) {
        const stratOpts = [['', 'ALL STRATEGIES'], ...(m.strategies || []).map(s => [s, s])];
        $('filter-thematic').innerHTML = stratOpts.map(([v, l]) => `<option value="${v}">${l}</option>`).join('');
    }
}

async function loadQuantPapers() {
    const gridEl = $('grid-view');
    if (gridEl) gridEl.innerHTML = `<div class="small" style="grid-column: 1 / -1; text-align:center; padding:12px;">Recherche de papiers Quant/Algo sur arXiv q-fin…</div>`;
    try {
        const u = new URL(`${API}/quant/search`);
        const q = $('filter-search') ? $('filter-search').value.trim() : '';
        if (q) u.searchParams.set('q', q);
        const cat = $('filter-category') ? $('filter-category').value : state.quantCat;
        if (cat) u.searchParams.append('cats', cat);
        const asset = $('filter-region') ? $('filter-region').value : '';
        if (asset) u.searchParams.append('assets', asset);
        const strat = $('filter-thematic') ? $('filter-thematic').value : '';
        if (strat) u.searchParams.append('strategies', strat);
        u.searchParams.set('limit', '40');

        const d = await (await fetch(u)).json();
        state.quantPapers = d.papers || [];
        renderQuantCards();
    } catch (e) {
        if ($('grid-view')) $('grid-view').innerHTML = `<div class="small" style="grid-column: 1 / -1; text-align:center; color:var(--ho-neg);padding:12px;">Erreur lors du chargement arXiv q-fin.</div>`;
    }
}

function renderQuantCards() {
    const list = state.quantPapers || [];
    const gridEl = $('grid-view');
    if (!gridEl) return;
    if (!list.length) {
        gridEl.innerHTML = `<div class="small" style="grid-column: 1 / -1; text-align:center; padding: 40px 0;">Aucun papier arXiv q-fin pour ces critères.</div>`;
        return;
    }
    gridEl.innerHTML = list.map(p => {
        const chips = [...(p.assets || []), ...(p.strategies || []), ...(p.methods || [])]
            .slice(0, 4)
            .map(c => `<span class="pair-chip">${esc(c)}</span>`)
            .join('');
        const providerLabel = (p.primary_cat_label || p.primary_cat || 'arXiv');
        const providerCode = providerLabel.toUpperCase().replace(/[^A-Z0-9]/g, '');
        return `
            <div class="table-card" data-id="${esc(p.id)}" data-src="${esc(p.abs_url || p.pdf_url || '')}">
                <div class="provider-logo" title="${esc(providerLabel)}">${providerCode || 'ARXIV'}</div>
                <div class="table-body">
                    <div class="table-head">
                        <span class="table-cat"><span class="dot neu"></span>${esc(providerLabel)}</span>
                        <span class="table-src">arXiv</span>
                    </div>
                    <div class="table-title">${esc(p.title || '')}</div>
                    <div class="table-summary">${esc(p.abstract || '')}</div>
                    <div class="table-meta">
                        <span class="table-date">${esc(p.published || '')}</span>
                        ${chips}
                    </div>
                    <div class="table-pairs"></div>
                </div>
                <div class="table-sentiment-bar neu"></div>
            </div>
        `;
    }).join('');
    gridEl.querySelectorAll('.table-card').forEach(c => {
        c.addEventListener('click', () => {
            const p = state.quantPapers.find(x => x.id === c.dataset.id);
            if (p) openReader(p);
        });
    });
}

async function loadCompare() {
    const el = $('compare-results');
    const daysEl = $('compare-days');
    const zonesEl = $('compare-zones');
    if (!el) return;
    el.innerHTML = '<div class="small">Chargement du comparateur…</div>';
    try {
        const days = daysEl ? daysEl.value : '30';
        const zones = zonesEl ? zonesEl.value : 'US,EU';
        const res = await fetch(`${API}/compare?days=${encodeURIComponent(days)}&zones=${encodeURIComponent(zones)}`);
        if (!res.ok) throw new Error('bad response');
        const data = await res.json();
        renderCompare(data);
    } catch (e) {
        console.error(e);
        el.innerHTML = `<div class="small" style="color:var(--ho-neg);">Erreur chargement comparateur.</div>`;
    }
}

function renderCompare(data) {
    const el = $('compare-results');
    if (!el) return;
    if (!data.sources || !data.sources.length) {
        el.innerHTML = '<div class="small">Aucune donnée de comparaison pour ces zones/période.</div>';
        return;
    }
    el.innerHTML = data.sources.map(s => {
        const pct = Math.round(((s.avg_sentiment + 1) / 2) * 100);
        const color = s.net_score > 0.03 ? 'var(--ho-pos)' : s.net_score < -0.03 ? 'var(--ho-neg)' : 'var(--ho-faint)';
        return `
            <div class="compare-card">
                <div class="source-name">${esc(s.source)}</div>
                <div class="source-inst">${esc(s.institution)} · ${esc(s.zone)}</div>
                <div class="compare-bar"><div class="compare-bar-fill" style="width:${pct}%;background:${color}"></div></div>
                <div class="compare-meta">
                    <span>n=${s.count} | analysés=${s.analyzed}</span>
                    <span>net=${s.net_score > 0 ? '+' : ''}${s.net_score}</span>
                </div>
                <div style="font-size:11px;color:var(--ho-muted);margin-top:6px;">
                    + ${s.positive} · - ${s.negative} · o ${s.neutral}
                </div>
            </div>
        `;
    }).join('');
}

function openReader(p) {
    const modal = $('reader-modal');
    const iframe = $('reader-iframe');
    const fallback = $('reader-fallback');
    const title = $('reader-title');
    const openLink = $('reader-open');
    if (!modal) return;
    title.textContent = esc(p.title || 'Lecture directe');
    const url = safeUrl(p.source_url) || safeUrl(p.pdf_url);
    openLink.href = url || '#';
    if (!url) {
        modal.classList.remove('hidden');
        iframe.classList.add('hidden');
        fallback.classList.remove('hidden');
        return;
    }
    iframe.src = url;
    modal.classList.remove('hidden');
    iframe.classList.remove('hidden');
    fallback.classList.add('hidden');
    setTimeout(() => {
        try {
            const doc = iframe.contentDocument || iframe.contentWindow.document;
            if (!doc || !(doc.body && doc.body.innerText.trim().length > 10)) {
                iframe.classList.add('hidden');
                fallback.classList.remove('hidden');
            }
        } catch (e) {
            iframe.classList.add('hidden');
            fallback.classList.remove('hidden');
        }
    }, 1200);
}

const AUTO_INTERVAL_MS = 30 * 60 * 1000;

function startAutoLoop() {
    const btn = $('btn-auto');
    if (state.autoTimer) clearInterval(state.autoTimer);
    state.autoTimer = setInterval(() => { syncAndRefresh(); }, AUTO_INTERVAL_MS);
    if (btn) {
        btn.classList.add('primary');
        btn.textContent = 'AUTO 30M';
    }
}

function toggleAuto() {
    const btn = $('btn-auto');
    if (state.autoTimer) {
        clearInterval(state.autoTimer);
        state.autoTimer = null;
        if (btn) {
            btn.classList.remove('primary');
            btn.textContent = 'AUTO OFF';
        }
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
