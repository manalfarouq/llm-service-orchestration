# Intelligent Service Orchestration Using an LLM

> 🇫🇷 Version française (principale) : [README.md](README.md)

**Project 6 — Distributed Systems course (Master 1 in Data Analytics and AI, 2026)**

A stock and catalogue management assistant for an e-commerce site selling computer accessories
(chargers, cables, keyboards, mice, earphones…). The manager asks a question in natural language, for
example *"Which products should I remove this month, and what should replace them?"*. The application
finds underperforming products from sales data, checks the stock, proposes replacement products, then
lets the manager **approve or refuse** each decision.

**Principle: the LLM plans, the orchestrator checks and executes, a human approves.**

- The LLM understands the request, chooses the tools and explains the results. It never accesses the
  database and never writes SQL.
- The orchestrator checks every action (allowed tool, valid arguments, limited number of calls), calls
  the services and handles failures.
- No decision is applied without human approval: the manager clicks "Valider" (approve) or "Refuser"
  (refuse) and enters their name. **Both approved and refused** decisions are recorded in the catalog's
  audit log, with the decision-maker's name and the date. An approved decision is recorded and
  audited, but it does not automatically change the product record in the catalog.

## Deliverables

| Deliverable | Link |
|---|---|
| Report (PDF, French, 19 pages) | [docs/rapport.pdf](docs/rapport.pdf) |
| Defense presentation (PDF, French) | [docs/soutenance/](docs/soutenance/) · [open](docs/soutenance/Orchestration%20intelligente%20de%20services%20par%20un%20LLM.pdf) |
| Demo video | [Watch the video (Google Drive)](https://drive.google.com/file/d/1uj1bVmmRvaTZRT3cYw0Q8qAJhDo_Xy_T/view) |
| Deployment diagram | [docs/deployment-diagram.md](docs/deployment-diagram.md) |
| Load test results | [docs/load-test-results.md](docs/load-test-results.md) |
| Sequence diagram | [docs/diagrams/sequence.md](docs/diagrams/sequence.md) |

## Architecture

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/architecture/container-en-dark.svg">
  <img src="docs/architecture/container-en-light.svg" alt="The manager uses the React or Streamlit interface. The orchestrator talks to the LLM over HTTPS, calls the sales, inventory and catalog services over HTTP, and sends analyses to the workers through RabbitMQ. Services and workers use PostgreSQL.">
</picture>

More views in [docs/architecture](docs/architecture/README.md) (in French): deployment, request sequence and decision states.

| Component | Role |
|---|---|
| **Interfaces** (`frontend-react/`, `frontend/`) | Chat, call trace, Approve / Refuse cards, dashboard, system status |
| **Orchestrator** (`orchestrator/`) | LLM → check → execute loop, 8 allowed tools, human approval, retries and partial answers |
| **Sales, inventory, catalog** (`services/`) | REST APIs over the data; the catalog records decisions (token, idempotency, audit) |
| **Analysis** (`services/analysis/`) | RabbitMQ workers: underperforming products (score) and replacement search |
| **PostgreSQL** | One instance, one least-privilege role per service; `sales`, `inventory`, `catalog` schemas, analysis tables in `public` (rights reserved to the analysis role) |

Full sequence diagram: [docs/diagrams/sequence.md](docs/diagrams/sequence.md) (in French).

## Quick start (Docker)

Requirements: Docker Desktop (or Docker Engine) with Docker Compose V2.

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
   Details: [frontend-react/README.md](frontend-react/README.md).

**Port conflict**: if a port is already in use on the machine, change it in `.env` with
`LSO_POSTGRES_PORT` (5433 by default), `LSO_ORCHESTRATOR_PORT` (8000), `LSO_SALES_PORT` (8001),
`LSO_INVENTORY_PORT` (8002), `LSO_CATALOG_PORT` (8003), `LSO_FRONTEND_PORT` (8501), `LSO_RABBITMQ_PORT` (5672)
or `LSO_RABBITMQ_MANAGEMENT_PORT` (15672). Ports are only open on the local machine (127.0.0.1).

To restart a single service without stopping the others, add `--no-deps`
(e.g. `docker compose up -d --build --no-deps orchestrator`).
Detailed guide (in French): [docs/guide-demarrage-docker.md](docs/guide-demarrage-docker.md).

### Choosing the LLM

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

## Failure handling

| Failure | Behaviour |
|---|---|
| Inventory service down | The analysis goes on without stock levels: partial answer with a warning |
| Catalog service down | No replacement can be found: the analysis stops with a clear message. If it goes down just before saving, the proposal is reported as not saved |
| Orchestrator restarted | Pending proposals are kept in the catalog |
| Empty or malformed LLM reply | Clear error message; an invalid tool call is rejected and the LLM can correct itself |
| Sales or analysis service down | Analysis stopped, clear message, nothing made up |
| A worker crashes mid-task | RabbitMQ gives the task to another worker |
| RabbitMQ restarts | Workers and orchestrator reconnect automatically |
| LLM unavailable or Groq rate limit (429) | Retries with waiting, then a clear error message |
| Replayed analysis task | Same `correlation_id`: the worker returns the result already computed, no duplicate |

## Tests and results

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

On every push, [GitHub Actions](.github/workflows/ci.yml) runs these tests, the React interface tests, then the
full application with Docker Compose and the fake LLM: proposal, orchestrator restart, approval with an access
code, inventory service stopped (`scripts/smoke_test.py`).

| Measure | Result |
|---|---|
| LLM tool choice, 30 questions | Groq **25/30 (83 %)**, fake LLM 12/30 (40 %), measured before a prompt rule and the proposal check were added — [details](tests/evaluation/results/summary.md) |
| Load (tasks published directly to the `analysis.underperforming` queue, without orchestrator or LLM) | **216/216 requests succeeded**, i.e. 72 per configuration (1, 2 and 3 workers); throughput 8.2 → 15.5 → 21.9 req/s and p95 569 → 272 → 250 ms — [results](docs/load-test-results.md) |
| Docker failure scenarios | All passed — [report](docs/phase-3-fiabilite-docker.md) |
| Full removal question with Groq | About 3 to 4 s (4 LLM calls) |

## Documentation

- [Report](docs/rapport.pdf) · [Presentation](docs/soutenance/Orchestration%20intelligente%20de%20services%20par%20un%20LLM.pdf)
- [Orchestrator API contract](docs/api.md) · [Orchestrator README](orchestrator/README.md)
- [Data, services and interface (Part 3)](docs/partie3/README.md) · [Data model](docs/partie3/data-model.md)
- [Analysis service](services/analysis/README.md)
- [Docker reliability and performance](docs/phase-3-fiabilite-docker.md) · [PostgreSQL isolation](docs/phase-4-isolation-postgresql.md)
- [LLM evaluation](tests/evaluation/README.md)
- [Git workflow](CONTRIBUTING.md)

Most documents are in French.

## Repository structure

```
orchestrator/        Orchestrator (FastAPI): LLM loop, tools, checks, RabbitMQ client
services/
├── sales/           Sales service
├── inventory/       Inventory service
├── catalog/         Catalog service (secure decisions)
└── analysis/        Analysis workers (RabbitMQ)
data/                Migrations, PostgreSQL roles, fake data generator
frontend-react/      React interface (SmartRetail Observatory)
frontend/            Streamlit interface
tests/               Unit and integration tests, LLM evaluation
docs/                API contracts, diagrams, guides and reports
docker-compose.yml   Full deployment
```

## Team

| Member | GitHub | Part |
|---|---|---|
| Doha Mounazil (team lead) | [@Doha-Mnzl](https://github.com/Doha-Mnzl) | **Part 2 — Orchestrator and LLM**: LLM → check → execute loop, allowed tools, human approval, RabbitMQ client, failure handling, LLM evaluation, sequence diagram, report |
| Manal Farouqi | [@manalfarouq](https://github.com/manalfarouq) | **Part 3 — Data, services and interface**: database, data generator, sales, inventory and catalog services, Streamlit and React interfaces; Docker hardening, reliability tests and demo video |
| Zakaria Maghouri | [@ZakariaMaghouri](https://github.com/ZakariaMaghouri) | **Part 1 — Infrastructure, analysis and reliability**: RabbitMQ analysis workers, Docker Compose, failure scenarios, load tests, deployment diagram and presentation |

Each feature was developed on its own branch and merged into `develop` through a pull request reviewed by
another team member.
