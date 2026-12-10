# Problèmes Connus - Flux RSS & Intégration de données

## État actuel
La plateforme fonctionne, mais certains flux et sources présentent des anomalies identifiées ci-dessous.

### 1. Erreur Scopus/Elsevier "Expecting value: line 1 column 1 (char 0)"
**Symptôme** : Dans `backend_log.txt` : `Scopus error: Expecting value: line 1 column 1 (char 0)`  
**Cause** : L'API Elsevier/Scopus par défaut utilisait une clé codée en dur (retirée le 2026-11-13 ; considérer l'ancienne clé comme publique). Le service renvoie une page HTML (page de connexion/erreur) au lieu du JSON attendu, ce qui fait échouer `resp.json()`.  
**Localisation** : `scripts/ingest.py` - fonction `ingest_scopus()`  
**Fix appliqué** : Ajout d'un gestionnaire `try/except json.JSONDecodeError` qui affiche un message explicite et retourne 0.  
**Résolution requiert** : Obtenir une clé API Elsevier gratuite sur https://api.elsevier.com/ et la définir :
```bash
export ELSEVIER_API_KEY=votre_cle_ici
```

### 2. 27 sources "portal" en statut "error" avec 0 document
**Symptôme** : Dans `/api/health` ou `/mcp/platform_health` : sources de type `portal` avec `total_docs: 0`, `last_published: null`, `status: error`  
**Cause** : Ce sont des desks de recherche **login-walled / JS-rendered** (ex: SEB, MUFG, Westpac, Nordea, BlackRock, PIMCO, Vanguard, etc.) qui ne peuvent pas être auto-ingérés. Ils sont toutefois **enregistrés** dans le catalogue afin que l'interface puisse afficher des liens directs vers leurs portails.  
**Localisation** : `backend/sources.py` - catalogue `CATALOG` (section "PORTAL")  
**Statut** : **Comportement attendu** - Ces sources servent de repères de navigation, pas de contenu extrait. L'affichage d'erreur dans le UI peut être atténué côté frontend (voir ci-dessous).

### 3. Anciennement : collision de hash de titre (UNIQUE constraint)
**Symptôme** : `UNIQUE constraint failed: papers.clean_title_hash` dans les logs  
**Cause** : La fonction `normalize_title()` ne gardait que `[a-z0-9]`, ce qui faisaitCollider différents titres (ex: "EUR/USD: Fed press" et "EUR USD Fed Press"→deux titres différents mais hash identique).  
**Localisation** : `scripts/ingest.py` - fonction `normalize_title()` et utilisation de `clean_title_hash`  
**Fix appliqué** : Remplacement par `title_hash()` utilisant `hashlib.sha256()` avec prise en compte de la source :
```python
def title_hash(title: str, source: str = "") -> str:
    combined = f"{source}|{title or ''}"
    return hashlib.sha256(combined.encode("utf-8")).hexdigest()[:16]
```
**Résultat** : Plus de collisions de hash, insertion réussie des papers en doublon.

### 4. Sources "scrape" en échec (Banque de France, Schroders, Danske Bank)
**Symptôme** : Dans les logs : `[-] Banque de France (scrape)... [!] requests a échoué (HTTP ?), tentative avec Playwright...`  
**Cause** : Rate-limiting du site cible, certificats SSL, ou échec du fallback Playwright (manque de `playwright install chromium`).  
**Localisation** : `scripts/ingest.py` - fonctions de scrape, et `backend/sources.py` - configurations de scrape avec `render: True`  
**Solution** :
- S'assurer que Playwright est installé : `playwright install chromium`
- Vérifier les config `scrape` dans `backend/sources.py` (paramètres `wait`, `render`, `exclude_re`, etc.)
- Certains sites (Bundesbank, Amundi) sont connus pour fonctionner en mode scrape, d'autres (Banque de France) nécessitent Playwright.

### 5. Flux RSS "304 Not Modified" (comportement attendu)
**Symptôme** : Dans les logs : `[-] Fed Press: 304 Not Modified`, `[-] WSJ Markets: 304 Not Modified`, etc.  
**Cause** : Le serveur RSS renvoie "304 Not Modified" quand aucun nouveau article n'est depuis la dernière vérification. C'est un comportement HTTP standard, pas une erreur.  
**Statut** : **Attendu** - Pas d'article nouveau = pas d'insertion dans la BDD, mais pas d'erreur non plus. Le frontend affiche correctement "0 new".

---

## Résumé des actions

| Statut | Action |
|--------|--------|
| ✅ Fixé | Collision de hash de titre (UNIQUE constraint) |
| ✅ Fixé | Gestion d'erreur JSON Scopus/Elsevier |
| ⚠️ Restant | Clé API Elsevier invalide → définir `ELSEVIER_API_KEY` |
| ⚠️ Restant | Sources portal (27 sources) → comportement attendu, gestion UI |
| ⚠️ Restant | Scrapers avec Playwright → installer `playwright install chromium` |

## Utilisation corrigée

Pour démarrer la plateforme avec une clé API valide :
```bash
export ELSEVIER_API_KEY=votre_cle_ici
./start.sh
```

Les logs afficheront alors davantage d'articles ingestés et les erreurs "Expecting value" disparaîtront pour les sources disposant d'une clé valide.

---

## Revue du 2026-11-13 (intégration Models-Macro)

Corrigé :
- **Exposition réseau** : API et UI liées à 127.0.0.1 ; CORS limité aux origines locales, sans
  credentials ; requêtes d'écriture d'une autre origine refusées (403).
- **SSRF** des proxys PDF : schémas http/https seuls, hôtes privés / loopback / link-local
  refusés, chaque redirection revérifiée (`backend/netguard.py`).
- **Clé Elsevier codée en dur** retirée : `ELSEVIER_API_KEY` en variable d'environnement,
  Scopus sauté sinon.
- **Dates fabriquées** : l'heure d'ingestion était collée sur les dates des flux, heure de
  Paris mêlée à l'UTC (148 lignes datées dans le futur). Désormais UTC partout,
  `published_precision` (`datetime` / `date` / `seen` / `suspect`) et `available_at`.
  Les éléments scrapés sans date ne prennent plus la date du jour.
- **Recherche booléenne** : parenthèses jamais tokenisées, AND implicite ignoré ; nouveau
  parseur `backend/search.py`. Filtres de catégories intersectés (toute requête
  multi-catégories vide) ; paires `EURUSD` vs `EUR/USD` ; `min_importance` sans effet ;
  `papers_by_asset` en une seule chaîne LIKE ; `search_by_keywords` importait une fonction
  absente.
- **Deux planificateurs** concurrents sur SQLite sans verrou : un seul (launchd), verrou
  fichier, WAL + `busy_timeout`. Chemin de base relatif rendu absolu (`RP_DB_PATH`).
- **Faux « 0 article »** quand un flux ne renvoyait que des articles déjà stockés ; desks
  « portal » comptés en erreur ; « HTTP ? » systématique (test de vérité sur `Response`).
- **Calendrier codé en dur** (périmé après le 2026-12-18) remplacé par le flux ForexFactory
  hebdomadaire, copie disque par fichier (le flux renvoie 429 si on l'interroge trop).
- **Texte intégral** téléchargé pour FinBERT puis jeté : désormais conservé (`full_text`).
- **Biais des « FX calls »** : une devise seule donnait `JPY/USD`, `CNY/USD` (convention
  inversée) ; désormais `USD/JPY`… avec le signe inversé, et `bias_inferred: true` (mots clés +
  FinBERT, pas la recommandation du desk).
- **Repli Playwright** du scraper : importait `scripts.scrape_playwright`, module absent ; le
  repli échouait toujours. Remplacé par curl_cffi (empreinte Chrome) puis
  `backend.scrapers._render_html`.
- Zones AUD / NZD et banques centrales BoC, RBA, RBNZ, BNS ajoutées ; 140 sources dont 88 RSS.

Connu, non corrigé :
- **WSJ Markets / WSJ World** : flux figés (dernier article janvier 2025) ; WSJ a fermé ses RSS
  publics.
- **IMF, OECD, Rabobank, ForexFactory news** : bloqués ou 404, non ajoutés.
- **Statut « error » = périmé > 30 jours** : vrai aussi pour des sources peu fréquentes
  (Bank Overground, discours BNS) ; lire `days_since_last` avant de conclure.
- **ForexFactory** : `ff_calendar_nextweek.json` n'apparaît qu'en fin de semaine ; un weekly
  rédigé le samedi peut ne pas avoir l'agenda S+1 : prendre la source T1 ou l'agenda du Hub.

---

## Revue du 2026-12-01 (sources en erreur, flux primaires ajoutés)

### Erreurs relevées dans `logs/ingest.log` : cause et traitement

| Erreur | Cause | Traitement |
|---|---|---|
| HTTP 404 répétés (« tentative curl_cffi puis Playwright ») | 98 sur ~100 viennent de l'ancien scraper Banque de France (page supprimée) | déjà en `portal` depuis le 30/11 : plus de 404 depuis |
| FXStreet Macro / Analysis : HTTP 403 | anti-bot intermittent | les deux flux répondent 200 avec `requests` le 01/12 ; repli curl_cffi déjà actif sur 403/429 |
| SNB Press / Speeches / Press Releases : HTTP 503, ConnectionError | ancienne adresse `/public/en/rss/` | nouvelles adresses officielles `/public/rss/en/` ; repli curl_cffi aussi sur 5xx |
| ING THINK : SSLError ; Bundesbank : SSLError + ERR_CONNECTION_CLOSED | poignée TLS refusée par intermittence à python-requests | repli curl_cffi (empreinte Chrome) sur SSLError / ConnectionError ; Bundesbank passe du scraper au flux RSS officiel des Discussion Papers |
| Amundi : SSL UNEXPECTED_EOF ; Playwright Timeout 25000 ms | coupures réseau (même minute que des erreurs sur 20 autres sites, ligne ~24 360 du log) | rien à changer : la page répond 200 en 0,2 s |
| ConnectionError WSJ (feeds.a.dj.com), Economist, Seeking Alpha ×4, Wells Fargo | même coupure réseau ; WSJ déjà déplacé vers feeds.content.dowjones.io le 30/11 | tous répondent 200 avec des articles du 30/11-01/12 |
| `batch analysis failed: [Errno 61] Connection refused` ; passe qui s'arrête en `exit 1` | **Ollama** (127.0.0.1:11434, embeddings EmbeddingProp) arrêté : l'app `com.ollama.ollama` a quitté (code 0) | Ollama relancé ; une passe ne s'arrête plus quand l'embedder manque (`[!] analysis skipped`, articles gardés, analysés à la passe suivante) |
| lfm3 chargé à chaque passe (`macro facts: llm_calls` > 0) | `backend/macrofacts.py` appelait lfm3 dès qu'Ollama répondait ; `BRIEFS_DISABLE` ne couvrait que les fiches | **lfm3 coupé partout par défaut** (`backend/localllm.py`, `LOCAL_LLM_ENABLE=1` pour le rallumer) : Ollama ne sert plus que les embeddings qwen3 ; la lecture des articles revient à Claude / Gemini via le catalogue CSV `/mcp/articles_catalog` |
| `article_briefs` vide depuis le 01/12 alors que la santé disait « healthy » et la passe « DONE » | trois verrous : `BRIEFS_DISABLE=1` ajouté au plist ingest le 30/11 22:34 ; lfm3 coupé par défaut le 01/12 (`43bd8f3`, décision utilisateur, `LOCAL_LLM_ENABLE`) ; plist réécrit le 06/12 avec `RunAtLoad`/`KeepAlive` à false, donc le `bootstrap` de l'orchestrateur charge la boucle sans la démarrer (dernière passe du loop : 06/12 17:17Z) | une passe sans fiche alors qu'elle devait en écrire sort en code 2 (`[!] article briefs FAILED`, champ `error` dans `logs/article_briefs.jsonl`) ; `article_briefs` (status ok / disabled / error, detail, fix) dans `/api/health` et `/mcp/platform_health`, `error` abaisse `overall` à `degraded` |
| Avertissement Bank of Canada Publications, Wells Fargo Stories | cadence amont (2-3 semaines ; salle de presse ~10 jours) | `max_age=45` |
| RBA ×4 avec 1 document | les flux RSS-CB de la RBA ne portent que le dernier élément (conception amont, lecture correcte) | rien ; l'historique se construit au fil des publications |
| Retirées (BIS Hub, Banking NEP, BoE Bank Overground, Investing ×3) | flux figés | remplaçants : BIS Management Speeches ; BoE Bank Underground (30/11) ; flux officiels des banques centrales et des instituts statistiques ci-dessous |

### Flux ajoutés (tous vérifiés le 01/12 : HTTP 200, éléments datés de moins de 3 mois, sans connexion)

- **Fed** : Testimony, FEDS Notes, discours des présidents de Dallas et de Richmond.
- **Eurosystème** : Bundesbank Discussion Papers (RSS) et Speeches, DNB News, Banco de España News.
- **SNB** : Monetary Policy (évaluations trimestrielles + Bulletin), Interviews, Business Cycle Signals.
- **BoC** : Working Papers, Monetary Policy Report. **RBNZ** : Research. **Riksbank** : Minutes.
- **Norges Bank** (nouvelle zone NOK) : Press, Speeches, MPR, Regional Network, Staff Memo, Working Papers.
- **BRI** : Management Speeches.
- **Statistiques / Trésors** : Census Economic Indicators, StatCan The Daily, INSEE, Destatis (allemand),
  Japan Cabinet Office (ESRI : PIB, commandes de machines), Japan MoF (interventions de change, JGB),
  HM Treasury, Finance Canada.

Sources : listes publiques GitHub de flux officiels (samlazs/libre-terminal, underloam/xnews,
blocknine0/geomacro, investedia/investedia-backend), puis pages « RSS » des institutions.

### Candidats écartés

| Candidat | Raison |
|---|---|
| IMF (News, Blogs, Working Papers) | 403 Akamai pour tout client automatisé, même avec empreinte Chrome |
| OECD newsroom | 403 / délai dépassé |
| ABS (Australie) | plus de flux RSS (404 sur toutes les adresses connues) |
| Stats NZ | flux `/rss/...` vide (0 élément) |
| OFS / SECO (Suisse) | pas de flux trouvé (404) ou flux newsd vide |
| U.S. Treasury | 404 (pas de flux public) |
| e-Stat / Statistics Bureau Japan | 404 |
| BCE : discours, Bulletin | 404 ; les discours BCE sont déjà dans ECB Press |
| BIS Bulletin, Quarterly Review | 404 (seuls press, FSI, cbspeeches, mgmtspeeches existent) |
| NY Fed speeches / staff reports, Fed Kansas City, Cleveland, Boston, Chicago, Philadelphie | flux vides ou 404 |
| Atlanta Fed speeches ; BoC Staff Analytical Notes ; Norges « Articles and chronicles » | figés (février 2026, déc. 2025, 2023) |
| Banca d'Italia | flux vides (0 élément) |
| Bundesbank « Latest » ; Riksbank « Notices » | avis d'adjudication / opérationnels, bruit |
| Commission européenne (presscorner) | trop large (tous domaines), bruit |
| ING THINK FX | 1 seul élément, déjà couvert par ING THINK |
| BNP Paribas, Rabobank, ABN AMRO (desks) | 403 / 404 / 503 : aucun flux public ; pas de desk FX/taux en libre accès avec RSS trouvé en plus d'ING THINK |
