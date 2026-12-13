# Interpréter les news : ce que font les autres, idées pour notre moteur

Recherche du 2026-12-13. Point de départ, une remarque de Léo : un article seul ne fait pas bouger un actif, c'est
l'idée qu'il porte qui compte (taux, CPI, banques centrales, Trump, Iran, guerre, pétrole). Le moteur doit donc
interpréter, pas seulement noter des articles.

Méthode : recherche sur GitHub (`gh search repos`, sujets `financial-news`, `news-analytics`, `gdelt`, `event-study`),
puis lecture du README d'environ 25 projets. Le code et les articles scientifiques n'ont pas été lus : ce qui suit dit
ce que les projets annoncent. Les étoiles et les dates (dernier envoi de code) sont celles de GitHub le 2026-12-13.

## 1. Où nous en sommes

Le moteur (`backend/newsengine.py`, Qwen3-Embedding gelé et têtes linéaires) donne, **article par article** :

- une importance de 0 à 100, les trois thèmes les plus probables (18 thèmes), un ton du risque et le sens de chaque
  devise nommée ;
- depuis le 2026-12-13, un rang de lecture `sel` (importance et impact sur les devises).

Ce que nous avons mesuré :

- le sens d'une devise est juste 73,5 % du temps [70 ; 76] ; le ton du risque n'est pas un estimateur établi ;
- le net des news colle au mouvement du jour (+0,37 [+0,12 ; +0,61]) mais n'annonce pas le lendemain
  (+0,10 [−0,09 ; +0,25]).

Ce qui manque est exactement la remarque de Léo :

- **L'idée n'est pas nommée.** Un thème « inflation » ne dit pas *quelle* inflation (CPI américain, prix à la
  production chinois), ni dans quel sens elle va (plus chaude, plus froide que prévu).
- **L'article est l'unité, pas l'histoire.** Vingt dépêches sur le même CPI comptent comme vingt avis, et un papier
  d'analyse technique bien écrit (les « Weekly Outlook » d'Action Forex) passe devant une décision de banque centrale.
- **Rien ne relie l'idée aux attentes.** Un CPI à 3 % est une bonne ou une mauvaise nouvelle selon le consensus ; le
  calendrier du Hub connaît la surprise en σ, le moteur ne la voit pas.
- **Rien ne relie l'idée aux actifs.** Le sens des devises est lu dans le texte ; le passage « Iran escalade → pétrole
  monte → CAD et NOK portés, JPY demandé » n'existe nulle part.
- **Aucun taux de base.** `docs/macroanalysis.md` exige un taux de base pour une thèse ; personne ne mesure ce qui a
  suivi les dix dernières fois qu'une idée de ce type a dominé le flux.

## 2. Projets lus

| Projet | Étoiles | Dernier envoi | Ce qu'il fait | Ce qu'on en retient | Licence |
|---|---|---|---|---|---|
| [Zhihan1996/TradeTheEvent](https://github.com/Zhihan1996/TradeTheEvent) | 129 | 2021-09 | Détection d'événements d'entreprise (11 types fermés + « aucun »), jeu EDT : 9 721 articles étiquetés, 303 893 articles datés à la minute avec cours après | **Liste fermée de types d'événements** + catégorie « aucun événement » ; étiquette = cours après l'heure de publication | aucune |
| [DaVVinCi/EventAlpha-LM](https://github.com/DaVVinCi/EventAlpha-LM) | 2 | 2026-09 | LLM → événement en JSON strict (type, sens, confiance, surprise, horizon, preuve), alignement sur la séance, étude d'événement | **Schéma d'événement validé** ; facteur transparent `sens × confiance × (0,5 + 0,5 × surprise) × horizon`, poids non ajustés sur les rendements ; tests de fuite | MIT |
| [xiaohui-victor-li/FinDKG](https://github.com/xiaohui-victor-li/FinDKG) | 205 | 2024-07 | Graphe de connaissances financier daté, tiré des news par LLM | **Relations typées** : `Positive_Impact_On`, `Negative_Impact_On`, `Raise`, `Decrease`, `Announce`, `Control`… ; entités typées (personne, pays, régulateur, gouvernement, événement) : Trump, Fed, Iran, Powell sont dans le top 15 | GPL-3.0 |
| [tanfiona/CausalNewsCorpus](https://github.com/tanfiona/CausalNewsCorpus) | 67 | 2024-02 | Phrases de news étiquetées causales ou non, puis spans cause / effet / signal | **Extraire « X parce que Y »** pour alimenter les cartes causales | CC0-1.0 |
| [fhamborg/NewsMTSC](https://github.com/fhamborg/NewsMTSC) | 160 | 2025-07 | Sentiment *envers une cible* dans un article (11 000 phrases étiquetées) | Le sens se lit **par cible** (Fed, pétrole, Trump), pas par article : c'est déjà ce que nous faisons pour les devises, à étendre | à vérifier |
| [fhamborg/Giveme5W1H](https://github.com/fhamborg/Giveme5W1H) | 534 | 2024-10 | Extrait qui, quoi, quand, où, pourquoi, comment | Le « pourquoi » est la cause de l'idée | Apache-2.0 |
| [gtfintechlab/WorldCentralBanks](https://github.com/gtfintechlab/WorldCentralBanks) | 40 | 2025-10 | 25 banques centrales, 380 200 phrases, 25 000 étiquetées : ton (hawkish, dovish, neutre, hors sujet), prospectif ou non, certain ou non | **Trois axes par phrase de banque centrale** ; meilleurs modèles 0,74 / 0,87 / 0,85 | à vérifier |
| [gtfintechlab/fomc-hawkish-dovish](https://github.com/gtfintechlab/fomc-hawkish-dovish) | 77 | 2024-12 | Ton hawkish / dovish du FOMC | Déjà dans nos sources de comparaison | à vérifier |
| [MaartenGr/BERTopic](https://github.com/MaartenGr/BERTopic) | 8 007 | 2026-12 | Sujets à partir d'embeddings ; sujets dans le temps, en ligne, guidés par mots-graines, zéro-shot | **Faire émerger les idées nouvelles** que notre liste fermée ne connaît pas ; suivre leur poids dans le temps | MIT |
| [Priberam/news-clustering](https://github.com/Priberam/news-clustering) | 41 | 2022-05 | Regroupement de dépêches en histoires, en flux, multilingue | **L'histoire comme unité** | à vérifier |
| [BasilSuhail/news-intelligence-platform](https://github.com/BasilSuhail/news-intelligence-platform) | 2 | 2026-11 | Histoires par K-means, fils sur plusieurs jours, indice géopolitique par mots-clés | Fil d'une histoire d'un jour à l'autre, **escalade = ton qui se dégrade** ; mais poids fixés à la main (0,4 / 0,3 / 0,2 / 0,1) | MIT |
| [NicholasKounelakis/greek-epu-index](https://github.com/NicholasKounelakis/greek-epu-index) | 0 | 2026-04 | Indice d'incertitude de politique économique à la Baker, Bloom et Davis sur 1,5 M d'articles | Article compté s'il a un mot de **chacune** de trois familles (incertitude, économie, politique) ; négation, atténuateurs, amplificateurs ; **variante choisie sur 70 % des mois, jugée sur les 30 % restants** | MIT |
| [SecondOrderEdge/Iran_Conflict_Dashboard](https://github.com/SecondOrderEdge/Iran_Conflict_Dashboard) | 8 | 2026-12 | Indice d'escalade Iran : GDELT, marchés, événements vérifiés | **Poids appris par régression logistique** sur des faits vérifiés, pas fixés à la main ; signaux « causaux » séparés des signaux « de confirmation » (les rendements ne valident pas un indice qui les contient) ; validation temporelle | MIT |
| [ViviLoveAI/GeoRiskAgent](https://github.com/ViviLoveAI/GeoRiskAgent) | 6 | 2026-09 | D'un événement géopolitique aux actifs exposés, par analogues historiques | **Analogues historiques** comme preuve, avec un label « soutenu par l'histoire » ou « simple proxy » | MIT |
| [Wangzixu-acc/cloud-ai-macro-news-agent](https://github.com/Wangzixu-acc/cloud-ai-macro-news-agent) | 1 | 2026-11 | Brief macro deux fois par jour, LLM qui extrait des faits vérifiables | **Retour du lecteur** qui ne modifie que les préférences, et passe des tests de non-régression avant publication | à vérifier |
| [pipiku915/FinMem](https://github.com/pipiku915/FinMem-LLM-StockTrading) | 977 | 2024-08 | Agent LLM à mémoire en couches | Mémoire classée par importance, récence (décroissance) et pertinence : une idée vieillit | MIT |
| [jackson-cmd/risk-aware-trading-agents](https://github.com/jackson-cmd/risk-aware-trading-agents) | 552 | 2026-12 | Banc d'essai d'agents LLM, news rejouées à la minute de publication | **Pas de fuite** : une dépêche publiée après la clôture n'agit qu'à l'ouverture suivante | MIT |
| [adro0303/macro-news-market-forecasting](https://github.com/adro0303/macro-news-market-forecasting) | 1 | 2026-08 | News GDELT → rendement du lendemain de 15 ETF, validation glissante, coûts | Résultat honnête : **environ 49 % de bon sens**, les bases naïves battent souvent le modèle. Confirme notre mesure « rien le lendemain » | aucune |
| [linwoodc3/gdeltPyR](https://github.com/linwoodc3/gdeltPyR), [ahalterman/GKG-Themes](https://github.com/ahalterman/GKG-Themes) | 261, 6 | 2023-11, 2025-06 | Accès à GDELT et liste de ses thèmes (`ECON_INTEREST_RATES`, `ECON_CURRENCY_EXCHANGE_RATE`, `ECON_TRADE_DISPUTE`…) | **Taxonomie déjà pensée** et source mondiale de volume et de ton, gratuite | GPL-3.0, aucune |
| [AI4Finance-Foundation/FinGPT](https://github.com/AI4Finance-Foundation/FinGPT), [TauricResearch/TradingAgents](https://github.com/TauricResearch/TradingAgents) | 21 800, 126 204 | 2026-12 | LLM financiers ; agents dont un analyste news et un stratège macro | Rien de mesurable à reprendre pour le classement ; utile seulement comme modèle d'organisation des agents | MIT, Apache-2.0 |

Hors GitHub, à vérifier (cités de mémoire, non lus ici) : indice EPU de Baker, Bloom et Davis (2016), indice de risque
géopolitique de Caldara et Iacoviello (2022), « Business News and Business Cycles » de Bybee, Kelly, Manela et Xiu
(sujets du Wall Street Journal comme variables d'état), SESTM de Ke, Kelly et Xiu (sentiment appris sur les rendements).

## 3. Idées de features

Chaque idée dit d'où elle vient, ce qu'elle coûte et comment on saura qu'elle marche. Une idée sans mesure ne passe pas.

### 3.1 Les moteurs : une liste fermée d'idées, chacune avec son sens

Le cœur de la remarque de Léo. On ne demande plus « quel thème ? » mais **« quelle idée, et dans quel sens ? »**.
Inspiré de TradeTheEvent (liste fermée + « aucun ») et de GDELT (thèmes économiques).

| Moteur | Sens lu dans l'article |
|---|---|
| Politique de la Fed, de la BCE, de la BoE, de la BoJ, de la BNS, de la BoC, de la RBA, de la RBNZ, de la PBoC | plus restrictive / plus accommodante |
| Inflation (par zone) | plus chaude / plus froide |
| Emploi, croissance (par zone) | plus fort / plus faible |
| Budget, dette publique (par zone) | dérapage / consolidation |
| Droits de douane, guerre commerciale | durcissement / apaisement |
| Politique américaine, exécutif (Trump) | choc / normalisation |
| Moyen-Orient (Iran, Israël, Hormuz) | escalade / désescalade |
| Russie-Ukraine | escalade / désescalade |
| Chine-Taïwan, mer de Chine | escalade / désescalade |
| Offre de pétrole et de gaz (OPEP+, sanctions, détroits) | perturbation / rétablissement |
| Stabilité financière (banques, crédit, liquidité) | tension / détente |
| Intervention de change | menace ou action / retrait |
| Aucun moteur | analyse technique, vie des sociétés, divers |

- **Comment** : mêmes embeddings Qwen3, une tête par moteur (présence) et une par sens, comme les devises
  aujourd'hui. Les phrases qui nomment le moteur, comme pour les devises (`sentences_on`).
- **Étiquettes** : les 827 articles annotés n'ont pas ce champ. Réannoter 600 à 800 articles, ou faire extraire le
  moteur par Claude sur les articles les mieux classés (§3.8), puis relire.
- **Mesure** : exactitude par moteur en validation croisée, avec intervalle à 95 % ; un moteur sous 50 exemples n'est
  pas publié.
- **Effet attendu** : les « Weekly Outlook » d'analyse technique tombent en « aucun moteur » ; « Fed hawkish »,
  « CPI plus chaud » et « Iran escalade » deviennent des objets qu'on peut compter.

### 3.2 La table de transmission : de l'idée aux actifs

Inspiré de FinDKG (`Positive_Impact_On`, `Negative_Impact_On`) et de GeoRiskAgent (chemins de transmission).

- Une table écrite et relue par Léo : moteur × sens → sens attendu sur USD, EUR, JPY, CHF, AUD, CAD, or, pétrole,
  indices, taux à deux ans. Par exemple « Iran escalade » → pétrole +, or +, JPY et CHF +, CAD +, indices −.
- La table est une **hypothèse**, mesurée ensuite (§3.6). Une case dont le sens n'est pas établi à 95 % est grisée,
  pas effacée.
- Elle prolonge les cartes causales de l'orchestrateur (`/api/maps`) au lieu de les dupliquer.

### 3.3 L'histoire comme unité

Inspiré de Priberam (regroupement en flux) et de BasilSuhail (fils sur plusieurs jours).

- Regrouper les articles qui racontent la même chose (moteur + sens + entités + cosinus), sur une fenêtre glissante.
  Nos groupes de doublons (48 h, même titre ou cosinus élevé) sont un début.
- Noter l'histoire, pas l'article :
  - largeur : nombre de médias distincts et leur rang (T1 banque centrale, T2 grande presse) ;
  - vitesse : articles par heure contre l'habitude du moteur ;
  - persistance : jours consécutifs ;
  - nouveauté : distance aux histoires des 7 derniers jours (FinMem : une idée vieillit).
- **Mesure** : sur les articles annotés, les histoires du haut contiennent-elles plus d'articles importants que le rang
  `sel` article par article ? Même test que pour le ton du risque, avec intervalle.

### 3.4 La chaleur d'un récit

Inspiré de l'EPU (Baker, Bloom et Davis), de l'indice géopolitique et du dépôt grec.

- Part du flux du jour consacrée à chaque moteur, en écarts-types contre son propre passé (nous le faisons déjà pour
  les thèmes émergents par zone, `_themes`).
- Reprendre du dépôt grec : la variante de l'indice est choisie sur 70 % de l'historique et jugée sur les 30 % restants,
  jamais l'inverse.
- Indice d'escalade par théâtre (Iran, Ukraine, Taïwan) : volume et sens moyen, sur nos sources et, si utile, GDELT.
- **Mesure** : la chaleur d'un moteur précède-t-elle un mouvement des actifs de sa table (§3.2) ? Lendemain et
  semaine, intervalle à 95 %. Nous savons déjà que le net des devises n'annonce rien le lendemain : le dire si c'est
  pareil.

### 3.5 La surprise contre les attentes

- Un article sur une publication (CPI, emploi, PIB) est rattaché à la ligne du calendrier du Hub : la surprise en σ
  est un chiffre, plus sûr que le ton de l'article.
- Un article de banque centrale est rattaché à la probabilité Polymarket et à son déplacement.
- **Mesure** : à surprise égale, le net des news ajoute-t-il quelque chose au mouvement ? S'il n'ajoute rien, la news
  sert à expliquer, pas à mesurer.

### 3.6 Analogues historiques et taux de base

Inspiré de GeoRiskAgent, et exigé par `docs/macroanalysis.md` (§5).

- Pour une histoire du jour : les histoires passées du même moteur et du même sens, et ce qu'ont fait les actifs de
  la table 1, 5 et 20 jours après (étude d'événement, alignée sur la séance comme EventAlpha-LM).
- Sortie : « soutenu par l'histoire » (sens établi sur N cas) ou « sans appui » (trop peu de cas, ou intervalle qui
  contient zéro).
- Limite : notre base commence en 2026 pour le texte intégral. Pour remonter, GDELT (depuis 2015) ou des corpus
  datés (EDT pour les sociétés) ; à vérifier source par source.

### 3.7 Prospectif et incertitude

Inspiré de WorldCentralBanks (trois axes par phrase).

- Deux drapeaux par article : prospectif (parle de la suite) ou non ; certain ou non.
- Une phrase prospective et certaine d'une banque centrale pèse plus qu'un rappel du passé.
- **Mesure** : sur les phrases de banque centrale étiquetées, exactitude avec intervalle ; puis le drapeau change-t-il
  la force du lien avec les taux à deux ans ?

### 3.8 Extraction structurée par LLM, en petit nombre

Inspiré d'EventAlpha-LM (schéma strict, preuve citée).

- Seulement sur les 30 meilleurs articles du jour (rang `sel`) : Claude remplit un schéma fermé (moteur, sens,
  entités, cause, effet, horizon, citation exacte). Pas de chiffre sans citation.
- Ces sorties relues deviennent des étiquettes pour les têtes Qwen3 : le LLM apprend au moteur, il ne le remplace pas.
- Pas de LLM génératif local tant que Léo n'en décide pas (téléchargement de poids : accord requis).

### 3.9 Cause et effet extraits

Inspiré de CausalNewsCorpus (CC0, réutilisable) et de FinDKG.

- Repérer les phrases causales (« le yen recule après que la BoJ… ») et en tirer des arêtes datées : cause, effet,
  sens.
- Les arêtes répétées par plusieurs médias proposent des liens pour les cartes causales ; Léo les accepte ou non.

### 3.10 Le retour de Léo comme étiquette

Inspiré de cloud-ai-macro-news-agent.

- Les avis du brief du matin (`morning_reads`, 12 lignes, aucun avis rempli à ce jour) et les corrections de l'aperçu
  (`news_labels`, vide) sont les étiquettes les plus précieuses : celles du lecteur réel.
- Règle : le retour ne change que des poids, et chaque changement passe la validation croisée avant d'être publié.

## 4. Ce qui rend le classement fiable

Règles vues dans les projets les plus sérieux, la plupart déjà les nôtres :

1. **Point dans le temps** : chaque article daté de son arrivée chez nous ; un signal après la clôture agit à la séance
   suivante (risk-aware-trading-agents, EventAlpha-LM).
2. **Poids appris, pas fixés** : régression sur des faits étiquetés (tableau Iran) plutôt que 0,4 / 0,3 / 0,2 / 0,1
   (plateforme BasilSuhail).
3. **Signal causal et signal de confirmation séparés** : un indice qui contient des rendements ne se valide pas sur ces
   rendements.
4. **Variante choisie sur le passé, jugée sur la suite** (dépôt grec, validation glissante).
5. **Bases naïves** : zéro, veille, « pas de news ». Un modèle qui ne bat pas la base naïve est dit tel quel
   (prévision par GDELT : environ 49 %).
6. **Intervalle à 95 %** sur chaque mesure, et le résultat négatif publié.

## 5. Données réutilisables

| Données | Contenu | Usage | Licence |
|---|---|---|---|
| Causal News Corpus | phrases causales de news, spans cause / effet | §3.9 | CC0-1.0 |
| WorldCentralBanks | 25 000 phrases de banques centrales étiquetées sur trois axes | §3.7 | à vérifier avant tout usage |
| FOMC hawkish-dovish | phrases du FOMC | déjà utilisé en comparaison | à vérifier |
| NewsMTSC | 11 000 phrases, sentiment par cible | §3.1 sens par cible | à vérifier |
| EDT | 303 893 articles d'entreprise datés, cours après | méthode seulement (sociétés, pas macro) | aucune licence affichée : ne pas réutiliser sans accord |
| FinDKG | triplets datés tirés des news | §3.2 et §3.9, méthode | GPL-3.0 |
| GDELT (GKG) | volume, ton, thèmes, mondial, depuis 2015 | §3.4 et §3.6 | conditions GDELT |
| Titres forex 2023 (Zenodo) | 2 291 titres notés par paire | déjà dans l'entraînement | CC-BY 4.0 |

Tout téléchargement de données ou de poids demande l'accord de Léo.

## 6. Ordre proposé

Chaque étape fixe sa mesure avant d'être construite.

1. **Moteurs et sens (§3.1)** et **histoires (§3.3)** : le plus gros gain pour la lecture, avec nos embeddings actuels.
   Étiquettes : extraction Claude sur les 30 meilleurs articles par jour pendant deux à trois semaines, relue (§3.8).
   **Fait le 2026-12-13** (`backend/drivers.py`, `/mcp/news_drivers`, MCP_DOCUMENTATION §27) : 13 moteurs, 1 432
   articles étiquetés par Claude en une passe (pas encore relus par Léo), sens publié pour 5 moteurs (banque
   centrale, inflation, activité, politique intérieure, énergie), chaleur contre le passé (une partie du §3.4),
   histoires par similarité. Reste : relecture des étiquettes, géopolitique hors Moyen-Orient (moins de 50 exemples).
2. **Chaleur des récits (§3.4)** et **surprise (§3.5)** : peu de code, les données sont déjà dans le Hub.
3. **Table de transmission (§3.2)** relue par Léo, puis **analogues et taux de base (§3.6)** : ce qui relie enfin les
   news à `macroanalysis.md`.
4. **Prospectif (§3.7)**, **causalité (§3.9)**, **retour de Léo (§3.10)** : quand les étapes 1 à 3 sont mesurées.

Ce que l'on garde du résultat déjà acquis : le moteur décrit le jour, il n'annonce pas le lendemain. Les étapes 3.4
et 3.6 sont les seules à pouvoir changer ce constat ; si elles ne le changent pas, les news restent un élément de
contexte et de preuve, ce que `macroanalysis.md` leur demande déjà (§2, pilier News).

## 7. Non vérifié

- Le code des projets n'a pas été exécuté ; leurs chiffres sont ceux de leurs README.
- Les licences « à vérifier » n'ont pas été lues dans le détail.
- Les références académiques du §2 sont citées de mémoire.
