"""LSO-8 / LSO-16 / LSO-17 : service ventes, valeurs attendues calculées à la main
(voir tests/reference_data.py)."""

import pytest
from fastapi.testclient import TestClient

from services.sales import metrics
from services.sales.main import app
from tests.reference_data import AS_OF

# ---------- calculs purs (sans base) ----------


def test_period_is_rolling_months_ending_on_analysis_date():
    from datetime import date
    assert metrics.period_bounds(date(2026, 6, 30), 1) == (date(2026, 6, 1), date(2026, 6, 30))
    assert metrics.period_bounds(date(2026, 3, 31), 1) == (date(2026, 3, 1), date(2026, 3, 31))
    assert metrics.period_bounds(date(2026, 6, 30), 3) == (date(2026, 4, 1), date(2026, 6, 30))


def test_ratios_handle_zero_denominators():
    assert metrics.ratio(440, 1160) == pytest.approx(0.3793, abs=1e-4)
    assert metrics.ratio(0, 0) is None
    assert metrics.change(1160, 500) == pytest.approx(1.32)
    assert metrics.change(150, 0) is None
    assert metrics.trend([20, 20, 20, 10, 5, 12]) == pytest.approx(-0.55)


# ---------- API ----------

@pytest.fixture
def client(reference_db, point_services_to, monkeypatch):
    from services.sales.config import settings
    point_services_to(reference_db)
    monkeypatch.setattr(settings, "as_of", AS_OF)
    return TestClient(app)


pytestmark_db = pytest.mark.db


@pytestmark_db
def test_summary_computes_revenue_margin_and_trend_exactly(client):
    r = client.get("/sales/summary", params={"period_months": 1})
    assert r.status_code == 200
    body = r.json()
    assert body["period_months"] == 1 and body["start"] == "2026-06-01" and body["end"] == "2026-06-30"
    items = {i["product_id"]: i for i in body["items"]}
    p101 = items["P101"]
    assert (p101["units_sold"], p101["revenue"], p101["gross_margin"]) == (12, 1160.0, 440.0)
    assert p101["margin_rate"] == pytest.approx(0.3793, abs=1e-4)
    assert p101["trend_6m"] == pytest.approx(-0.55)
    assert p101["previous_revenue"] == 500.0 and p101["revenue_change"] == pytest.approx(1.32)
    assert items["P102"]["margin_rate"] == pytest.approx(0.10) and items["P102"]["trend_6m"] == 0.0
    assert items["P103"]["units_sold"] == 0 and items["P103"]["margin_rate"] is None


@pytestmark_db
def test_summary_keeps_fields_of_shared_contract(client):
    item = client.get("/sales/summary").json()["items"][0]
    # champs de docs/api.md (PR #1) consommés par l'orchestrateur et Analysis
    assert {"product_id", "name", "category", "units_sold", "revenue", "margin_rate", "trend_6m"} <= item.keys()


@pytestmark_db
def test_summary_over_three_months_and_category_filter_ignores_accents(client):
    body = client.get("/sales/summary", params={"period_months": 3, "category": "CABLES"}).json()
    items = {i["product_id"]: i for i in body["items"]}
    assert set(items) == {"P101", "P104", "P105"}
    assert items["P101"]["units_sold"] == 27 and items["P101"]["revenue"] == 2660.0


@pytestmark_db
def test_summary_product_filter_sort_and_limit(client):
    body = client.get("/sales/summary", params={"product_id": "P102"}).json()
    assert [i["product_id"] for i in body["items"]] == ["P102"]
    body = client.get("/sales/summary", params={"sort": "revenue", "limit": 2}).json()
    assert [i["product_id"] for i in body["items"]] == ["P101", "P105"]


@pytestmark_db
def test_empty_period_returns_zeros_not_error(client, monkeypatch):
    from services.sales.config import settings
    monkeypatch.setattr(settings, "as_of", "2025-03-31")
    body = client.get("/sales/summary").json()
    assert all(i["units_sold"] == 0 and i["revenue"] == 0 for i in body["items"])


@pytestmark_db
def test_unknown_category_returns_empty_list(client):
    assert client.get("/sales/summary", params={"category": "inconnue"}).json()["items"] == []


@pytestmark_db
@pytest.mark.parametrize("params", [{"period_months": 0}, {"period_months": 25}, {"sort": "x"}, {"limit": 0},
                                    {"product_id": "X1"}])
def test_invalid_parameters_return_422(client, params):
    assert client.get("/sales/summary", params=params).status_code == 422


@pytestmark_db
def test_unknown_product_returns_404(client):
    assert client.get("/sales/summary", params={"product_id": "P999"}).status_code == 404
    assert client.get("/sales/trend/P999").status_code == 404
    assert client.get("/sales/products/P999").status_code == 404


@pytestmark_db
def test_trend_returns_monthly_units_oldest_first(client):
    body = client.get("/sales/trend/P101", params={"months": 6}).json()
    assert body["monthly_units"] == [20, 20, 20, 10, 5, 12]
    assert body["monthly_revenue"] == [2000.0, 2000.0, 2000.0, 1000.0, 500.0, 1160.0]
    assert body["periods"][0]["start"] == "2026-01-01"


@pytestmark_db
def test_product_detail_compares_with_previous_period(client):
    body = client.get("/sales/products/P101", params={"period_months": 1}).json()
    assert body["current"]["revenue"] == 1160.0 and body["previous"]["revenue"] == 500.0
    assert body["changes"]["revenue"] == pytest.approx(1.32)
    assert body["changes"]["units"] == pytest.approx(1.4)  # (12 − 5) / 5


@pytestmark_db
def test_monthly_totals_for_dashboard(client):
    body = client.get("/sales/monthly", params={"months": 2}).json()
    assert [m["month"] for m in body["items"]] == ["2026-05", "2026-06"]
    june = body["items"][1]
    assert june["revenue"] == 1160.0 + 150.0 + 180.0 and june["units"] == 21
    assert body["currency"] == "MAD"


@pytestmark_db
def test_health_reports_database(client):
    assert client.get("/health").json() == {"status": "ok", "service": "sales", "database": "up"}


def test_database_down_returns_503_so_orchestrator_retries(monkeypatch):
    from services.sales.config import settings
    monkeypatch.setattr(settings, "database_url", "postgresql://x:y@127.0.0.1:1/none")
    c = TestClient(app)
    assert c.get("/sales/summary").status_code == 503
    r = c.get("/health")
    assert r.status_code == 503 and r.json()["database"] == "down"


# ---------- revue Codex : bornes dérivées de la même date d'analyse ----------

def test_previous_period_matches_monthly_windows_on_a_non_month_end_date():
    from datetime import date
    as_of = date(2026, 3, 30)
    assert metrics.previous_period_bounds(as_of, 1) == (date(2026, 1, 31), date(2026, 2, 28))
    assert metrics.previous_period_bounds(as_of, 1) == metrics.monthly_windows(as_of, 2)[0]
    assert metrics.period_bounds(as_of, 1) == metrics.monthly_windows(as_of, 2)[1]


@pytestmark_db
def test_summary_and_monthly_share_the_same_boundaries(client, monkeypatch):
    from services.sales.config import settings
    monkeypatch.setattr(settings, "as_of", "2026-03-30")
    summary = client.get("/sales/summary").json()
    monthly = client.get("/sales/monthly", params={"months": 2}).json()
    assert summary["as_of"] == "2026-03-30"
    assert (summary["previous_start"], summary["previous_end"]) == ("2026-01-31", "2026-02-28")
    assert (monthly["items"][0]["start"], monthly["items"][0]["end"]) == ("2026-01-31", "2026-02-28")
    assert summary["start"] == monthly["items"][1]["start"] == "2026-03-01"


# ---------- phase 2.4 : la devise vient des données, jamais d'une variable d'environnement ----------

@pytest.fixture
def with_currency(client, reference_db):
    """Change la devise de lignes de vente de la base de référence, puis la rétablit."""
    import psycopg

    def _set(product_id: str, currency: str, sold_on: str | None = None) -> None:
        with psycopg.connect(reference_db) as c:
            c.execute("UPDATE sales.sale_lines SET currency = %s WHERE product_id = %s "
                      "AND (%s::date IS NULL OR sold_on = %s::date)", (currency, product_id, sold_on, sold_on))

    yield _set
    with psycopg.connect(reference_db) as c:
        c.execute("UPDATE sales.sale_lines SET currency = 'MAD'")


ALL_ENDPOINTS = [("/sales/summary", {}), ("/sales/trend/P101", {}), ("/sales/products/P101", {}),
                 ("/sales/monthly", {})]


@pytestmark_db
@pytest.mark.parametrize("path,params", ALL_ENDPOINTS)
def test_every_endpoint_reports_the_currency_of_the_data(client, path, params):
    assert client.get(path, params=params).json()["currency"] == "MAD"


@pytestmark_db
def test_currency_follows_the_data_not_the_configuration(client, with_currency):
    with_currency("P102", "EUR")
    body = client.get("/sales/summary", params={"product_id": "P102"}).json()
    assert body["currency"] == "EUR"
    assert client.get("/sales/summary", params={"product_id": "P101"}).json()["currency"] == "MAD"


@pytestmark_db
def test_scope_without_any_sale_has_no_confirmed_currency(client):
    body = client.get("/sales/summary", params={"product_id": "P103"}).json()
    assert body["currency"] is None and body["items"][0]["units_sold"] == 0
    assert client.get("/sales/trend/P104").json()["currency"] is None


@pytestmark_db
@pytest.mark.parametrize("path,params", ALL_ENDPOINTS)
def test_mixed_currencies_are_refused_instead_of_added_together(client, with_currency, path, params):
    with_currency("P102", "USD")
    r = client.get(path, params=params)
    if path.endswith("P101"):  # périmètre d'un seul produit : P101 reste en MAD
        assert r.status_code == 200 and r.json()["currency"] == "MAD"
    else:
        assert r.status_code == 409 and "devise" in r.json()["detail"].lower()


@pytestmark_db
def test_mixed_currencies_outside_the_filter_do_not_block_a_clean_scope(client, with_currency):
    with_currency("P102", "USD")
    body = client.get("/sales/summary", params={"category": "câbles"}).json()
    assert body["currency"] == "MAD"


@pytestmark_db
@pytest.mark.parametrize("path", ["/sales/trend/P101", "/sales/products/P101"])
def test_a_single_product_sold_in_two_currencies_is_refused(client, with_currency, path):
    with_currency("P101", "USD", sold_on="2026-06-20")
    r = client.get(path)
    assert r.status_code == 409 and "MAD" in r.json()["detail"] and "USD" in r.json()["detail"]


# ---------- phase 2.4 : configuration invalide refusée au démarrage (S2) ----------

@pytest.mark.parametrize("variable, value", [
    ("AS_OF_DATE", "30/06/2026"), ("AS_OF_DATE", "2026-13-01"),
    ("DB_CONNECT_TIMEOUT", "0"), ("DB_CONNECT_TIMEOUT", "-3"), ("DB_CONNECT_TIMEOUT", "abc"),
])
def test_invalid_configuration_fails_at_startup(monkeypatch, variable, value):
    from services.sales.config import Settings
    monkeypatch.setenv(variable, value)
    with pytest.raises(ValueError):
        Settings()


def test_valid_configuration_is_accepted(monkeypatch):
    from services.sales.config import Settings
    monkeypatch.setenv("AS_OF_DATE", "2026-06-30")
    monkeypatch.setenv("DB_CONNECT_TIMEOUT", "5")
    s = Settings()
    assert (s.as_of, s.db_timeout) == ("2026-06-30", 5)


# ---------- phase 2.4 : calculs, périodes et cas limites ----------

def test_periods_at_month_ends_and_leap_day():
    from datetime import date
    assert metrics.period_bounds(date(2028, 2, 29), 1) == (date(2028, 2, 1), date(2028, 2, 29))      # bissextile
    assert metrics.period_bounds(date(2028, 2, 29), 12) == (date(2027, 3, 1), date(2028, 2, 29))
    assert metrics.period_bounds(date(2026, 5, 31), 1) == (date(2026, 5, 1), date(2026, 5, 31))      # mois court avant
    assert metrics.period_bounds(date(2026, 3, 31), 1) == (date(2026, 3, 1), date(2026, 3, 31))      # février = 28 j
    assert metrics.period_bounds(date(2026, 1, 15), 1) == (date(2025, 12, 16), date(2026, 1, 15))
    assert metrics.previous_period_bounds(date(2028, 2, 29), 1) == (date(2028, 1, 1), date(2028, 1, 31))


def test_monthly_windows_tile_the_period_without_gap_or_overlap_for_every_day_of_two_years():
    from datetime import date, timedelta
    day = date(2027, 1, 1)
    while day <= date(2028, 12, 31):
        for months in (1, 2, 5, 12, 24):
            windows = metrics.monthly_windows(day, months)
            assert windows[-1][1] == day and len(windows) == months
            for (_, end_a), (start_b, _) in zip(windows, windows[1:]):
                assert start_b == end_a + timedelta(days=1), (day, months)   # contigu, sans recouvrement
            assert all(s <= e for s, e in windows), (day, months)
            assert (windows[0][0], windows[-1][1]) == metrics.period_bounds(day, months), (day, months)
        day += timedelta(days=1)


@pytest.mark.parametrize("months", [1, 3, 12, 24])
def test_previous_period_is_the_half_before_of_double_length_windows(months):
    from datetime import date
    for as_of in (date(2026, 6, 30), date(2026, 3, 30), date(2028, 2, 29), date(2026, 1, 31)):
        windows = metrics.monthly_windows(as_of, 2 * months)
        assert metrics.previous_period_bounds(as_of, months) == (windows[0][0], windows[months - 1][1])
        assert metrics.period_bounds(as_of, months) == (windows[months][0], windows[-1][1])


def test_ratio_and_change_keep_sign_and_rounding():
    assert metrics.ratio(-100, 200) == -0.5                   # marge négative conservée
    assert metrics.change(50, 100) == -0.5
    assert metrics.change(0, 100) == -1.0                     # tout perdu ≠ indéfini
    assert metrics.ratio(1, 3) == 0.3333


@pytest.fixture
def loss_making_sale(reference_db):
    """Vente à perte sur P103 (prix 40, coût 60) : marge négative, taux −0,5."""
    import psycopg
    with psycopg.connect(reference_db) as c:
        c.execute("INSERT INTO sales.sale_lines (product_id, sold_on, quantity, unit_price, unit_cost) "
                  "VALUES ('P103', '2026-06-12', 5, 40, 60)")
    yield
    with psycopg.connect(reference_db) as c:
        c.execute("DELETE FROM sales.sale_lines WHERE product_id = 'P103'")


@pytestmark_db
def test_negative_margin_is_reported_as_is(client, loss_making_sale):
    item = client.get("/sales/summary", params={"product_id": "P103"}).json()["items"][0]
    assert (item["units_sold"], item["revenue"], item["gross_margin"], item["margin_rate"]) == (5, 200.0, -100.0, -0.5)


@pytestmark_db
def test_sort_puts_unknown_values_last_and_worst_first(client):
    order = lambda sort: [i["product_id"] for i in client.get("/sales/summary", params={"sort": sort}).json()["items"]]
    assert order("trend") == ["P101", "P102", "P103", "P104", "P105"]            # −0,55 · 0,0 · puis null
    assert order("margin_rate") == ["P102", "P105", "P101", "P103", "P104"]      # 0,10 · 0,3333 · 0,3793 · null
    assert order("units") == ["P101", "P105", "P102", "P103", "P104"]            # 12 · 6 · 3 · 0 · 0
    assert order("product_id") == ["P101", "P102", "P103", "P104", "P105"]


@pytestmark_db
def test_limit_is_applied_after_sorting(client):
    body = client.get("/sales/summary", params={"sort": "margin_rate", "limit": 1}).json()
    assert [i["product_id"] for i in body["items"]] == ["P102"]


@pytestmark_db
def test_category_and_product_filters_combine_with_and(client):
    assert client.get("/sales/summary", params={"category": "souris", "product_id": "P101"}).json()["items"] == []
    items = client.get("/sales/summary", params={"category": "souris", "product_id": "P102"}).json()["items"]
    assert [i["product_id"] for i in items] == ["P102"]


@pytestmark_db
def test_twelve_monthly_totals_add_up_to_the_twelve_month_summary(client):
    monthly = client.get("/sales/monthly", params={"months": 12}).json()["items"]
    summary = client.get("/sales/summary", params={"period_months": 12}).json()["items"]
    assert sum(m["units"] for m in monthly) == sum(i["units_sold"] for i in summary) == 12 + 5 + 10 + 20 * 3 + 6 + 6
    assert sum(m["revenue"] for m in monthly) == pytest.approx(sum(i["revenue"] for i in summary))
    assert sum(m["gross_margin"] for m in monthly) == pytest.approx(sum(i["gross_margin"] for i in summary))


@pytestmark_db
def test_longest_period_has_a_previous_period_of_the_same_length(client):
    body = client.get("/sales/summary", params={"period_months": 24}).json()
    assert (body["start"], body["end"]) == ("2024-07-01", "2026-06-30")
    assert (body["previous_start"], body["previous_end"]) == ("2022-07-01", "2024-06-30")
    assert body["items"][0]["previous_revenue"] == 0 and body["items"][0]["revenue_change"] is None


@pytestmark_db
def test_analysis_date_after_the_data_returns_zeros_not_an_error(client, monkeypatch):
    from services.sales.config import settings
    monkeypatch.setattr(settings, "as_of", "2027-01-31")
    r = client.get("/sales/summary")
    assert r.status_code == 200 and all(i["units_sold"] == 0 and i["revenue"] == 0 for i in r.json()["items"])
    assert client.get("/sales/trend/P101").json()["monthly_units"] == [0] * 6


@pytestmark_db
def test_default_analysis_date_is_the_last_sale_date(reference_db, point_services_to, monkeypatch):
    from services.sales.config import settings
    point_services_to(reference_db)
    monkeypatch.setattr(settings, "as_of", None)
    assert TestClient(app).get("/sales/summary").json()["as_of"] == "2026-06-20"


@pytestmark_db
@pytest.mark.parametrize("typed", ["ÉCOUTEURS", "écouteurs", "ecouteurs", "Câbles", "CABLES"])
def test_sql_and_python_normalization_agree_on_every_catalog_category(reference_db, typed):
    import psycopg
    from data.catalog_spec import CATEGORIES
    with psycopg.connect(reference_db) as c:
        for name, label, _, _ in CATEGORIES:
            for text in (name, name.upper(), label, label.upper(), typed):
                in_sql = c.execute(f"SELECT {metrics.sql_normalized('%s::text')}", (text,)).fetchone()[0]
                assert in_sql == metrics.normalize(text), text


@pytest.mark.parametrize("value", ["9999-12-31", "0001-01-01", "1899-12-31", "2101-01-01"])
def test_analysis_date_outside_plausible_range_fails_at_startup(monkeypatch, value):
    from services.sales.config import Settings
    monkeypatch.setenv("AS_OF_DATE", value)
    with pytest.raises(ValueError):
        Settings()
