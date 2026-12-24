# Intelligent service orchestration with an LLM

[![CI](https://github.com/manalfarouq/llm-service-orchestration/actions/workflows/ci.yml/badge.svg)](https://github.com/manalfarouq/llm-service-orchestration/actions/workflows/ci.yml)
[![Python 3.11](https://img.shields.io/badge/Python-3.11-3776AB)](https://www.python.org/)
[![MIT licence](https://img.shields.io/badge/licence-MIT-4F5B6B)](LICENSE)

**Removing a product from a catalog means checking sales, stock and replacements. This assistant prepares the decision, a person makes it.**

[Version française](README.md) · [Demo video](https://drive.google.com/file/d/1uj1bVmmRvaTZRT3cYw0Q8qAJhDo_Xy_T/view) · [Report (PDF, French)](docs/rapport.pdf)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/workflow-en-dark.svg">
  <img src="docs/assets/workflow-en-light.svg" alt="Animation: the manager asks a question, the LLM asks for a tool, the orchestrator checks it, workers analyse, services answer, then the manager approves or rejects the proposal.">
</picture>

## Overview

A stock and catalog assistant for a computer accessories shop. The principle: **the LLM plans, the orchestrator checks and executes, a human approves.**

- **The LLM picks from 8 tools.** It never reaches the database and never writes SQL.
- **The orchestrator checks every call**: allowed tool, valid arguments, limited number of calls.
- **Nothing is decided without a person.** Every choice, approved or rejected, is saved with its author and date. The product record is not changed automatically.
- **French, English or Arabic**: the answer follows the language of the question.

Team project of a Master 1 in Data Analytics and AI, 2026: [who did what](#team).

## Demo

![The assistant proposes a replacement and waits for a click on Valider (approve) or Refuser (reject)](docs/partie3/captures/demo/05-simule-proposition.png)

*"Which products should I remove this month?"*, with fictional data. The interface is in French. [Watch the video](https://drive.google.com/file/d/1uj1bVmmRvaTZRT3cYw0Q8qAJhDo_Xy_T/view) or read [more example questions](docs/usage-en.md#example-questions).

## Architecture

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/architecture/container-en-dark.svg">
  <img src="docs/architecture/container-en-light.svg" alt="The manager uses the React or Streamlit interface. The orchestrator talks to the LLM over HTTPS, calls the sales, inventory and catalog services over HTTP, and sends analyses to the workers through RabbitMQ. Services and workers use PostgreSQL.">
</picture>

| Component | Role |
|---|---|
| **Interfaces** ([React](frontend-react/README.md), Streamlit) | Chat, Approve and Reject cards, dashboard |
| **[Orchestrator](orchestrator/README.md)** | LLM loop, checks, execution, retries |
| **Sales, inventory, catalog** | REST APIs; the catalog keeps the decisions |
| **[Analysis workers](services/analysis/README.md)** | Underperforming products and replacements, over RabbitMQ |
| **PostgreSQL** | One least-privilege role per service |

[All views](docs/architecture/README.md) (in French): deployment, request sequence, decision states.

## Quick start

You need Docker with Compose V2.

```bash
git clone https://github.com/manalfarouq/llm-service-orchestration.git
cd llm-service-orchestration
cp .env.example .env        # then set the passwords and tokens
docker compose up -d --build --wait --scale analysis=2
```

The interface runs on http://localhost:8501 and the API on http://localhost:8000/docs. `LLM_PROVIDER=fake` is enough to try it without a key.

The [usage guide](docs/usage-en.md) covers every variable, the React interface, the ports and the choice of LLM.

## Results

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/charge-en-dark.svg">
  <img src="docs/assets/charge-en-light.svg" alt="Load test: throughput goes from 8.2 to 15.5 then 21.9 requests per second with one, two and three workers. p95 latency goes from 569 to 272 then 250 milliseconds.">
</picture>

| Measure | Result |
|---|---|
| Automated tests | **721 passed**, 0 failed, 2 skipped (they need `rabbitmqctl`) |
| Right tool chosen by the LLM, 30 questions | Groq **25/30**, fake LLM 12/30 ([details](tests/evaluation/results/summary.md)) |
| Full removal question with Groq | 3 to 4 s, 4 LLM calls |
| Docker failure scenarios | All passed ([report](docs/phase-3-fiabilite-docker.md)) |

Tool choice was measured before a prompt rule and the proposal check were added. [Load test method](docs/load-test-results.md) (in French).

## Engineering decisions

| Decision | Why |
|---|---|
| [The LLM plans, a human approves](docs/adr/0001-le-llm-planifie-l-humain-valide.md) | An LLM mistake gives a bad proposal at worst |
| [RabbitMQ for analysis, REST for the rest](docs/adr/0002-file-d-attente-pour-l-analyse.md) | Capacity grows by adding workers |

### When something fails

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

## Testing and quality

On every push, [GitHub Actions](.github/workflows/ci.yml) runs the Python tests with PostgreSQL and RabbitMQ, the React tests, then the full application: proposal, orchestrator restart, approval, inventory service stopped.

[Run the tests locally](docs/usage-en.md#tests).

## Limits

- The LLM does not always pick the right tool: 5 mistakes out of 30 questions.
- The load test covers the analysis queue only, without orchestrator or LLM.
- The interface and the orchestrator's own messages stay in French.
- The data provided is fictional.

## Documentation

Most documents are in French. [Report](docs/rapport.pdf) · [Presentation](docs/soutenance/Orchestration%20intelligente%20de%20services%20par%20un%20LLM.pdf) · [API](docs/api.md) · [Data and interface](docs/partie3/README.md) · [Docker reliability](docs/phase-3-fiabilite-docker.md) · [PostgreSQL isolation](docs/phase-4-isolation-postgresql.md) · [LLM evaluation](tests/evaluation/README.md) · [All documents](docs/README.md) · [Changes in this fork](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

## Team

| Member | GitHub | Part |
|---|---|---|
| Doha Mounazil (team lead) | [@Doha-Mnzl](https://github.com/Doha-Mnzl) | **Part 2 — Orchestrator and LLM**: LLM → check → execute loop, allowed tools, human approval, RabbitMQ client, failure handling, LLM evaluation, sequence diagram, report |
| Manal Farouqi | [@manalfarouq](https://github.com/manalfarouq) | **Part 3 — Data, services and interface**: database, data generator, sales, inventory and catalog services, Streamlit and React interfaces; Docker hardening, reliability tests and demo video |
| Zakaria Maghouri | [@ZakariaMaghouri](https://github.com/ZakariaMaghouri) | **Part 1 — Infrastructure, analysis and reliability**: RabbitMQ analysis workers, Docker Compose, failure scenarios, load tests, deployment diagram and presentation |

Each feature was developed on its own branch and merged into `develop` through a pull request reviewed by
another team member.

## Licence

[MIT](LICENSE) © 2026 Doha Mounazil, Zakaria Maghouri and Manal Farouqi.
