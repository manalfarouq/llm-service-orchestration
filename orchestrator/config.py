"""Configuration de l'orchestrateur, lue depuis les variables d'environnement.

Tout se règle sans toucher au code :
    LLM_PROVIDER=fake|groq|ollama
    USE_MOCK_SERVICES=true|false
    FAIL_SERVICES=inventory,catalog   (simule des pannes en mode mock)
"""

import logging
import os
import re

log = logging.getLogger("orchestrator.config")
MIN_CODE_LENGTH = 16
_CODE = re.compile(r"[A-Za-z0-9._~+/=-]+")


def parse_decider_tokens(raw: str) -> dict[str, str]:
    """« nom:code,nom2:code2 » → {nom: code}. Une entrée invalide est ignorée et signalée, sans jamais
    écrire le code dans les journaux."""
    deciders: dict[str, str] = {}
    for position, entry in enumerate(raw.split(","), 1):
        if not entry.strip():
            continue
        name, separator, code = (part.strip() for part in entry.partition(":"))
        if not separator or not 1 <= len(name) <= 100:
            cause = "format attendu « nom:code »"
        elif len(code) < MIN_CODE_LENGTH or not _CODE.fullmatch(code):
            cause = f"code de moins de {MIN_CODE_LENGTH} caractères ou caractère non autorisé"
        elif name in deciders:
            cause = "nom déjà déclaré"
        else:
            deciders[name] = code
            continue
        log.warning("DECIDER_TOKENS : entrée %d ignorée (%s)", position, cause)
    codes = list(deciders.values())
    if len(set(codes)) != len(codes):  # un code partagé rendrait l'identité ambiguë
        log.warning("DECIDER_TOKENS : code partagé par plusieurs personnes, entrées ignorées")
    return {name: code for name, code in deciders.items() if codes.count(code) == 1}


def _bool(name: str, default: str) -> bool:
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes", "oui")


def _list(name: str) -> set[str]:
    raw = os.getenv(name, "")
    return {x.strip() for x in raw.split(",") if x.strip()}


class Settings:
    def __init__(self) -> None:
        # --- LLM ---
        self.llm_provider = os.getenv("LLM_PROVIDER", "fake").lower()
        self.llm_timeout = float(os.getenv("LLM_TIMEOUT", "30"))
        self.llm_retries = int(os.getenv("LLM_RETRIES", "2"))
        self.groq_api_key = os.getenv("GROQ_API_KEY", "")
        self.groq_model = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")  # llama-3.3-70b retiré par Groq (août 2026)
        self.groq_url = os.getenv("GROQ_URL", "https://api.groq.com/openai/v1")
        # Modèles « gpt-oss » : effort de raisonnement (low|medium|high). « low » réduit fortement la
        # latence et les jetons consommés (limite par minute de l'offre gratuite Groq). Vide = défaut du modèle.
        self.llm_reasoning_effort = os.getenv("LLM_REASONING_EFFORT", "low").lower()
        # Longueur maximale d'une réponse du LLM. Sans elle, Groq réserve une grande longueur de
        # réponse par requête dans sa limite de jetons par minute (offre gratuite : 8 000), d'où des
        # refus 429 alors que peu de jetons ont réellement été consommés. 0 = pas de limite envoyée.
        self.llm_max_tokens = int(os.getenv("LLM_MAX_TOKENS", "1500"))
        self.ollama_url = os.getenv("OLLAMA_URL", "http://localhost:11434/v1")
        self.ollama_model = os.getenv("OLLAMA_MODEL", "llama3.1")

        # --- Services ---
        self.use_mock_services = _bool("USE_MOCK_SERVICES", "true")
        self.fail_services = _list("FAIL_SERVICES")
        self.service_urls = {
            "sales": os.getenv("SALES_URL", "http://localhost:8001"),
            "inventory": os.getenv("INVENTORY_URL", "http://localhost:8002"),
            "catalog": os.getenv("CATALOG_URL", "http://localhost:8003"),
        }
        self.rabbitmq_url = os.getenv("RABBITMQ_URL", "amqp://guest:guest@localhost:5672/")
        # Jeton de service pour écrire les décisions dans le catalogue (Authorization: Bearer).
        # Doit correspondre à l'entrée « orchestrator:<jeton> » de CATALOG_SERVICE_TOKENS côté catalogue.
        self.catalog_token = os.getenv("CATALOG_TOKEN", "")

        # Responsables autorisés à valider ou refuser : « nom:code,nom2:code2 » (voir auth.py).
        self.decider_tokens = parse_decider_tokens(os.getenv("DECIDER_TOKENS", ""))

        # --- Contrôle et fiabilité ---
        self.http_timeout = float(os.getenv("HTTP_TIMEOUT", "5"))
        # Une analyse appelle plusieurs services REST : délai plus long pour chaque tâche RabbitMQ.
        self.analysis_timeout = float(os.getenv("ANALYSIS_TIMEOUT", "15"))
        self.max_retries = int(os.getenv("MAX_RETRIES", "2"))
        self.max_tool_calls = int(os.getenv("MAX_TOOL_CALLS", "15"))
        self.max_llm_steps = int(os.getenv("MAX_LLM_STEPS", "15"))


settings = Settings()
