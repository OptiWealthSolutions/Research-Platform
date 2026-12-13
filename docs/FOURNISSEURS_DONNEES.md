# Fournisseurs de données gratuits : notes

Carnet tenu à la main. Une ligne par fournisseur testé, avec la date du test et ce qui a été mesuré.
Ce qui n'a pas été testé est marqué « non testé ». Accès gratuit seulement : pas de clé payante, pas de
contournement (Cloudflare, CAPTCHA, connexion).

Dernière mise à jour : 2026-12-13.

## 1. Pourquoi : les trous mesurés

Mesure faite sur la base RP du 2026-12-13, sur 14 jours (13 927 articles lus par le moteur de news).

**Devises.** Articles qui lisent la devise, par jour, puis ceux qui lui donnent une direction :

| Devise | Lue / jour | Avec direction / jour |
|---|---|---|
| USD | 226 | 51,5 |
| EUR | 84 | 17,5 |
| CNY | 38 | 2,4 |
| GBP | 32 | 9,6 |
| JPY | 28 | 10,3 |
| CAD | 19 | 5,2 |
| AUD | 15 | 7,5 |
| CHF | 8,5 | 3,1 |
| NZD | 4,5 | 2,7 |

**Moteurs.** Exemples annotés pour l'entraînement : geo.ru 20, geo.as 15, geo.ot 0 (contre 290 pour cb).
Hors USD et EUR, inf, act et pol sont presque vides (inf : NZD 2, CAD 7, CHF 9).

**Pays cités dans les titres**, par jour : Argentine 0,5 ; Norvège 0,7 ; Suède 0,9 ; Taïwan 1,1 ;
Afrique du Sud 1,3 ; Mexique 1,5 ; Indonésie 1,7 ; Turquie 1,9 ; Nouvelle-Zélande 3,2 ; Corée 3,6 ;
Ukraine 3,9 ; Russie 4,3 ; Brésil 5,5 ; Suisse 5,7 (Chine : 27,7).

## 2. Dépôts GitHub consultés

| Dépôt | Étoiles | Ce qu'on en tire |
|---|---|---|
| koala73/worldmonitor (AGPL-3.0) | 93 671 | Le meilleur catalogue : 1 357 URL de flux par région et thème, couverture par pays (`shared/country-news-coverage.json`, 4 flux visés par pays). 535 de ces URL sont des recherches Google News. On reprend des **URL publiques**, jamais du code. |
| plenaryapp/awesome-rss-feeds | 2 923 | OPML par pays (Mexique, Afrique du Sud, Russie, Ukraine, Indonésie, Inde, Brésil, Japon, Canada, Australie…). Presse généraliste, peu de macro. |
| AI4Finance-Foundation/FinNLP | 1 496 | Listes de sources de news financières, surtout chinoises et américaines. |
| janlukasschroeder/realtime-newsapi | 386 | API commerciale (SEC, presse) : pas gratuite à l'échelle. |
| xiangyugongzuoliu/awesome-rss-feeds-list | 317 | Flux chinois. |

Les recherches « finance / forex / central bank RSS list » ne trouvent rien de mieux que worldmonitor.

## 3. Flux testés le 2026-12-13

Sonde : réponse HTTP, entrées, dates lisibles, fraîcheur, volume sur 7 jours, part de titres macro,
part de titres sur la zone visée, et part des titres absents de RP sur 4 jours.

### Ajoutés à RP (`backend/sources.py`, bloc du 2026-12-13)

Flux directs :

| Source | Zone | Volume | Remarque |
|---|---|---|---|
| NZ Herald Business | NZD | 1,4 / j | 50 % macro |
| The Local Switzerland | CHF | 2,1 / j | 85 % suisse, peu de macro |
| The Local Sweden | SEK | 1,4 / j | 90 % suédois |
| News in English Norway | NOK | 1,1 / j | seul flux norvégien anglais trouvé |
| Japan Times | JPY | 4,3 / j | 22 nouveaux sur 24 h |
| SCMP China | GLB | 7,1 / j | 78 % Chine |
| Kyiv Independent | GLB | 2,1 / j | geo.ru |
| Moscow Times | GLB | 7,0 / j | geo.ru |
| Al Jazeera | GLB | 3,6 / j | geo.me, geo.ot |
| Mexico News Daily | GLB | 1,4 / j | Mexique |
| Moneyweb | GLB | 1,4 / j | Afrique du Sud |
| Buenos Aires Times | GLB | 4,9 / j | Argentine |
| Rigzone | GLB | 2,9 / j | énergie |

Recherches Google News (titres seuls, voir §4) :

| Source | Zone | Volume (7 j) |
|---|---|---|
| Reuters China | GLB | ≥ 14 / j (plafond 100, fenêtre 1 j) |
| Reuters Russia Ukraine | GLB | ≥ 14 / j (fenêtre 1 j) |
| Reuters Emerging Markets | GLB | ≥ 14 / j (fenêtre 1 j) |
| Reuters Asia Security | GLB | 3,7 / j |
| Reuters Japan | JPY | 6,4 / j |
| Reuters Canada | CAD | 4,9 / j |
| Reuters Australia | AUD | 8,4 / j |
| Reuters New Zealand | NZD | 2,4 / j |
| Reuters Switzerland | CHF | 1,4 / j |
| Reuters Sweden | SEK | 0,9 / j (fenêtre 14 j) |
| Reuters Trade | GLB | 4,4 / j |
| Reuters Fiscal | GLB | 4,1 / j |
| Reuters Currencies | GLB | 5,4 / j |
| Bloomberg Small Currencies | GLB | 4,4 / j |
| Caixin Global | GLB | 7,4 / j |
| Nikkei Asia | GLB | ≥ 14 / j (fenêtre 1 j) |
| Focus Taiwan | GLB | ≥ 14 / j (fenêtre 1 j) |
| interest.co.nz | NZD | ≥ 14 / j (le flux du site n'a pas de dates) |
| Swissinfo | CHF | 9,3 / j (flux du site fermé, 410) |

### Écartés

| Source | Raison |
|---|---|
| Swissinfo RSS direct | 410 |
| Financial Post | 200 mais 0 entrée |
| China Daily, Yonhap Economy, Taipei Times, Focus Taiwan direct, Kyodo, Yahoo Finance | 404 |
| Guardian World, BusinessTech ZA, Trading Economics RSS | 403 |
| interest.co.nz direct | entrées sans date |
| Brazil Reports | dernier article il y a 18 jours |
| Korea Herald, Korea Times | 8 à 14 % de titres macro |
| Hurriyet Daily News, Daily Sabah | 9 % macro, ou rien de neuf sur 24 h |
| Meduza EN | rien de neuf sur 24 h, Moscow Times suffit |
| RNZ Business, SCMP Economy | déjà dans RP |
| Recherches Google News thématiques larges (« central bank », « forex », « CPI OR GDP », « tariff ») | 100 titres par jour, mais surtout des sites de courtiers, d'agrégateurs ou de crypto (Wisevoter, FOREX.com, BigGo, CryptoRank). Remplacées par les mêmes thèmes limités à `site:reuters.com`. |
| Reuters Norway | 0 titre sur 7 jours |

## 4. Google News RSS : ce qu'il faut savoir

- URL : `https://news.google.com/rss/search?q=<requête> when:<n>d&hl=en-US&gl=US&ceid=US:en`. Helper
  `sources.gnews(query, days)`.
- Gratuit, sans clé, non officiel : Google ne documente pas ce flux et peut le changer. Usage personnel.
- 100 entrées au plus par requête. Au-delà de 14 articles par jour, prendre `when:1d`.
- Le lien passe par `news.google.com` (redirection par script) : le lecteur de texte ne le suit pas
  (`reader.NO_FETCH`), l'article est lu sur son titre. Reuters et Bloomberg bloquent de toute façon la lecture.
- À l'ingestion, le suffixe « - Reuters » est retiré du titre et la description (le titre répété en lien)
  est vidée (`ingest.gnews_entry`). Le titre propre se dédoublonne contre le flux de l'éditeur quand il existe.
- `when:` n'est pas strict : au premier passage, 64 des 90 titres « Bloomberg Small Currencies » dataient
  d'avant 2026 (jusqu'à 2015). Une news de plus de 30 jours n'est donc pas insérée
  (`ingest.too_old_for_news`, catégorie `macro_news` seulement ; la recherche garde ses archives).
- `intitle:` évite les faux positifs (sport, faits divers) mais pas tous : « New Zealand edge towards rare
  win over Australia » passe. Le moteur de news le lit sans moteur ni devise.

## 5. Trading Economics

Testé le 2026-12-13, sans compte, en requêtes isolées.

| Accès | Résultat |
|---|---|
| `robots.txt` | une seule ligne `Sitemap:`, aucun `Disallow` |
| Conditions (`/terms.aspx`) | « limited, personal, nontransferable, revocable license to analyse data ». Pas de clause sur le scraping trouvée. Pas de redistribution. |
| RSS (`/rss/news.aspx`, `/<pays>/rss`) | 403 « Access denied » |
| API invité (`api.tradingeconomics.com/...?c=guest:guest`) | 410 : l'accès invité est fermé |
| Fil de news de la page pays (`/ws/stream.ashx`) | 202 vide : chargé par script, protégé. **Non contourné.** |
| Pages d'indicateur (ex. `/new-zealand/interest-rate`) | 200, HTML servi en clair : résumé de la dernière décision, dernière valeur, moyenne historique, prévision TE |
| Sitemap | 22 847 URL, dont les pages `/<pays>/news` |
| Recherche Google News `site:tradingeconomics.com` | 1,9 titre / jour, mélange de pages de cotation et de vraies news (« New Zealand Trade Deficit Largest on Record ») |
| API payante | seule voie officielle pour un usage par programme |

Voies possibles, de la plus propre à la moins propre :

1. **Ne pas en dépendre.** Les chiffres de TE viennent des instituts et banques centrales, gratuits à la
   source (§6). Règle RP : citer la source primaire, jamais un chiffre recalculé ailleurs.
2. **Titres TE par Google News**, comme les autres sources du §4 : faible volume, titres seulement.
3. **Pages d'indicateur, lues rarement** (quelques pages par jour, une requête toutes les quelques secondes,
   pour la lecture personnelle de Léo) : le texte de synthèse et la prévision TE sont dans le HTML. Permis par
   `robots.txt`, couvert par la licence personnelle, mais pas de redistribution, et la prévision TE est une
   opinion de TE, pas une donnée. À n'ajouter qu'avec l'accord de Léo.
4. **API payante.** Hors périmètre gratuit.

Exclu : forcer le RSS ou le fil de news fermés, faire tourner des navigateurs sans tête pour passer la
protection, ou passer par un service de scraping tiers (Apify et autres).

## 6. Données gratuites, par usage

Test du 2026-12-13 : code HTTP sur une requête simple.

| Fournisseur | Usage | Accès | Test |
|---|---|---|---|
| BCE Data Portal (`data-api.ecb.europa.eu`) | changes, taux, agrégats zone euro | SDMX, sans clé | 200 |
| BRI (`stats.bis.org/api/v2`) | taux directeurs de 40 banques centrales, crédit, changes effectifs | SDMX, sans clé | 200 |
| BNS (`data.snb.ch/api/cube/...`) | taux, bilan, interventions (réserves de change) | CSV, sans clé | 200 |
| OCDE (`sdmx.oecd.org`) | IPC, PIB, indicateurs avancés par pays | SDMX, sans clé | 200 |
| Banque mondiale (`api.worldbank.org/v2`) | séries annuelles | JSON, sans clé | 200 |
| CFTC (`cftc.gov/dea/newcot/`) | COT hebdomadaire | fichiers texte | 200 |
| RBNZ (`rbnz.govt.nz/feeds/news`) | communiqués | RSS | 200 (déjà dans RP) |
| Calendrier ForexFactory (`nfs.faireconomy.media/ff_calendar_thisweek.json`) | calendrier de la semaine, consensus | JSON, sans clé | 200 |
| DBnomics (`api.db.nomics.world`) | agrège ~80 instituts (INSEE, Eurostat, BLS, SNB, StatCan…) | JSON, sans clé | 429 le 2026-12-13 (limite de débit) |
| GDELT DOC 2.0 (`api.gdeltproject.org/api/v2/doc/doc`) | recherche d'articles mondiale, 15 min, ton | JSON, sans clé | 429 le 2026-12-13 (limite de débit) |
| FRED (`fred.stlouisfed.org/graph/fredgraph.csv`) | séries US | CSV sans clé, API avec clé gratuite | délai dépassé le 2026-12-13 |
| Polymarket (`gamma-api.polymarket.com`) | probabilités d'événements | JSON, sans clé | délai dépassé le 2026-12-13 (déjà lu par le Hub) |
| Instituts nationaux (ONS, BLS, BEA, StatCan, ABS, Stats NZ, SCB, SSB, Destatis, INSEE) | publications officielles | RSS ou API | non testé ici ; ONS, BLS, BEA, StatCan, Destatis, INSEE déjà dans RP |

## 7. Suite

- Mesurer le gain après une semaine d'ingestion (devises lues par jour, moteurs, pays) et retirer ce qui
  n'apporte rien.
- Annoter des exemples geo.ru, geo.as, geo.ot et fxi, puis réentraîner les moteurs : plus de titres ne suffit
  pas si la tête n'a pas d'exemples.
- Retenter GDELT et DBnomics hors heure de pointe.
