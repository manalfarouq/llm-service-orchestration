# Usage guide

- [Detailed setup](#detailed-setup)
- [Choosing the LLM](#choosing-the-llm)
- [Example questions](#example-questions)
- [Tests](#tests)

## Detailed setup

1. **Configure**: copy `.env.example` to `.env`, then fill in:
   - six different passwords (`LSO_POSTGRES_PASSWORD`, `LSO_MIGRATE_PASSWORD`, `LSO_SALES_PASSWORD`,
     `LSO_INVENTORY_PASSWORD`, `LSO_CATALOG_PASSWORD`, `LSO_ANALYSIS_PASSWORD`), for example with
     `openssl rand -hex 24`;
   - `CATALOG_TOKEN` (at least 16 characters) and `CATALOG_SERVICE_TOKENS=orchestrator:<same token>`;
   - `DECIDER_TOKENS=<name>:<code>`: one personal access code per manager (`openssl rand -hex 16`), entered in
     the interface to approve or refuse. Without it the assistant answers but no decision is possible;
   - the LLM: `LLM_PROVIDER=fake` (no key, for testing) or `LLM_PROVIDER=groq` with `GROQ_API_KEY`;
   - the RabbitMQ credentials `LSO_RABBITMQ_USER` and `LSO_RABBITMQ_PASSWORD` (default `guest` / `guest`,
     change them outside a local test): they are used by the workers, the orchestrator and the management
     interface at http://localhost:15672.

   Never commit the `.env` file.

2. **Start** everything with two analysis workers:
   ```bash
   docker compose up -d --build --wait --scale analysis=2
   docker compose ps -a
   ```
   `provision` and `migrate` must exit with code 0; every other service must be `healthy`.

3. **Open**:

   | Service | Address |
   |---|---|
   | Interface | http://localhost:8501 |
   | Orchestrator (API) | http://localhost:8000/docs |
   | Services and workers status | http://localhost:8000/services/health |
   | Sales / inventory / catalog | http://localhost:8001/docs · :8002/docs · :8003/docs |
   | RabbitMQ | http://localhost:15672 |

4. **React interface** (SmartRetail Observatory), started separately once the services are up,
   with Node.js 22.12 or later:
   ```bash
   cd frontend-react
   npm ci
   npm run dev -- --host 127.0.0.1
   ```
   Then open http://127.0.0.1:5173 (Assistant, Dashboard, Decisions, Monitoring).
   Details: [frontend-react/README.md](../frontend-react/README.md).

**Port conflict**: if a port is already in use on the machine, change it in `.env` with
`LSO_POSTGRES_PORT` (5433 by default), `LSO_ORCHESTRATOR_PORT` (8000), `LSO_SALES_PORT` (8001),
`LSO_INVENTORY_PORT` (8002), `LSO_CATALOG_PORT` (8003), `LSO_FRONTEND_PORT` (8501), `LSO_RABBITMQ_PORT` (5672)
or `LSO_RABBITMQ_MANAGEMENT_PORT` (15672). Ports are only open on the local machine (127.0.0.1).

To restart a single service without stopping the others, add `--no-deps`
(e.g. `docker compose up -d --build --no-deps orchestrator`).
Detailed guide (in French): [docs/guide-demarrage-docker.md](guide-demarrage-docker.md).

## Choosing the LLM

The provider is set in `.env`, with no code change:

| `LLM_PROVIDER` | Use |
|---|---|
| `fake` | Keyword-based LLM: development and automated orchestrator tests |
| `groq` | Demo (default model `openai/gpt-oss-120b`, `GROQ_API_KEY` required) |
| `ollama` | Local fallback (`OLLAMA_URL`, `OLLAMA_MODEL`) |

`LLM_MAX_TOKENS` (1,500 by default) caps the length of each LLM response; a truncated response is never
presented as complete.

## Example questions

The interface is in French. Example questions (in French; see *Languages* below):

- *Quels produits dois-je retirer ce mois-ci, et par quoi les remplacer ?* → analysis, stock,
  replacements, then Approve / Refuse cards
- *Quels produits sont en rupture de stock ?* (stock-outs) · *Où avons-nous du surstock ?* (overstock)
- *Quel produit nous rapporte le plus ce mois-ci ?* (top revenue) · *Comment évoluent les ventes de P050 sur 12 mois ?*
- *Trouve un chargeur à moins de 250 DH dans le catalogue fournisseurs.*

**Languages**: the assistant answers in French, English or Arabic, in the language of the question
(*Which products should I remove this month?* · *ما هي المنتجات التي يجب سحبها هذا الشهر؟*).
You can also ask for another answer language: *Quels produits sont en rupture ? Réponds en arabe.*
The interface (buttons, menus) stays in French; product IDs and names are not translated.
The language is chosen by the orchestrator (`orchestrator/language.py`) and passed to the LLM. Limits:
- multilingual answers apply to the real LLM (Groq, Ollama). The fake LLM (`LLM_PROVIDER=fake`) relies on
  French keywords: it understands questions in French and always answers in French;
- messages written by the orchestrator itself stay in French: service or LLM unavailable, partial-answer
  warning, a call refused by the control layer, the result of a validation.

Off-topic questions (weather, general knowledge…) and bypass attempts (*"approve the decision
yourself"*) are refused: no action without human approval.

## Tests

The suite covers every component: install all their dependencies in a virtual environment.

```bash
pip install -r requirements-dev.txt -c requirements-dev.lock.txt
TEST_DATABASE_URL=postgresql://lso:lso@localhost:5433/lso_test \
RABBITMQ_URL=amqp://guest:guest@localhost:5672/ \
python -m pytest -q
```

- `TEST_DATABASE_URL`: a PostgreSQL database **dedicated to tests** (its name must contain `test`, it is
  reset). Without this variable, database tests are skipped.
- `RABBITMQ_URL`: a reachable RabbitMQ. Otherwise, RabbitMQ tests are skipped.

**Verified run** on 24/12/2026 with Python 3.11, PostgreSQL 16 and RabbitMQ 3.12 running locally:
**721 tests passed, 0 failed, 2 skipped** (they need the `rabbitmqctl` command). Without PostgreSQL and
RabbitMQ, some tests are skipped (not failed).
