# 1. Le LLM planifie, l'orchestrateur exécute, un humain valide

- Statut : accepté
- Date : rédigé le 24 décembre 2026, d'après le code du projet

## Contexte

L'assistant propose de retirer des produits du catalogue. Un LLM peut inventer un produit, mal remplir un appel ou obéir à une instruction cachée dans une question.

## Alternatives

- Laisser le LLM appliquer sa décision : plus rapide, mais une erreur toucherait le catalogue.
- Laisser le LLM écrire du SQL : plus souple, mais impossible à contrôler avant l'exécution.

## Décision

- Le LLM choisit parmi 8 outils autorisés. Il n'accède jamais à la base de données et n'écrit jamais de SQL.
- L'orchestrateur vérifie chaque appel : outil connu, arguments valides, nombre d'appels limité.
- Une proposition n'est enregistrée comme décidée que si une personne clique sur Valider ou Refuser, avec son code d'accès. Le nom du décideur vient du code, pas de la requête.

## Conséquences

- Une erreur du LLM donne au pire une mauvaise proposition, jamais une action.
- Le fournisseur (Groq, Ollama ou faux LLM) se change sans toucher au code.
- L'assistant ne peut rien faire sans une personne disponible pour valider.
- Le LLM choisit le bon outil pour 25 questions sur 30 avec Groq : le contrôle reste nécessaire.
