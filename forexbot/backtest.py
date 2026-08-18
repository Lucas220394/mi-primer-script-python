"""Motor de backtest realista: costes, ejecución pesimista y gestión de posición.

Supuestos deliberadamente conservadores (un backtest optimista es una mentira cara):
  * La entrada se ejecuta en la APERTURA de la vela siguiente a la señal.
  * Se paga spread completo por operación, más comisión por lote y slippage.
  * Si en la misma vela se tocan stop y objetivo, se asume que saltó el STOP.
  * Los stops sufren slippage extra (el objetivo, no).
  * Sin datos de tick no se puede saber el orden real intravela: por eso
    cualquier resultado aquí es un techo, no una promesa.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from .risk import Instrument, position_size
from .strategy import Signal, StrategyParams


@dataclass
class ExecConfig:
    equity0: float = 10.0
    risk_pct: float = 2.0
    max_risk_pct_hard: float = 5.0
    slippage_pips_entry: float = 0.2
    slippage_pips_stop: float = 0.5
    swap_per_lot_per_night: float = 0.0
    max_concurrent: int = 1
    min_score: float = 0.0
    compounding: bool = True


@dataclass
class Trade:
    entry_time: pd.Timestamp
    exit_time: Optional[pd.Timestamp]
    side: str
    entry: float
    sl: float
    tp1: float
    tp2: float
    lots: float
    risk_amount: float
    score: float
    exit_price: float = 0.0
    pnl: float = 0.0
    r_multiple: float = 0.0
    costs: float = 0.0
    bars_held: int = 0
    reason: str = ""
    mae_r: float = 0.0        # peor excursión en contra, en R
    mfe_r: float = 0.0        # mejor excursión a favor, en R
    equity_after: float = 0.0


@dataclass
class BacktestResult:
    trades: List[Trade] = field(default_factory=list)
    equity_curve: pd.Series = field(default_factory=lambda: pd.Series(dtype=float))
    skipped_untradable: int = 0
    skipped_score: int = 0
    stats: Dict = field(default_factory=dict)

    def trades_df(self) -> pd.DataFrame:
        if not self.trades:
            return pd.DataFrame()
        return pd.DataFrame([asdict(t) for t in self.trades])


def run_backtest(
    ltf: pd.DataFrame,
    signals: List[Signal],
    inst: Instrument,
    sp: StrategyParams,
    ex: ExecConfig,
    atr_series: Optional[pd.Series] = None,
) -> BacktestResult:
    o = ltf["open"].to_numpy(float)
    h = ltf["high"].to_numpy(float)
    l = ltf["low"].to_numpy(float)
    n = len(ltf)
    atr_arr = (atr_series.to_numpy(float) if atr_series is not None
               else np.full(n, np.nan))

    by_bar: Dict[int, Signal] = {}
    for s in signals:
        by_bar.setdefault(s.bar, s)

    spread_p = inst.pips_to_price(inst.spread_pips)
    slip_e = inst.pips_to_price(ex.slippage_pips_entry)
    slip_s = inst.pips_to_price(ex.slippage_pips_stop)

    equity = ex.equity0
    peak = equity
    res = BacktestResult()
    eq_times: List[pd.Timestamp] = [ltf.index[0]]
    eq_vals: List[float] = [equity]

    open_pos: Optional[dict] = None

    for i in range(n - 1):
        # ---------------------------------------------------- gestionar abierta
        if open_pos is not None:
            pos = open_pos
            pos["bars"] += 1
            hi_, lo_ = h[i], l[i]
            side = pos["side"]
            risk_price = pos["risk_price"]

            # excursiones
            if side == "long":
                pos["mfe"] = max(pos["mfe"], (hi_ - pos["entry"]) / risk_price)
                pos["mae"] = min(pos["mae"], (lo_ - pos["entry"]) / risk_price)
            else:
                pos["mfe"] = max(pos["mfe"], (pos["entry"] - lo_) / risk_price)
                pos["mae"] = min(pos["mae"], (pos["entry"] - hi_) / risk_price)

            closed = False
            # 1) STOP primero (pesimista)
            hit_sl = (lo_ <= pos["sl"]) if side == "long" else (hi_ >= pos["sl"])
            if hit_sl:
                px = pos["sl"] - slip_s if side == "long" else pos["sl"] + slip_s
                _close(pos, px, ltf.index[i], "stop")
                closed = True

            # 2) TP1 parcial
            if not closed and not pos["tp1_done"] and sp.partial_at_tp1 > 0:
                hit = (hi_ >= pos["tp1"]) if side == "long" else (lo_ <= pos["tp1"])
                if hit:
                    _partial(pos, pos["tp1"], sp.partial_at_tp1)
                    pos["tp1_done"] = True
                    if sp.breakeven_after_tp1:
                        pos["sl"] = pos["entry"]

            # 3) TP2 final
            if not closed:
                hit = (hi_ >= pos["tp2"]) if side == "long" else (lo_ <= pos["tp2"])
                if hit:
                    _close(pos, pos["tp2"], ltf.index[i], "objetivo")
                    closed = True

            # 4) trailing por ATR
            if not closed and sp.trail_atr > 0 and np.isfinite(atr_arr[i]):
                if side == "long":
                    pos["sl"] = max(pos["sl"], hi_ - sp.trail_atr * atr_arr[i])
                else:
                    pos["sl"] = min(pos["sl"], lo_ + sp.trail_atr * atr_arr[i])

            # 5) salida por tiempo
            if not closed and pos["bars"] >= sp.max_hold_bars:
                _close(pos, ltf["close"].iloc[i], ltf.index[i], "tiempo")
                closed = True

            if closed:
                t = _finalize(pos, inst, ex, equity)
                equity += t.pnl
                t.equity_after = equity
                res.trades.append(t)
                eq_times.append(t.exit_time)
                eq_vals.append(equity)
                peak = max(peak, equity)
                open_pos = None
                if equity <= 0:
                    break

        # ---------------------------------------------------- abrir nueva
        sig = by_bar.get(i)
        if sig is None or open_pos is not None:
            continue
        if sig.score < ex.min_score:
            res.skipped_score += 1
            continue

        j = i + 1
        raw = o[j]
        if sig.side == "long":
            entry = raw + spread_p + slip_e
            sl = sig.sl
            if entry <= sl:
                continue
            risk_price = entry - sl
            tp1 = entry + sp.tp1_r * risk_price
            tp2 = entry + sp.tp2_r * risk_price
        else:
            entry = raw - slip_e
            sl = sig.sl
            if entry >= sl:
                continue
            risk_price = sl - entry
            tp1 = entry - sp.tp1_r * risk_price
            tp2 = entry - sp.tp2_r * risk_price

        base_equity = equity if ex.compounding else ex.equity0
        sz = position_size(base_equity, ex.risk_pct, entry, sl, inst,
                           ex.max_risk_pct_hard)
        if not sz.tradable or sz.lots <= 0:
            res.skipped_untradable += 1
            continue

        open_pos = {
            "side": sig.side, "entry": entry, "sl": sl, "tp1": tp1, "tp2": tp2,
            "risk_price": risk_price, "lots": sz.lots, "lots_open": sz.lots,
            "risk_amount": sz.risk_amount, "entry_time": ltf.index[j],
            "score": sig.score, "bars": 0, "tp1_done": False,
            "realized_price_pnl": 0.0, "mfe": 0.0, "mae": 0.0,
            "exit_price": 0.0, "exit_time": None, "reason": "",
        }

    # cerrar lo que quede al final de la serie
    if open_pos is not None:
        _close(open_pos, ltf["close"].iloc[-1], ltf.index[-1], "fin de datos")
        t = _finalize(open_pos, inst, ex, equity)
        equity += t.pnl
        t.equity_after = equity
        res.trades.append(t)
        eq_times.append(t.exit_time)
        eq_vals.append(equity)

    res.equity_curve = pd.Series(eq_vals, index=pd.DatetimeIndex(eq_times))
    return res


# --------------------------------------------------------------------- helpers
def _partial(pos: dict, price: float, frac: float) -> None:
    lots = pos["lots"] * frac
    direction = 1.0 if pos["side"] == "long" else -1.0
    pos["realized_price_pnl"] += direction * (price - pos["entry"]) * lots
    pos["lots_open"] -= lots


def _close(pos: dict, price: float, time, reason: str) -> None:
    direction = 1.0 if pos["side"] == "long" else -1.0
    pos["realized_price_pnl"] += direction * (price - pos["entry"]) * pos["lots_open"]
    pos["lots_open"] = 0.0
    pos["exit_price"] = price
    pos["exit_time"] = time
    pos["reason"] = reason


def _finalize(pos: dict, inst: Instrument, ex: ExecConfig, equity: float) -> Trade:
    pip_val = inst.pip_value(pos["entry"])
    pips_pnl = pos["realized_price_pnl"] / inst.pip_size      # ya multiplicado por lotes
    gross = pips_pnl * pip_val
    commission = inst.commission_per_lot_roundturn * pos["lots"]
    nights = max(pos["bars"] // 96, 0)
    swap = ex.swap_per_lot_per_night * pos["lots"] * nights
    pnl = gross - commission - swap
    risk_amount = max(pos["risk_amount"], 1e-12)
    return Trade(
        entry_time=pos["entry_time"], exit_time=pos["exit_time"], side=pos["side"],
        entry=pos["entry"], sl=pos["sl"], tp1=pos["tp1"], tp2=pos["tp2"],
        lots=pos["lots"], risk_amount=pos["risk_amount"], score=pos["score"],
        exit_price=pos["exit_price"], pnl=pnl, r_multiple=pnl / risk_amount,
        costs=commission + swap, bars_held=pos["bars"], reason=pos["reason"],
        mae_r=pos["mae"], mfe_r=pos["mfe"],
    )
