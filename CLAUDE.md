# Research Platform — instructions des agents

<!-- HORACLE-ECOSYSTEM:START · généré par Horacle Orchestrator (scripts/agent_rules.py) : ne pas éditer ce bloc -->
## Écosystème Horacle : branche, ports, journal

Projet **Research Platform** (`research`), piloté par Horacle Orchestrator (http://127.0.0.1:8700). Ce bloc prime pour les branches et les ports.

- **Branche servie : `main`** (ne pas quitter cette branche dans `/Users/leolombardini/Projets/Research Platform`). Règle : main servie par l'API et le web ; chantier = feature/* dans un git worktree, fusion dans main
- **Chantier** : `git worktree add "../Research Platform-<sujet>" -b feature/<sujet> main`, puis fusionner dans `main`. **Jamais `git checkout`/`git switch` dans le dossier principal.**
- **Ports réservés** (ne pas lancer de doublon) :
  - `research-api` · :8001 · launchd `io.optiwealth.research.api`
  - `research-web` · :3001 · launchd `io.optiwealth.research.web`
  - `research-ingest` · launchd `io.optiwealth.research.ingest`
- **Redémarrage serveur** : `POST http://127.0.0.1:8700/api/services/research-api/restart` (ou MCP `service_action`), jamais `kill`.
- **État inter-projets** (si nécessaire) : `curl -s http://127.0.0.1:8700/api/drift` ou MCP `code_status` (éviter de charger `ECOSYSTEM.md` en entier).
- **Git & journal** : commits avec `Co-Authored-By:`, tests verts, aucune base SQLite suivie/écrite par un autre projet ; noter les changements inter-projets via MCP `log_change` ou `POST http://127.0.0.1:8700/api/changes/note` (`project="research", branch="main"`).
- **Horacle UI** : `frontend/horacle.{css,js}` = copies ; éditer uniquement dans `Horacle Orchestrator/design/horacle-ui/`.
<!-- HORACLE-ECOSYSTEM:END -->
