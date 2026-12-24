
import asyncio
from unittest.mock import ANY, AsyncMock, patch

import httpx
import pytest

from services.analysis import analyzer
from services.analysis.analyzer import find_underperforming_products, performance_score


def test_find_underperforming_products():
    fake_sales = {
        "items": [
            {
                "product_id": "P001",
                "name": "Test Product",
                "category": "Electronics",
                "revenue": 1200,
                "gross_margin": 300,
                "margin_rate": 0.25,
                "trend_6m": -0.4,
                "revenue_change": -0.6,
            },
            {
                "product_id": "P002",
                "name": "Good Product",
                "category": "Electronics",
                "revenue": 2500,
                "gross_margin": 700,
                "margin_rate": 0.28,
                "trend_6m": 0.12,
                "revenue_change": 0.08,
            },
        ]
    }

    fake_stock = {
        "items": [
            {
                "product_id": "P001",
                "quantity": 20,
                "available": 15,
                "coverage_days": 30,
                "coverage_status": "normal",
            }
        ]
    }

    with (
        patch(
            "services.analysis.analyzer.get_sales_summary",
            new=AsyncMock(return_value=fake_sales),
        ) as mock_sales,
        patch(
            "services.analysis.analyzer.get_stock_levels",
            new=AsyncMock(return_value=fake_stock),
        ) as mock_stock,
        patch("services.analysis.analyzer.engine.begin") as mock_begin,
    ):
        mock_connection = (
            mock_begin.return_value.__enter__.return_value
        )

        result = asyncio.run(
            find_underperforming_products(
                period_months=6,
                top_n=5,
            )
        )

        assert result["status"] == "success"
        assert result["total_found"] == 1
        assert result["stock_available"] is True
        assert len(result["items"]) == 1

        product = result["items"][0]

        assert product["product_id"] == "P001"
        assert product["score"] == 50.0  # moyenne de 40 % et 60 % de baisse
        assert product["stock"]["available"] == 15

        mock_sales.assert_awaited_once_with(6, client=ANY)
        mock_stock.assert_awaited_once_with(["P001", "P002"], client=mock_sales.await_args.kwargs["client"])
        mock_begin.assert_called_once()
        mock_connection.execute.assert_called_once()


def test_invalid_period_months():
    with patch(
        "services.analysis.analyzer.get_sales_summary",
        new=AsyncMock(),
    ) as mock_sales:
        try:
            asyncio.run(
                find_underperforming_products(period_months=0)
            )
            assert False, "ValueError was expected"
        except ValueError as error:
            assert "period_months" in str(error)

        mock_sales.assert_not_awaited()


@pytest.mark.parametrize("trend, revenue_change, score", [
    (-0.4, -0.6, 50.0), (-0.01, -0.01, 1.0), (-1, -1, 100.0), (-0.9, -0.1, 50.0), (0.5, 0.2, 0.0)])
def test_score_spreads_from_stable_to_no_sales(trend, revenue_change, score):
    assert performance_score(trend, revenue_change) == score


def _analyse(monkeypatch, stock) -> dict:
    sales = {"items": [{"product_id": "P001", "trend_6m": -0.4, "revenue_change": -0.6}]}
    monkeypatch.setattr(analyzer, "get_sales_summary", AsyncMock(return_value=sales))
    monkeypatch.setattr(analyzer, "get_stock_levels", stock)
    monkeypatch.setattr(analyzer, "STOCK_TIMEOUT", 0.05)
    with patch("services.analysis.analyzer.engine.begin"):
        return asyncio.run(find_underperforming_products(period_months=6))


def _http_error(status: int) -> httpx.HTTPStatusError:
    request = httpx.Request("GET", "http://inventory/stock/levels")
    return httpx.HTTPStatusError("erreur", request=request, response=httpx.Response(status, request=request))


async def _too_slow(*args, **kwargs):
    await asyncio.sleep(5)


@pytest.mark.parametrize("stock", [
    AsyncMock(side_effect=httpx.ConnectError("refusé")), AsyncMock(side_effect=httpx.ReadTimeout("délai")),
    AsyncMock(side_effect=_http_error(503)), _too_slow])
def test_inventory_outage_does_not_stop_the_analysis(monkeypatch, stock):
    """Service stocks en panne ou trop lent : l'analyse continue et annonce que le stock est inconnu."""
    result = _analyse(monkeypatch, stock)
    assert result["stock_available"] is False
    assert result["items"][0]["product_id"] == "P001" and result["items"][0]["score"] == 50.0
    assert set(result["items"][0]["stock"].values()) == {None}  # inconnu, jamais 0


def test_inventory_rejecting_our_request_is_not_hidden(monkeypatch):
    with pytest.raises(httpx.HTTPStatusError):
        _analyse(monkeypatch, AsyncMock(side_effect=_http_error(422)))
