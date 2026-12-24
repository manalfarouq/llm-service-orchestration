# 2. RabbitMQ pour l'analyse, REST pour le reste

- Statut : accepté
- Date : rédigé le 24 décembre 2026, d'après le code du projet

## Contexte

Lire une vente ou un stock est immédiat. L'analyse des produits peu performants est plus lourde, et plusieurs demandes peuvent arriver en même temps.

## Alternatives

- Tout appeler en REST : plus simple, mais une analyse longue bloque l'orchestrateur et une panne du worker perd la tâche.
- Tout passer par la file : inutile pour des lectures immédiates.

## Décision

L'orchestrateur appelle les ventes, les stocks et le catalogue en REST. Il envoie les analyses dans une file RabbitMQ, traitée par un ou plusieurs workers.

## Conséquences

- La capacité augmente en ajoutant des workers : 8,2 requêtes par seconde avec un worker, 21,9 avec trois ([test de charge](../load-test-results.md)).
- Si un worker tombe, RabbitMQ redonne sa tâche à un autre. Un `correlation_id` évite de calculer deux fois le même résultat.
- Il y a un service de plus à installer et à surveiller.
