"""taxfolio MCP server — expose tax-loss harvesting to LLM agents."""

from __future__ import annotations

import json
from typing import Any

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("taxfolio")

MAX_HOLDINGS = 100


def _validate_holdings(holdings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Validate and sanitize holdings input."""
    if not holdings:
        raise ValueError("holdings must be a non-empty list")
    if len(holdings) > MAX_HOLDINGS:
        raise ValueError(f"Maximum {MAX_HOLDINGS} holdings allowed, got {len(holdings)}")

    validated = []
    for i, h in enumerate(holdings):
        if not isinstance(h, dict):
            raise ValueError(f"holdings[{i}] must be a dict, got {type(h).__name__}")
        if "ticker" not in h:
            raise ValueError(f"holdings[{i}] missing required key 'ticker'")
        if "shares" not in h:
            raise ValueError(f"holdings[{i}] missing required key 'shares'")

        try:
            shares = float(h["shares"])
        except (ValueError, TypeError):
            raise ValueError(f"holdings[{i}] 'shares' must be a number, got {h['shares']!r}")

        if shares <= 0:
            raise ValueError(f"holdings[{i}] 'shares' must be positive, got {shares}")

        validated.append({
            "ticker": str(h["ticker"]).strip().upper(),
            "shares": shares,
            "cost_basis": float(h.get("cost_basis", h.get("cost", 0))),
            "acquired": str(h.get("acquired", h.get("date", "2024-01-01"))),
        })

    return validated


def _build_portfolio(holdings: list[dict[str, Any]], cash: float):
    """Build a taxfolio Portfolio from validated holdings."""
    try:
        from taxfolio import Portfolio, Holding
    except ImportError:
        raise RuntimeError(
            "taxfolio is not installed. Install with: pip install taxfolio "
            "(requires cmake, eigen, osqp for the C++ optimizer)"
        )

    return Portfolio(
        holdings=[
            Holding(
                ticker=h["ticker"],
                shares=h["shares"],
                cost_basis=h["cost_basis"],
                acquired=h["acquired"],
            )
            for h in holdings
        ],
        cash=cash,
    )


@mcp.tool()
def harvest_losses(
    holdings: list[dict[str, Any]],
    cash: float = 0,
    min_loss_pct: float = 5.0,
    min_correlation: float = 0.5,
    max_positions: int = 10,
    tax_jurisdiction: str = "us",
) -> str:
    """Find tax-loss harvesting opportunities in a stock portfolio.

    Sells positions with unrealized losses and buys same-industry substitutes
    ranked by return correlation. Low-correlation substitutes are rejected
    (proceeds go to cash). Market data fetched via yfinance.

    IMPORTANT: This is a research/decision-support tool, not tax advice.
    Consult a tax professional before executing trades.

    Args:
        holdings: List of holdings. Each must have:
            - ticker (str): Stock ticker symbol, e.g. "AAPL"
            - shares (float): Number of shares held
            - cost_basis (float): Per-share cost basis in USD
            - acquired (str): Acquisition date as "YYYY-MM-DD"
            Example: [{"ticker": "INTC", "shares": 200, "cost_basis": 45.0, "acquired": "2024-06-01"}]
        cash: Available cash balance in USD. Default 0.
        min_loss_pct: Minimum unrealized loss % to harvest. Default 5.0 (positions down 5%+).
        min_correlation: Minimum return correlation for substitutes (0-1). Default 0.5.
        max_positions: Max positions to harvest. Default 10.
        tax_jurisdiction: "us" (37%/20% ST/LT, 30-day wash sale) or "japan" (20.315% flat).

    Returns:
        JSON with: positions_harvested, total_loss_harvested, total_tax_benefit,
        trades (sell/buy pairs with correlation), warnings, limitations.
    """
    try:
        validated = _validate_holdings(holdings)
        portfolio = _build_portfolio(validated, cash)

        result = portfolio.harvest_losses(
            min_loss_pct=min_loss_pct,
            min_correlation=min_correlation,
            max_positions=max_positions,
        )

        return json.dumps({
            "summary": {
                "positions_harvested": len(result.trades),
                "total_loss_harvested": round(result.total_loss_harvested, 2),
                "total_tax_benefit": round(result.total_tax_benefit, 2),
            },
            "trades": [
                {
                    "sell_ticker": t.sell_ticker,
                    "sell_shares": t.sell_shares,
                    "sell_price": round(t.sell_price, 2),
                    "loss_pct": round(t.loss_pct, 1),
                    "realized_loss": round(t.realized_loss, 2),
                    "tax_benefit": round(t.tax_benefit, 2),
                    "buy_ticker": t.buy_ticker,
                    "buy_shares": t.buy_shares,
                    "buy_price": round(t.buy_price, 2) if t.buy_price else 0,
                    "correlation": round(t.correlation, 2),
                    "industry": t.industry,
                }
                for t in result.trades
            ],
            "warnings": result.warnings,
            "limitations": [
                "Market data from yfinance (may be delayed)",
                "Substitute matching is heuristic (industry + correlation)",
                "Not tax advice — consult a tax professional",
            ],
        }, indent=2)

    except Exception as e:
        return json.dumps({"error": str(e)}, indent=2)


@mcp.tool()
def optimize(
    holdings: list[dict[str, Any]],
    cash: float = 0,
    tax_jurisdiction: str = "us",
    risk_model: str = "sample",
    lambda_drift: float = 50.0,
    lambda_tax: float = 400.0,
    max_turnover: float = 0.15,
) -> str:
    """Run tax-aware portfolio optimization (rebalancing).

    Minimizes tax drag and transaction costs while preserving current allocation.
    Uses a C++20/OSQP QP solver with separate buy/sell variables.
    Reference allocation = current portfolio weights (self-benchmark).

    IMPORTANT: This is a research/decision-support tool, not tax advice.

    Args:
        holdings: List of holdings. Each must have:
            - ticker (str): Stock ticker symbol, e.g. "AAPL"
            - shares (float): Number of shares held
            - cost_basis (float): Per-share cost basis in USD
            - acquired (str): Acquisition date as "YYYY-MM-DD"
        cash: Available cash balance in USD.
        tax_jurisdiction: "us" or "japan".
        risk_model: "sample" (default), "ewma", or "shrinkage".
        lambda_drift: Allocation drift penalty (higher = less drift). Default 50.
        lambda_tax: Tax cost penalty (higher = more tax-aware). Default 400.
        max_turnover: Max one-way turnover (0-1). Default 0.15.

    Returns:
        JSON with: converged, allocation_drift, turnover, tax_cost, trades, limitations.
    """
    try:
        validated = _validate_holdings(holdings)
        portfolio = _build_portfolio(validated, cash)

        result = portfolio.optimize(
            tax_jurisdiction=tax_jurisdiction,
            risk_model=risk_model,
            lambda_drift=lambda_drift,
            lambda_tax=lambda_tax,
            max_turnover=max_turnover,
        )

        return json.dumps({
            "summary": {
                "converged": result.converged,
                "allocation_drift": round(result.allocation_drift, 4),
                "turnover": round(result.turnover, 4),
                "estimated_tax_cost": round(result.estimated_tax_cost, 2),
                "tax_savings": round(result.tax_savings, 2),
            },
            "trades": [
                {
                    "ticker": t.ticker,
                    "side": t.side,
                    "shares": t.shares,
                    "notional": round(t.notional, 2),
                }
                for t in result.trade_records
            ],
            "limitations": [
                "Market data from yfinance",
                "C++ optimizer required (cmake build)",
                "Not tax advice",
            ],
        }, indent=2)

    except Exception as e:
        return json.dumps({"error": str(e)}, indent=2)


def main():
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
