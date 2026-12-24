# Architecture

Quatre vues, une question chacune.

| Vue | Question |
|---|---|
| [Conteneurs](#conteneurs) | De quoi le système est-il fait ? |
| [Déploiement](#déploiement) | Où tourne chaque conteneur, et qui peut parler à qui ? |
| [Séquence](../diagrams/sequence.md) | Que se passe-t-il entre une question et une décision ? |
| [États d'une décision](#états-dune-décision) | Quand une décision est-elle définitive ? |

Contour violet : LLM et son contrôle. Bleu : services. Vert : données et messages. Orange : validation humaine. Tirets : élément externe, ou échange asynchrone.

## Conteneurs

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="container-dark.svg">
  <img src="container-light.svg" alt="Le responsable utilise les interfaces React ou Streamlit. L'orchestrateur échange avec le LLM en HTTPS, appelle les services ventes, stocks et catalogue en HTTP et confie les analyses aux workers par RabbitMQ. Les services et les workers lisent PostgreSQL.">
</picture>

Les interfaces lisent directement les services pour leurs tableaux de bord, en lecture seule. Toute écriture passe par l'orchestrateur.

## Déploiement

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="deployment-dark.svg">
  <img src="deployment-light.svg" alt="Dans Docker Compose, le frontend est sur api_network, RabbitMQ sur broker_network et PostgreSQL sur db_network. L'orchestrateur, les services métier et les workers sont reliés à deux ou trois réseaux.">
</picture>

Aucun conteneur du réseau `api_network` seul ne peut joindre PostgreSQL ou RabbitMQ. Détails : [deployment-diagram.md](../deployment-diagram.md).

## États d'une décision

```mermaid
stateDiagram-v2
    direction LR
    state "En attente (pending)" as pending
    state "Validée (approved)" as approved
    state "Refusée (refused)" as refused
    state "Annulée (cancelled)" as cancelled
    [*] --> pending: proposition de l'orchestrateur
    pending --> approved: POST /decisions/id/approve
    pending --> refused: POST /decisions/id/refuse
    pending --> cancelled: POST /decisions/id/cancel
    approved --> [*]
    refused --> [*]
    cancelled --> [*]
```

Les trois derniers états sont définitifs : une autre transition répond 409. L'interface propose seulement Valider et Refuser. Chaque changement est écrit dans `catalog.decision_events`.

## Décisions techniques

- [Le LLM planifie, l'humain valide](../adr/0001-le-llm-planifie-l-humain-valide.md)
- [Une file d'attente pour l'analyse](../adr/0002-file-d-attente-pour-l-analyse.md)

## Modifier un schéma

Les sources sont les fichiers `.d2`. Après une modification, lancer `./render.sh` ([D2](https://d2lang.com) 0.7). Icônes : [Lucide](https://lucide.dev) (ISC) et [Simple Icons](https://simpleicons.org) (CC0).
