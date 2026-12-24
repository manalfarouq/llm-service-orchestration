# Sécurité

Signale un problème en privé avec **Security → Report a vulnerability** sur GitHub, sans ouvrir d'issue publique.

Seule la dernière version de `main` est maintenue.

## Limites connues

- Les lectures (ventes, stocks, catalogue, conversations) ne demandent pas de compte. Les ports ne sont ouverts que sur la machine locale : ne mets pas la pile en ligne telle quelle.
- Valider ou refuser demande un code d'accès personnel (`DECIDER_TOKENS`).
- RabbitMQ garde `guest` / `guest` tant que `LSO_RABBITMQ_USER` et `LSO_RABBITMQ_PASSWORD` ne sont pas changés.
- Une question peut tenter de détourner le LLM. Il ne peut demander que 8 outils, contrôlés un par un, et ne peut rien valider.
