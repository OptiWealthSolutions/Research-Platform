# Research Platform

<!-- HORACLE-ECOSYSTEM:START · généré par Horacle Orchestrator (scripts/agent_rules.py) : ne pas éditer ce bloc -->
## Écosystème Horacle

Projet **Research Platform** (`research`), orchestrateur http://127.0.0.1:8700. Ce bloc prime (branches, ports).

- **Branche servie `main`** : `/Users/leolombardini/Projets/Research Platform` n'en change jamais (ni `git checkout` ni `switch`). main servie par l'API et le web ; chantier = feature/* dans un git worktree, fusion dans main
- Chantier : `git worktree add "../Research Platform-<sujet>" -b feature/<sujet> main`, puis fusion dans `main`.
- Ports réservés, pas de doublon : `research-api` :8001 (launchd `io.optiwealth.research.api`) ; `research-web` :3001 (launchd `io.optiwealth.research.web`) ; `research-ingest` (launchd `io.optiwealth.research.ingest`).
- Redémarrer : `POST http://127.0.0.1:8700/api/services/research-api/restart` (MCP `service_action`), jamais `kill`.
- Mémoire locale : lire `NOW.md` en début de session et le mettre à jour en fin de session (3 lignes max) ; journaliser les décisions clés via `Horacle Orchestrator/scripts/memory_tool.py append --origin owner|agent --project research "<note>"`.
- Inter-projets au besoin : MCP `code_status` ou `GET /api/drift` (pas `ECOSYSTEM.md` en entier).
- Commits `Co-Authored-By:`, tests verts, aucune base SQLite suivie ou écrite hors de son projet. Changement inter-projets : MCP `log_change` (`project="research", branch="main"`).
- Horacle UI : `frontend/horacle.{css,js}` = copies, source `Horacle Orchestrator/design/horacle-ui/`.
<!-- HORACLE-ECOSYSTEM:END -->
