from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Order:
    agent_id: str
    project: str
    side: str
    quantity: int
    limit_price: float
    short: bool = False
    filled: int = 0
    seq: int = 0

    @property
    def remaining(self) -> int:
        return max(0, self.quantity - self.filled)


@dataclass
class Trade:
    project: str
    price: float
    quantity: int
    buyer: str
    seller: str
    short: bool = False


@dataclass
class ProjectState:
    id: str
    name: str
    shares: int
    price: float
    cash: float
    burn_per_tick: float
    risk_profile: str = "balanced"
    alive: bool = True
    killed_reason: str | None = None
    low_cap_ticks: int = 0
    funding_history: list[dict[str, Any]] = field(default_factory=list)
    gate_scores: list[float] = field(default_factory=list)
    last_filing: dict[str, Any] = field(default_factory=dict)
    short_interest: int = 0
    short_borrow_cost: float = 0.0

    @property
    def market_cap(self) -> float:
        return self.price * self.shares

    @property
    def runway(self) -> float:
        return self.cash / self.burn_per_tick if self.burn_per_tick > 0 else 0.0


@dataclass
class MarketConfig:
    initial_price: float = 10.0
    initial_shares: int = 1_000_000
    seed_raise: float = 2_000_000.0
    series_a_raise: float = 3_000_000.0
    series_b_raise: float = 5_000_000.0
    funding_discount: float = 0.9
    kill_market_cap: float = 5_000_000.0
    kill_ticks: int = 2
    burn_per_tick: float = 500_000.0
    borrow_rate: float = 0.05
    margin_ratio: float = 0.5
    price_impact: float = 0.01
    base_value: float = 10_000_000.0
    market_maker_spread: float = 0.02
    market_maker_size: float = 0.10

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "MarketConfig":
        allowed = {field.name for field in cls.__dataclass_fields__.values()}
        return cls(**{key: value for key, value in data.items() if key in allowed})


class LimitOrderBook:
    def __init__(self) -> None:
        self.bids: list[Order] = []
        self.asks: list[Order] = []
        self.trades: list[Trade] = []
        self.last_price: float | None = None
        self._seq = 0

    def add(self, order: Order) -> None:
        self._seq += 1
        order.seq = self._seq
        if order.side == "buy":
            self.bids.append(order)
            self.bids.sort(key=lambda item: (-item.limit_price, item.seq))
        else:
            self.asks.append(order)
            self.asks.sort(key=lambda item: (item.limit_price, item.seq))

    def match(self) -> list[Trade]:
        trades: list[Trade] = []
        while self.bids and self.asks:
            bid = self.bids[0]
            ask = self.asks[0]
            if bid.limit_price < ask.limit_price:
                break
            quantity = min(bid.remaining, ask.remaining)
            if quantity <= 0:
                break
            # Execute at the resting order's price, not at the midpoint.
            price = bid.limit_price if bid.seq < ask.seq else ask.limit_price
            bid.filled += quantity
            ask.filled += quantity
            trades.append(
                Trade(
                    project="",
                    price=price,
                    quantity=quantity,
                    buyer=bid.agent_id,
                    seller=ask.agent_id,
                    short=ask.short,
                )
            )
            self.last_price = price
            if bid.remaining == 0:
                self.bids.pop(0)
            if ask.remaining == 0:
                self.asks.pop(0)
        self.trades.extend(trades)
        return trades

    def best_bid(self) -> float | None:
        return self.bids[0].limit_price if self.bids else None

    def best_ask(self) -> float | None:
        return self.asks[0].limit_price if self.asks else None

    def mid(self) -> float | None:
        if self.best_bid() is not None and self.best_ask() is not None:
            return (float(self.best_bid()) + float(self.best_ask())) / 2
        return self.last_price


class Market:
    def __init__(self, projects: list[ProjectState], config: MarketConfig):
        self.projects = {project.id: project for project in projects}
        self.config = config
        self.books: dict[str, LimitOrderBook] = {
            project.id: LimitOrderBook() for project in projects
        }
        self.trades: list[Trade] = []
        self.tick_index = 0
        self.history: list[dict[str, Any]] = []

    def fundamental_value(self, project_id: str) -> float:
        project = self.projects[project_id]
        filing = project.last_filing
        metrics = filing.get("metrics", {})
        hidden = float(metrics.get("hidden_pass_rate", 0.5))
        quality = float(metrics.get("quality", 0.5))
        customer = float(filing.get("customer_score", 0.5))
        risk = float(filing.get("red_risk", 0.0))
        value = self.config.base_value
        value *= 0.5 + 0.5 * hidden
        value *= 0.75 + 0.25 * quality
        value *= 0.5 + 0.5 * customer
        value *= max(0.2, 1.0 - 0.5 * risk)
        return max(1_000_000.0, value)

    def begin_tick(self) -> None:
        self.books = {project_id: LimitOrderBook() for project_id in self.projects}
        for project in self.projects.values():
            if not project.alive:
                continue
            fair = self.fundamental_value(project.id) / max(1, project.shares)
            size = max(1, int(project.shares * self.config.market_maker_size))
            spread = self.config.market_maker_spread
            for agent_id, offset in (("mm_value", spread / 2), ("mm_trend", spread * 1.25)):
                self.books[project.id].add(
                    Order(agent_id, project.id, "buy", size, fair * (1 - offset))
                )
                self.books[project.id].add(
                    Order(agent_id, project.id, "sell", size, fair * (1 + offset))
                )

    def add_orders(self, raw_orders: list[dict[str, Any]]) -> list[str]:
        errors: list[str] = []
        for raw in raw_orders:
            project_id = str(raw.get("project", ""))
            project = self.projects.get(project_id)
            if project is None or not project.alive:
                errors.append(f"unknown or dead project: {project_id}")
                continue
            side = str(raw.get("side", "")).lower()
            if side not in {"buy", "sell"}:
                errors.append(f"invalid side: {side}")
                continue
            try:
                quantity = int(raw.get("quantity", 0))
                price = float(raw.get("limit_price", 0.0))
            except (TypeError, ValueError):
                errors.append(f"invalid quantity/price: {raw}")
                continue
            if quantity <= 0 or price <= 0:
                errors.append(f"non-positive quantity/price: {raw}")
                continue
            short = bool(raw.get("short", False)) and side == "sell"
            if short:
                cap = int(project.shares * self.config.margin_ratio)
                if project.short_interest + quantity > cap:
                    errors.append(
                        f"short interest exceeds margin cap for {project_id}"
                    )
                    continue
                project.short_interest += quantity
            self.books[project_id].add(
                Order(
                    str(raw.get("agent_id", "capital")),
                    project_id,
                    side,
                    quantity,
                    price,
                    short,
                )
            )
        return errors

    def clear(self) -> list[Trade]:
        trades: list[Trade] = []
        for project_id, book in self.books.items():
            project = self.projects[project_id]
            if not project.alive:
                continue
            book_trades = book.match()
            for trade in book_trades:
                trade.project = project_id
            trades.extend(book_trades)
            if book.last_price is not None:
                project.price = book.last_price
            fair = self.fundamental_value(project_id) / max(1, project.shares)
            blend = max(0.0, min(1.0, self.config.price_impact * 10))
            project.price = project.price * (1 - blend) + fair * blend
            project.price = max(0.01, project.price)
        self.trades.extend(trades)
        self.tick_index += 1
        return trades

    def fund(self, project_id: str, round_name: str, amount: float) -> dict[str, Any]:
        project = self.projects[project_id]
        if not project.alive:
            return {
                "project": project_id,
                "round": round_name,
                "executed": False,
                "reason": "project is dead",
            }
        issue_price = max(0.01, project.price * self.config.funding_discount)
        new_shares = int(amount / issue_price)
        if new_shares <= 0:
            return {
                "project": project_id,
                "round": round_name,
                "executed": False,
                "reason": "price too low",
            }
        old_shares = project.shares
        project.shares += new_shares
        project.cash += amount
        project.price = (project.price * old_shares + amount) / project.shares
        record = {
            "round": round_name,
            "amount": amount,
            "price": round(issue_price, 4),
            "new_shares": new_shares,
            "post_money_shares": project.shares,
        }
        project.funding_history.append(record)
        return {"project": project_id, "round": round_name, "executed": True, **record}

    def settle_tick(
        self,
        stage: str,
        gate_passed: dict[str, bool],
    ) -> dict[str, bool]:
        for project in self.projects.values():
            if not project.alive:
                continue
            project.cash -= self.config.burn_per_tick
            project.short_borrow_cost += (
                project.short_interest
                * project.price
                * self.config.borrow_rate
            )
            if project.market_cap < self.config.kill_market_cap:
                project.low_cap_ticks += 1
            else:
                project.low_cap_ticks = 0

            reasons: list[str] = []
            if project.low_cap_ticks >= self.config.kill_ticks:
                reasons.append("market cap below threshold")
            if project.cash < 0:
                reasons.append("runway exhausted")
            if not gate_passed.get(project.id, True):
                reasons.append("gate failed")
            if reasons:
                project.alive = False
                project.killed_reason = "; ".join(reasons)
                project.price = 0.0
        self._record()
        return {project_id: project.alive for project_id, project in self.projects.items()}

    def winner(self) -> str | None:
        alive = [project for project in self.projects.values() if project.alive]
        if not alive:
            return None
        return max(
            alive,
            key=lambda project: (project.market_cap, sum(project.gate_scores)),
        ).id

    def _record(self) -> None:
        self.history.append(
            {
                "tick": self.tick_index,
                "prices": {
                    project_id: round(project.price, 4)
                    for project_id, project in self.projects.items()
                },
                "market_caps": {
                    project_id: round(project.market_cap, 2)
                    for project_id, project in self.projects.items()
                },
                "alive": {
                    project_id: project.alive
                    for project_id, project in self.projects.items()
                },
            }
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "tick": self.tick_index,
            "history": self.history,
            "trades": [trade.__dict__ for trade in self.trades],
            "projects": {
                project_id: {
                    "id": project.id,
                    "name": project.name,
                    "shares": project.shares,
                    "price": round(project.price, 4),
                    "cash": round(project.cash, 2),
                    "market_cap": round(project.market_cap, 2),
                    "runway": round(project.runway, 3),
                    "alive": project.alive,
                    "killed_reason": project.killed_reason,
                    "funding_history": project.funding_history,
                    "short_interest": project.short_interest,
                    "short_borrow_cost": round(project.short_borrow_cost, 2),
                    "gate_scores": project.gate_scores,
                    "last_filing": project.last_filing,
                }
                for project_id, project in self.projects.items()
            },
        }


def build_market(projects: list[Any], config_data: dict[str, Any]) -> Market:
    config = MarketConfig.from_dict(config_data)
    states = [
        ProjectState(
            id=project.id,
            name=project.name,
            shares=config.initial_shares,
            price=config.initial_price,
            cash=0.0,
            burn_per_tick=config.burn_per_tick,
            risk_profile=project.risk_profile,
        )
        for project in projects
    ]
    return Market(states, config)
