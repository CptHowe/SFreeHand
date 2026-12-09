from __future__ import annotations

from sfreehand.market import LimitOrderBook, Market, MarketConfig, Order, ProjectState


def build_market(**config_overrides) -> Market:
    config = MarketConfig(**config_overrides)
    projects = [
        ProjectState(
            id=project_id,
            name=f"Project {project_id}",
            shares=config.initial_shares,
            price=config.initial_price,
            cash=0.0,
            burn_per_tick=config.burn_per_tick,
        )
        for project_id in ("A", "B")
    ]
    return Market(projects, config)


def test_orders_rest_when_spread_is_not_crossed() -> None:
    book = LimitOrderBook()
    book.add(Order("buyer", "A", "buy", 100, 9.5))
    book.add(Order("seller", "A", "sell", 100, 10.5))

    assert book.match() == []
    assert book.best_bid() == 9.5
    assert book.best_ask() == 10.5
    assert book.mid() == 10.0


def test_funding_dilutes_existing_shareholders() -> None:
    market = build_market()
    project = market.projects["A"]
    old_shares = project.shares
    old_price = project.price

    result = market.fund("A", "S0", 2_000_000)

    assert result["executed"] is True
    assert result["new_shares"] > 0
    assert project.shares == old_shares + result["new_shares"]
    assert project.cash == 2_000_000
    assert 0.9 * old_price <= result["price"] < old_price
    assert result["price"] < project.price < old_price


def test_low_market_cap_kills_after_two_ticks() -> None:
    market = build_market()
    project = market.projects["A"]
    project.price = 1.0
    project.shares = 1_000_000
    project.cash = 100_000_000

    market.settle_tick("S0", {"A": True, "B": False})
    assert project.alive is True

    market.settle_tick("S1", {"A": True, "B": False})
    assert project.alive is False
    assert "market cap below threshold" in (project.killed_reason or "")


def test_short_sell_fills_and_tracks_interest() -> None:
    market = build_market()
    market.begin_tick()

    errors = market.add_orders(
        [
            {
                "agent_id": "shorty",
                "project": "A",
                "side": "sell",
                "quantity": 100_000,
                "limit_price": 4.0,
                "short": True,
            }
        ]
    )
    assert errors == []

    trades = market.clear()

    assert any(trade.short for trade in trades)
    assert market.projects["A"].short_interest == 100_000


def test_short_interest_respects_margin_cap() -> None:
    market = build_market()
    market.begin_tick()

    errors = market.add_orders(
        [
            {
                "agent_id": "shorty",
                "project": "A",
                "side": "sell",
                "quantity": 600_000,
                "limit_price": 4.0,
                "short": True,
            }
        ]
    )

    assert errors
    assert "margin cap" in errors[0]
    assert market.projects["A"].short_interest == 0


def test_winner_is_highest_market_cap_among_survivors() -> None:
    market = build_market()
    market.projects["A"].price = 20.0
    market.projects["B"].price = 5.0

    assert market.winner() == "A"

    market.projects["A"].alive = False
    assert market.winner() == "B"
