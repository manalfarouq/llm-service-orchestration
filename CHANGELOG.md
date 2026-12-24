# Changelog

Ce dépôt est un fork du [projet d'équipe](https://github.com/Doha-Mnzl/llm-service-orchestration). Ce fichier liste ce qui a changé ici depuis le rendu.

## 24 décembre 2026

### Ajouté

- Licence MIT, avec l'accord des trois auteurs, et guide de sécurité.
- README plus court, avec un schéma animé et les résultats du test de charge. Le détail est dans [docs/utilisation.md](docs/utilisation.md).
- Modèle de pull request, mise à jour mensuelle des actions GitHub.
- Les propositions en attente sont conservées dans le catalogue et survivent à un redémarrage de l'orchestrateur.
- Validation et refus avec un code d'accès personnel.
- CI : tests Python, React et application complète avec Docker Compose, versions figées.
- Schémas d'architecture (D2) : conteneurs, déploiement, états d'une décision. Voir [docs/architecture](docs/architecture/README.md).
- Décisions techniques dans [docs/adr](docs/adr).

### Corrigé

- Une réponse vide ou mal formée du LLM donne un message clair.
- L'analyse continue sans le service stocks et le signale.
- Un test masqué par un autre du même nom est de nouveau exécuté.
