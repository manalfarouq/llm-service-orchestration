"""H1 : aucune réinitialisation automatique ne peut effacer des décisions humaines."""

import psycopg
import pytest

from data import generate, migrate, verify
from tests.conftest import assert_test_database

pytestmark = pytest.mark.db

HUMAN_DECISION = """INSERT INTO catalog.decisions (product_id, action, reason, status, source, decided_by, decided_at,
                                                  recorded_by_client)
                    VALUES ('P001', 'keep', 'décision humaine réelle', 'approved', 'orchestrator', 'manal', now(),
                            'orchestrator') RETURNING decision_id"""


def _decisions(url):
    with psycopg.connect(url) as c:
        return c.execute("SELECT count(*) FROM catalog.decisions WHERE source <> 'seed'").fetchone()[0]


@pytest.fixture
def db_with_human_decision(migrated_db):
    generate.run(migrated_db, seed=42, reset=True, allow_data_loss=True, allow_decision_loss=True)
    with psycopg.connect(migrated_db) as c:
        c.execute(HUMAN_DECISION)
    return migrated_db


def test_reset_commands_refuse_to_erase_human_decisions(db_with_human_decision):
    with pytest.raises(migrate.MigrationError):
        migrate.reset(db_with_human_decision, allow_data_loss=True)
    with pytest.raises(generate.SeedError):
        generate.run(db_with_human_decision, seed=42, reset=True, allow_data_loss=True)
    assert migrate.main(["--database-url", db_with_human_decision, "--reset", "--allow-data-loss"]) == 1
    assert generate.main(["--database-url", db_with_human_decision, "--reset", "--allow-data-loss"]) == 1
    assert _decisions(db_with_human_decision) == 1


def test_restart_sequence_preserves_decisions_and_data(db_with_human_decision):
    """Commande de démarrage proposée pour Compose, rejouée comme après un redémarrage."""
    before = verify.fingerprint(db_with_human_decision)
    for _ in range(2):
        assert migrate.main(["--database-url", db_with_human_decision]) == 0
        assert generate.main(["--database-url", db_with_human_decision, "--if-empty"]) == 0
    assert _decisions(db_with_human_decision) == 1
    assert verify.fingerprint(db_with_human_decision) == before


def test_if_empty_seeds_a_blank_database(migrated_db):
    with psycopg.connect(migrated_db) as c:
        c.execute(f"TRUNCATE {', '.join(generate.TABLES)} RESTART IDENTITY CASCADE")
    assert generate.main(["--database-url", migrated_db, "--if-empty"]) == 0
    assert verify.check(migrated_db) == []


def test_explicit_opt_in_allows_reset(db_with_human_decision):
    generate.run(db_with_human_decision, seed=42, reset=True, allow_data_loss=True, allow_decision_loss=True)
    assert _decisions(db_with_human_decision) == 0


def test_seed_only_decisions_can_be_regenerated_without_opt_in(migrated_db):
    generate.run(migrated_db, seed=42, reset=True, allow_data_loss=True, allow_decision_loss=True)
    generate.run(migrated_db, seed=42, reset=True, allow_data_loss=True)  # uniquement des décisions de démonstration


@pytest.mark.parametrize("url", ["postgresql://lso:lso@localhost:5433/lso",
                                 "postgresql://lso:lso@localhost:5433/lso_dev"])
def test_test_suite_refuses_non_test_databases(url):
    with pytest.raises(pytest.UsageError):
        assert_test_database(url)


def _wait_until_blocked_on_a_lock(url, worker, timeout=60):
    """Synchronisation déterministe : attend qu'une autre session soit bloquée sur un verrou."""
    import time
    deadline = time.monotonic() + timeout
    with psycopg.connect(url, autocommit=True) as c:
        while time.monotonic() < deadline:
            if not worker.is_alive():
                return
            if c.execute("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
                         "AND wait_event_type = 'Lock' AND pid <> pg_backend_pid()").fetchone()[0]:
                return
            time.sleep(0.05)
    raise AssertionError("la réinitialisation n'a jamais attendu de verrou")


@pytest.mark.parametrize("reset", ["generate", "migrate"])
def test_decision_committed_during_reset_is_never_erased(db_with_human_decision, reset):
    """Course compte → effacement : une décision insérée pendant la réinitialisation doit bloquer celle-ci."""
    import threading

    url = db_with_human_decision
    with psycopg.connect(url) as c:
        c.execute("DELETE FROM catalog.decisions WHERE source <> 'seed'")  # décision sans événement d'audit
    writer = psycopg.connect(url)
    writer.execute(HUMAN_DECISION)                     # transaction ouverte, non validée
    outcome = {}

    def run_reset():
        try:
            if reset == "generate":
                generate.run(url, seed=42, reset=True, allow_data_loss=True)
            else:
                migrate.reset(url, allow_data_loss=True)
            outcome["result"] = "effacé"
        except (generate.SeedError, migrate.MigrationError) as e:
            outcome["result"] = type(e).__name__

    worker = threading.Thread(target=run_reset)
    worker.start()
    _wait_until_blocked_on_a_lock(url, worker)         # la réinitialisation attend un verrou (LOCK ou TRUNCATE)
    writer.commit()
    writer.close()
    worker.join(30)
    assert outcome["result"] in ("SeedError", "MigrationError")
    assert _decisions(url) == 1


@pytest.mark.parametrize("name", ["lso_latest", "contest_prod", "attestation"])
def test_test_database_guard_matches_a_whole_word(name):
    with pytest.raises(pytest.UsageError):
        assert_test_database(f"postgresql://lso:lso@localhost:5433/{name}")


@pytest.mark.parametrize("name", ["lso_test", "test_lso", "lso-test-2"])
def test_test_database_guard_accepts_test_names(name):
    assert_test_database(f"postgresql://lso:lso@localhost:5433/{name}")


# ---------- phase 2.4 : toute donnée des 3 schémas est protégée, pas seulement les décisions ----------

def _count(url, table):
    with psycopg.connect(url) as c:
        return c.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


@pytest.fixture
def seeded_without_human(migrated_db):
    generate.run(migrated_db, seed=42, reset=True, allow_data_loss=True, allow_decision_loss=True)
    return migrated_db


@pytest.fixture
def only_one_schema_filled(migrated_db):
    """Base migrée, vide, sauf une ligne de vente dans `sales` : le cas que l'ancien garde-fou ignorait."""
    with psycopg.connect(migrated_db) as c:
        c.execute(f"TRUNCATE {', '.join(generate.TABLES)} RESTART IDENTITY CASCADE")
        c.execute("INSERT INTO sales.product_ref VALUES ('P001', 'Câble', 'câbles')")
        c.execute("INSERT INTO sales.sale_lines (product_id, sold_on, quantity, unit_price, unit_cost) "
                  "VALUES ('P001', '2026-01-01', 1, 10, 5)")
    return migrated_db


def test_reset_of_seeded_data_requires_explicit_data_loss_consent(seeded_without_human):
    url = seeded_without_human
    before = verify.fingerprint(url)
    with pytest.raises(migrate.MigrationError, match="sales"):
        migrate.reset(url)
    with pytest.raises(generate.SeedError):
        generate.run(url, seed=42, reset=True)
    assert migrate.main(["--database-url", url, "--reset"]) == 1
    assert generate.main(["--database-url", url, "--reset"]) == 1
    assert verify.fingerprint(url) == before and _count(url, "sales.sale_lines") > 0


def test_only_sales_filled_reset_is_refused_and_data_kept(only_one_schema_filled):
    url = only_one_schema_filled
    with pytest.raises(migrate.MigrationError):
        migrate.reset(url)
    with pytest.raises(generate.SeedError):
        generate.run(url, seed=42, reset=True)
    assert _count(url, "sales.sale_lines") == 1


def test_only_inventory_filled_reset_is_refused_and_data_kept(migrated_db):
    with psycopg.connect(migrated_db) as c:
        c.execute(f"TRUNCATE {', '.join(generate.TABLES)} RESTART IDENTITY CASCADE")
        c.execute("INSERT INTO inventory.product_ref VALUES ('P001', 'Câble', 'câbles', 5)")
    with pytest.raises(migrate.MigrationError):
        migrate.reset(migrated_db)
    with pytest.raises(generate.SeedError):
        generate.run(migrated_db, seed=42, reset=True)
    assert _count(migrated_db, "inventory.product_ref") == 1


def test_unmanaged_table_in_a_service_schema_is_protected(migrated_db):
    with psycopg.connect(migrated_db) as c:
        c.execute(f"TRUNCATE {', '.join(generate.TABLES)} RESTART IDENTITY CASCADE")
        c.execute("CREATE TABLE sales.notes_manuelles (id int, texte text)")
        c.execute("INSERT INTO sales.notes_manuelles VALUES (1, 'saisie à la main')")
    try:
        with pytest.raises(migrate.MigrationError, match="notes_manuelles"):
            migrate.reset(migrated_db)
        with pytest.raises(generate.SeedError):
            generate.run(migrated_db, seed=42, reset=True)
        assert _count(migrated_db, "sales.notes_manuelles") == 1
    finally:
        with psycopg.connect(migrated_db) as c:
            c.execute("DROP TABLE sales.notes_manuelles")


def test_empty_database_resets_without_any_consent(migrated_db):
    with psycopg.connect(migrated_db) as c:
        c.execute(f"TRUNCATE {', '.join(generate.TABLES)} RESTART IDENTITY CASCADE")
    migrate.reset(migrated_db)
    migrate.migrate(migrated_db)
    generate.run(migrated_db, seed=42, reset=True)  # base vide : aucun accord requis
    assert verify.check(migrated_db) == []


def test_human_decisions_need_their_own_consent_even_with_data_loss_consent(db_with_human_decision):
    url = db_with_human_decision
    with pytest.raises(migrate.MigrationError, match="décision"):
        migrate.reset(url, allow_data_loss=True)
    migrate.reset(url, allow_data_loss=True, allow_decision_loss=True)
    migrate.migrate(url)
    assert _count(url, "catalog.decisions") == 0


def test_decision_consent_alone_does_not_authorize_erasing_other_data(seeded_without_human):
    with pytest.raises(migrate.MigrationError):
        migrate.reset(seeded_without_human, allow_decision_loss=True)
    with pytest.raises(generate.SeedError):
        generate.run(seeded_without_human, seed=42, reset=True, allow_decision_loss=True)
    assert _count(seeded_without_human, "sales.sale_lines") > 0


def test_if_empty_does_nothing_when_only_sales_is_filled(only_one_schema_filled):
    assert generate.main(["--database-url", only_one_schema_filled, "--if-empty"]) == 0
    assert _count(only_one_schema_filled, "sales.sale_lines") == 1
    assert _count(only_one_schema_filled, "catalog.products") == 0


def test_run_without_reset_refuses_when_only_sales_is_filled(only_one_schema_filled):
    with pytest.raises(generate.SeedError):
        generate.run(only_one_schema_filled, seed=42)
    assert _count(only_one_schema_filled, "sales.sale_lines") == 1


def test_sale_committed_during_reset_is_never_erased(seeded_without_human):
    """Course compte → effacement sur Sales : une vente validée pendant le reset le fait échouer."""
    import threading

    url = seeded_without_human
    with psycopg.connect(url) as c:
        c.execute(f"TRUNCATE {', '.join(generate.TABLES)} RESTART IDENTITY CASCADE")
        c.execute("INSERT INTO sales.product_ref VALUES ('P001', 'Câble', 'câbles')")
    writer = psycopg.connect(url)
    writer.execute("INSERT INTO sales.sale_lines (product_id, sold_on, quantity, unit_price, unit_cost) "
                   "VALUES ('P001', '2026-01-01', 1, 10, 5)")        # transaction ouverte, non validée
    outcome = {}

    def run_reset():
        try:
            migrate.reset(url)
            outcome["result"] = "effacé"
        except migrate.MigrationError as e:
            outcome["result"] = type(e).__name__

    worker = threading.Thread(target=run_reset)
    worker.start()
    _wait_until_blocked_on_a_lock(url, worker)
    writer.commit()
    writer.close()
    worker.join(30)
    assert outcome["result"] == "MigrationError"
    assert _count(url, "sales.sale_lines") == 1


def test_tables_constant_matches_real_tables_of_the_three_schemas(migrated_db):
    with psycopg.connect(migrated_db) as c:
        real = {f"{s}.{t}" for s, t in c.execute(
            "SELECT schemaname, tablename FROM pg_tables WHERE schemaname IN ('catalog','sales','inventory')")}
    assert set(generate.TABLES) == real


def test_reset_gives_up_with_a_clear_error_when_a_table_stays_locked(seeded_without_human, monkeypatch):
    """Une session applicative qui garde un verrou ne bloque pas le reset indéfiniment : échec lisible, rien d'effacé."""
    monkeypatch.setattr(migrate, "LOCK_TIMEOUT", "300ms")
    url = seeded_without_human
    holder = psycopg.connect(url)
    holder.execute("SELECT count(*) FROM sales.sale_lines")     # verrou ACCESS SHARE tenu, transaction ouverte
    try:
        with pytest.raises(migrate.MigrationError, match="verrou"):
            migrate.reset(url, allow_data_loss=True, allow_decision_loss=True)
        with pytest.raises(generate.SeedError, match="verrou"):
            generate.run(url, seed=42, reset=True, allow_data_loss=True, allow_decision_loss=True)
    finally:
        holder.close()
    assert _count(url, "sales.sale_lines") > 0


# ---------- P2 : une décision « seed » peut-elle devenir humaine ? Non, par aucun chemin de l'API ----------

SEED_SNAPSHOT = """SELECT d.decision_id, d.product_id, d.action, d.replacement_id, d.reason, d.status, d.source,
                          d.decided_by, d.decided_at, d.recorded_by_client, d.updated_at,
                          (SELECT array_agg((e.from_status, e.to_status, e.actor, e.client, e.at, e.note)::text
                                            ORDER BY e.event_id) FROM catalog.decision_events e
                           WHERE e.decision_id = d.decision_id)
                   FROM catalog.decisions d WHERE d.source = 'seed' ORDER BY 1"""


def _snapshot(url):
    with psycopg.connect(url) as c:
        return c.execute(SEED_SNAPSHOT).fetchall()


def test_no_api_path_can_modify_or_annotate_a_seed_decision(seeded_without_human, point_services_to, service_tokens):
    from fastapi.testclient import TestClient

    from services.catalog.main import app
    from tests.decisions.helpers import AUTH, OTHER_AUTH, auth
    url = seeded_without_human
    point_services_to(url)
    client = TestClient(app)
    before = _snapshot(url)
    assert len(before) == 2 and all(row[6] == "seed" for row in before)
    seed_ids = [row[0] for row in before]

    for decision_id in seed_ids:
        for action in ("approve", "refuse", "cancel"):
            for headers in (AUTH, OTHER_AUTH):
                for decided_by in ("manal", "autre-personne", "seed"):    # y compris l'auteur d'origine
                    r = client.post(f"/decisions/{decision_id}/{action}", headers=headers,
                                    json={"decided_by": decided_by, "note": "tentative"})
                    assert r.status_code in (200, 409), (decision_id, action, r.status_code)
    assert _snapshot(url) == before       # aucune ligne, aucun événement d'audit n'a bougé

    # création : `source` et `recorded_by_client` viennent du serveur, jamais du corps de la requête
    created = client.post("/decisions", headers=auth(), json={
        "product_id": "P001", "action": "keep", "reason": "créée par un humain", "decision": "approved",
        "decided_by": "manal", "source": "seed", "recorded_by_client": "seed"})
    assert created.status_code == 201
    with psycopg.connect(url) as c:
        source, client_name = c.execute("SELECT source, recorded_by_client FROM catalog.decisions "
                                        "WHERE decision_id = %s", (created.json()["decision_id"],)).fetchone()
    assert (source, client_name) != ("seed", "seed") and source != "seed"
    assert _snapshot(url) == before
    assert migrate_human(url) == 1        # la décision humaine est bien comptée, les deux seed ne le sont pas


def migrate_human(url):
    with psycopg.connect(url) as c:
        return migrate.human_decisions(c)


def test_no_service_client_can_be_named_seed():
    """Les événements d'audit d'origine portent client = « seed » : aucun jeton ne peut usurper cette identité."""
    from services.catalog.config import parse_service_tokens
    assert parse_service_tokens("seed:tok-0123456789abcdef0123") == {}
    assert parse_service_tokens("legacy-unauthenticated:tok-0123456789abcdef0123,avant-002:tok-9876543210fedcba") == {}
