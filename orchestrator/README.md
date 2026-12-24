# Orchestrateur

Microservice central (FastAPI) : reçoit les demandes, dialogue avec le LLM, contrôle les actions et appelle les services.

*Central microservice (FastAPI): receives requests, talks to the LLM, controls actions and calls the services.*

## Fichiers

| Fichier | Rôle |
|---|---|
| `main.py` | Routes de l'API (`/health`, `/chat`, `/tools`, `/actions/...`, `/services/health`) |
| `agent.py` | Boucle LLM → contrôle → exécution, validation humaine, gestion des pannes |
| `evidence.py` | Contrôle qu'une proposition s'appuie sur les résultats des outils |
| `proposals.py` | Propositions en attente et décisions, conservées par le catalogue |
| `auth.py` | Code d'accès du responsable qui valide ou refuse |
| `tools.py` | Liste blanche des outils et validation des arguments (pydantic) ; formes courtes corrigées (`P5` → `P005`), doublons retirés |
| `llm.py` | Faux LLM, Groq et Ollama, interchangeables par `LLM_PROVIDER` ; reprises (429, appel mal formé, réponse tronquée) |
| `language.py` | Langue de réponse (français, anglais, arabe) choisie par l'orchestrateur |
| `executor.py` | Appels aux services : timeout, 2 reprises |
| `rpc.py` | Client RabbitMQ du service d'analyse : requête/réponse par messagerie asynchrone (`reply_to` + `correlation_id`, tâches persistantes qui expirent) |
| `mock_services.py` | Faux services pour avancer sans les parties 1 et 3 |
| `config.py` | Réglages par variables d'environnement |

## Lancer (depuis la racine du dépôt)

```bash
source venv/Scripts/activate        # Git Bash sous Windows
pip install -r orchestrator/requirements.txt
uvicorn orchestrator.main:app --reload --port 8000
```
Ouvrir http://127.0.0.1:8000/docs et tester `POST /chat` avec
`{"message": "Quels produits dois-je retirer ce mois-ci, et par quoi les remplacer ?"}`.

## Réglages utiles

| Variable | Valeurs | Défaut |
|---|---|---|
| `LLM_PROVIDER` | `fake`, `groq`, `ollama` | `fake` |
| `GROQ_API_KEY` | clé Groq (ne jamais la commiter : fichier `.env`) | — |
| `GROQ_MODEL` | modèle Groq | `openai/gpt-oss-120b` |
| `LLM_MAX_TOKENS` | longueur maximale d'une réponse du LLM (une réponse tronquée est relancée avec une limite doublée, au plus 4 096) | `1500` |
| `LLM_REASONING_EFFORT` | effort de raisonnement des modèles gpt-oss sur Groq | `low` |
| `LLM_TIMEOUT`, `LLM_RETRIES` | délai d'un appel au LLM (s) et nombre de reprises | `30`, `2` |
| `OLLAMA_URL`, `OLLAMA_MODEL` | serveur et modèle Ollama | `http://localhost:11434/v1`, `llama3.1` |
| `USE_MOCK_SERVICES` | `true` / `false` | `true` |
| `CATALOG_TOKEN` | jeton de service de l'orchestrateur ; même valeur que `orchestrator:<jeton>` dans `CATALOG_SERVICE_TOKENS` du catalogue (fichier `.env`, jamais commité) | vide |
| `DECIDER_TOKENS` | responsables autorisés : `nom:code,nom2:code2`, code de 16 caractères au moins (fichier `.env`, jamais commité) | vide : aucune décision possible |
| `FAIL_SERVICES` | ex. `inventory,analysis` : simule des pannes | vide |
| `MAX_RETRIES`, `HTTP_TIMEOUT`, `MAX_TOOL_CALLS`, `MAX_LLM_STEPS` | | `2`, `5`, `15`, `15` |
| `RABBITMQ_URL` | adresse de RabbitMQ (service d'analyse) | `amqp://guest:guest@localhost:5672/` |
| `ANALYSIS_TIMEOUT` | délai d'une tâche d'analyse, en secondes | `15` |

Exemple de panne simulée : `FAIL_SERVICES=inventory uvicorn orchestrator.main:app --port 8000`

## Langue de réponse

`language.py` choisit la langue avant chaque question et la transmet au LLM dans un message système :
1. demande explicite (« réponds en arabe », « answer in English », « أجب بالفرنسية ») ;
2. sinon, question en alphabet arabe → arabe ;
3. sinon, mots courants anglais → anglais ;
4. sinon, français.

Seul le vrai LLM (Groq, Ollama) applique cette consigne : le faux LLM comprend et répond en français.
Les messages écrits par l'orchestrateur lui-même (pannes, avertissements, résultat d'une validation)
restent en français. Les identifiants et noms de produits ne sont jamais traduits.

## Validation humaine et contrat du catalogue

Une proposition du LLM (`record_decision`) n'est acceptée que si elle s'appuie sur les résultats de la même
demande (`evidence.py`) : produit renvoyé par un outil, et remplaçant trouvé pour ce produit. À la fin de
l'analyse, elle est enregistrée dans le catalogue au statut `pending` (`POST /decisions`, `Idempotency-Key:
<action_id>`). L'orchestrateur ne garde rien en mémoire : une proposition survit à son redémarrage.
Si le catalogue ne peut pas l'enregistrer, la réponse le dit et la proposition n'est pas affichée.

`POST /actions/{action_id}/decision` avec `Authorization: Bearer <code d'accès>` et `{"approved": true|false}`.

- Le nom du responsable vient de son code (`DECIDER_TOKENS`, `auth.py`), jamais du corps de la requête ni du
  LLM. Code absent ou inconnu : `401`. Champ `decided_by` ajouté à la requête : `422`.
- La proposition passe à `approved` ou `refused` dans le catalogue (`/decisions/{id}/approve` ou `/refuse`) :
  les refus sont aussi conservés.
- Réponses : `executed` (validée), `refused` (refusée), `failed` (catalogue en panne ou refus HTTP :
  `catalog_status` = 401, 409…). Un double clic de la même personne renvoie la décision déjà prise ; un autre
  verdict ou une autre personne reçoit `409`. Si le catalogue est en panne, la proposition y reste en attente.

## Service d'analyse (RabbitMQ)

`find_underperforming_products` et `find_replacements` sont envoyés aux workers par RabbitMQ (files
durables `analysis.underperforming` et `analysis.replacements`, format dans `docs/api.md`). C'est le
modèle requête/réponse de la messagerie asynchrone (et non un RPC classique de type RMI ou CORBA) :
l'orchestrateur publie une tâche, un worker libre la prend, et la réponse revient dans une file dédiée.

- `find_replacements` accepte `product_ids` (1 à 10) : une tâche par produit, en parallèle, sur tous les workers ;

- chaque tâche porte `reply_to` (file de réponse de l'orchestrateur) et un `correlation_id` unique,
  réutilisé à chaque reprise : le worker reconnaît une tâche déjà traitée (idempotence) ;
- elle expire après `ANALYSIS_TIMEOUT` : une tâche encore en file d'attente à ce moment est supprimée
  par RabbitMQ et ne sera pas traitée plus tard. L'expiration n'interrompt pas une tâche déjà prise par
  un worker : sa réponse tardive est ignorée si la demande a été abandonnée, ou sert de réponse à la
  reprise en cours (même `correlation_id`, même résultat grâce à l'idempotence) ;
- pas de réponse à temps : 2 reprises, puis arrêt de l'analyse avec un message clair ;
- réponse d'erreur du worker (`{"status": "error", "message": …}`) ou hors contrat (pas de `items` /
  `candidates`) : arrêt immédiat, sans reprise ;
- `GET /services/health` indique le nombre de workers abonnés : `up (2 workers)`, `no worker` ou `down (RabbitMQ)`.

## Tests

Depuis la racine du dépôt (voir le README principal pour l'installation complète) :

```bash
pytest -v                     # sans PostgreSQL ni RabbitMQ, les tests concernés sont ignorés
docker run -d --name rabbitmq -p 5672:5672 -p 15672:15672 rabbitmq:3-management   # pour les lancer
```
