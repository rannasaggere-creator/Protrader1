"""
Position sizing & portfolio-level risk caps.
"""
from __future__ import annotations
from .config import StrategyConfig


def position_size(capital: float, entry: float, stop: float, cfg: StrategyConfig,
                   current_exposure_pct: float = 0.0) -> dict:
    """
    Risk-based sizing: risk only `risk_per_trade_pct` of capital on the entry-to-stop
    distance, then cap by max_position_weight_pct of total equity.
    """
    risk_amount = capital * (cfg.risk_per_trade_pct / 100)
    per_share_risk = max(entry - stop, 0.01)
    qty_by_risk = int(risk_amount / per_share_risk)

    max_value = capital * (cfg.max_position_weight_pct / 100)
    qty_by_weight = int(max_value / entry)

    qty = max(min(qty_by_risk, qty_by_weight), 0)
    position_value = qty * entry
    weight_pct = (position_value / capital) * 100 if capital else 0

    return {
        "qty": qty,
        "position_value": round(position_value, 2),
        "weight_pct": round(weight_pct, 2),
        "risk_amount": round(min(qty, qty_by_risk) * per_share_risk, 2),
        "capped_by": "risk" if qty_by_risk <= qty_by_weight else "weight",
    }


def can_open_new_position(open_positions: int, cfg: StrategyConfig) -> bool:
    return open_positions < cfg.max_open_positions


def sector_exposure_ok(sector: str, sector_weights: dict, new_weight_pct: float, cfg: StrategyConfig) -> bool:
    current = sector_weights.get(sector, 0.0)
    return (current + new_weight_pct) <= cfg.max_sector_weight_pct
