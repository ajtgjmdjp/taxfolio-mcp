"""taxfolio MCP server — expose tax-loss harvesting to LLM agents."""

from __future__ import annotations

import json
from typing import Any

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("taxfolio")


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

    Identifies unrealized losses, matches same-industry substitutes ranked by
    return correlation, and generates sell/buy trade pairs.

    Args:
        holdings: List of holdings, each with keys: ticker, shares, cost_basis, acquired.
            Example: [{"ticker": "INTC", "shares": 200, "cost_basis": 45.0, "acquired": "2024-06-01"}]
        cash: Available cash balance.
        min_loss_pct: Minimum unrealized loss percentage to harvest (e.g., 5.0 = -5%+).
        min_correlation: Minimum return correlation for substitute securities (0-1).
        max_positions: Maximum number of positions to harvest.
        tax_jurisdiction: "us" (37%/20% ST/LT) or "japan" (20.315% flat).

    Returns:
        JSON string with harvest trades, total loss, tax benefit, and warnings.
    """
    from taxfolio import Portfolio, Holding

    portfolio = Portfolio(
        holdings=[
            Holding(
                ticker=h["ticker"],
                shares=float(h["shares"]),
                cost_basis=float(h.get("cost_basis", 0)),
                acquired=h.get("acquired", "2024-01-01"),
            )
            for h in holdings
        ],
        cash=cash,
    )

    result = portfolio.harvest_losses(
        min_loss_pct=min_loss_pct,
        min_correlation=min_correlation,
        max_positions=max_positions,
    )

    return json.dumps({
        "positions_harvested": len(result.trades),
        "total_loss_harvested": round(result.total_loss_harvested, 2),
        "total_tax_benefit": round(result.total_tax_benefit, 2),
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
    }, indent=2)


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
    """Run tax-aware portfolio optimization.

    Minimizes tax drag and transaction costs while preserving allocation.
    Uses a C++20 QP solver with separate buy/sell variables.

    Args:
        holdings: List of holdings, each with keys: ticker, shares, cost_basis, acquired.
        cash: Available cash balance.
        tax_jurisdiction: "us" or "japan".
        risk_model: "sample", "ewma", or "shrinkage".
        lambda_drift: Allocation drift penalty weight (higher = less drift).
        lambda_tax: Tax cost penalty weight (higher = more tax-aware).
        max_turnover: Maximum one-way turnover (0-1).

    Returns:
        JSON string with optimization result: trades, allocation drift, tax cost.
    """
    from taxfolio import Portfolio, Holding

    portfolio = Portfolio(
        holdings=[
            Holding(
                ticker=h["ticker"],
                shares=float(h["shares"]),
                cost_basis=float(h.get("cost_basis", 0)),
                acquired=h.get("acquired", "2024-01-01"),
            )
            for h in holdings
        ],
        cash=cash,
    )

    result = portfolio.optimize(
        tax_jurisdiction=tax_jurisdiction,
        risk_model=risk_model,
        lambda_drift=lambda_drift,
        lambda_tax=lambda_tax,
        max_turnover=max_turnover,
    )

    return json.dumps({
        "converged": result.converged,
        "allocation_drift": round(result.allocation_drift, 4),
        "turnover": round(result.turnover, 4),
        "estimated_tax_cost": round(result.estimated_tax_cost, 2),
        "tax_savings": round(result.tax_savings, 2),
        "trades": [
            {
                "ticker": t.ticker,
                "side": t.side,
                "shares": t.shares,
                "notional": round(t.notional, 2),
            }
            for t in result.trade_records
        ],
    }, indent=2)


def main():
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
