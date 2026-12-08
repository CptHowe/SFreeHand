from __future__ import annotations

from sfreehand.market import LimitOrderBook, Market, MarketConfig, Order, ProjectState


def test_order_book_executes_at_resting_price():
    book = LimitOrderBook()
    book.add(Order("mm", "A", "sell", 100, 10.0))
    book.add(Order("buyer", "A", "buy", 100, 100.0))
    trades = book.match()
    assert len(trades) == 1
    assert trades[0].price == 10.0
    assert trades[0].quantity == 100

    book = LimitOrderBook()
    book.add(Order("mm", "A", "buy", 100, 9.0))
    book.add(Order("seller", "A", "sell", 100, 0.01))
    trades = book.match()
    assert len(trades) == 1
    assert trades[0].price == 9.0


def test_funding_raises_cash_and_dilutes():
    project = ProjectState("A", "A", 1_000_000, 10.0, 0.0, 500_000)
    market = Market([project], MarketConfig())
    result = market.fund("A", "S0", 2_000_000)
    assert result["executed"] is True
    assert project.cash == 2_000_000
    assert project.shares > 1_000_000
    assert project.price < 10.0
    assert project.funding_history


def test_kill_by_market_cap():
    project = ProjectState("B", "B", 1_000_000, 4.0, 10_000_000, 500_000)
    market = Market([project], MarketConfig(kill_market_cap=5_000_000, kill_ticks=2))
    market.settle_tick("S1", {"B": True})
    assert project.alive is True
    market.settle_tick("S2", {"B": True})
    assert project.alive is False
    assert "market cap below threshold" in (project.killed_reason or "")


def test_short_order_and_winner():
    project_a = ProjectState("A", "A", 1_000_000, 10.0, 10_000_000, 500_000)
    project_b = ProjectState("B", "B", 1_000_000, 8.0, 10_000_000, 500_000)
    market = Market([project_a, project_b], MarketConfig())
    assert market.winner() == "A"

    market.begin_tick()
    market.add_orders(
        [
            {
                "project": "B",
                "side": "sell",
                "quantity": 10,
                "limit_price": 0.01,
                "short": True,
                "agent_id": "short",
            }
        ]
    )
    trades = market.clear()
    assert project_b.short_interest == 10
    assert any(trade.short for trade in trades)
