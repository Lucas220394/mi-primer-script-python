"""Estrategia RANGO NY + toma de liquidez (barrido) — pensada para XAU/USD en M30.

Reglas implementadas, tal cual la especificación:

  1. RANGO: máximo y mínimo entre las 10:00 y las 13:00 hora de Uruguay
     (UTC-3, sin horario de verano).
  2. Pasada esa hora, se espera una TOMA DE LIQUIDEZ en M30: el precio deja una
     mecha fuera del rango y CIERRA otra vez dentro.
  3. Se espera SIEMPRE al cierre de la vela M30. Nada se decide en vela viva.
  4. FILTRO DE COLOR:
        · barrido del MÁXIMO  -> la vela del barrido debe cerrar ROJA  -> venta
        · barrido del MÍNIMO  -> la vela del barrido debe cerrar VERDE -> compra
        · en cualquier otro caso, se descarta.
  5. DOS OPERACIONES con el mismo stop:
        · A -> R:R 1:1,2  (o mitad del rango, configurable)
        · B -> TP en el extremo opuesto del rango
  6. ENTRADA en la apertura de la vela siguiente. Sin cambiar de temporalidad.
  7. STOP unos puntos más allá de la mecha del barrido.

Todo se decide con velas cerradas, así que no hay lookahead por construcción.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from . import indicators as I
from .risk import Instrument, position_size


@dataclass
class NYRangeParams:
    # --- ventana horaria (hora LOCAL de `tz`) ---
    tz: str = "America/Montevideo"
    range_start: str = "10:00"
    range_end: str = "13:00"        # fin del rango = inicio de la búsqueda
    sweep_end: str = "18:00"        # después de esta hora ya no se busca barrido

    # --- validación del rango ---
    min_range: float = 0.0          # ancho mínimo en precio (0 = sin filtro)
    max_range: float = 0.0          # ancho máximo en precio (0 = sin filtro)

    # --- barrido ---
    require_close_inside: bool = True   # la vela debe volver DENTRO del rango
    require_candle_color: bool = True   # roja arriba / verde abajo
    max_signals_per_day: int = 1

    # --- stop ---
    sl_buffer: float = 0.50         # en precio (0,50 USD en oro)
    sl_buffer_atr: float = 0.0      # alternativa por ATR (0 = off); se usa el mayor

    # --- objetivos ---
    tp_a_mode: str = "rr"           # "rr" | "mid_range" | "nearest"
    tp_a_rr: float = 1.2
    min_rr_b: float = 0.0           # descarta setups cuya B no llega a este R:R
    move_b_to_be_after_a: bool = False

    # --- gestión ---
    max_hold_bars: int = 20         # velas M30 (20 = 10 horas)
    close_at_session_end: bool = True


@dataclass
class NYSignal:
    day: str
    time: pd.Timestamp
    bar: int                # vela del barrido (la señal); se entra en bar+1
    side: str               # "long" | "short"
    entry: float            # apertura de la vela siguiente
    sl: float
    tp_a: float
    tp_b: float
    range_high: float
    range_low: float
    range_width: float
    sweep_extreme: float    # la mecha que tomó la liquidez
    risk: float
    rr_a: float
    rr_b: float
    notes: List[str] = field(default_factory=list)


def _hhmm(text: str) -> Tuple[int, int]:
    h, m = text.split(":")
    return int(h), int(m)


def _minutes(ts_local: pd.DatetimeIndex) -> np.ndarray:
    return ts_local.hour.to_numpy() * 60 + ts_local.minute.to_numpy()


def find_signals(df: pd.DataFrame, p: NYRangeParams,
                 atr_series: Optional[pd.Series] = None) -> List[NYSignal]:
    """Devuelve las señales de barrido, una por día como máximo (configurable)."""
    tz = ZoneInfo(p.tz)
    local = df.index.tz_convert(tz)
    mins = _minutes(local)
    days = local.strftime("%Y-%m-%d")

    rs = sum(x * y for x, y in zip(_hhmm(p.range_start), (60, 1)))
    re_ = sum(x * y for x, y in zip(_hhmm(p.range_end), (60, 1)))
    se = sum(x * y for x, y in zip(_hhmm(p.sweep_end), (60, 1)))

    o = df["open"].to_numpy(float)
    h = df["high"].to_numpy(float)
    l = df["low"].to_numpy(float)
    c = df["close"].to_numpy(float)
    n = len(df)
    atr = (atr_series.to_numpy(float) if atr_series is not None
           else np.full(n, np.nan))

    signals: List[NYSignal] = []

    for day in pd.unique(days):
        mask = days == day
        idx = np.flatnonzero(mask)
        if idx.size == 0:
            continue

        in_range = idx[(mins[idx] >= rs) & (mins[idx] < re_)]
        if in_range.size < 2:
            continue                       # sesión incompleta o festivo

        rng_hi = float(h[in_range].max())
        rng_lo = float(l[in_range].min())
        width = rng_hi - rng_lo
        if width <= 0:
            continue
        if p.min_range > 0 and width < p.min_range:
            continue
        if p.max_range > 0 and width > p.max_range:
            continue
        mid = (rng_hi + rng_lo) / 2.0

        hunting = idx[(mins[idx] >= re_) & (mins[idx] < se)]
        found = 0

        for i in hunting:
            if found >= p.max_signals_per_day:
                break
            if i + 1 >= n or days[i + 1] != day:
                continue               # sin vela siguiente en la misma sesión

            # ---- barrido del MÁXIMO -> venta ----
            swept_high = h[i] > rng_hi
            back_inside = (c[i] < rng_hi) if p.require_close_inside else True
            red = (c[i] < o[i]) if p.require_candle_color else True

            # ---- barrido del MÍNIMO -> compra ----
            swept_low = l[i] < rng_lo
            back_inside_lo = (c[i] > rng_lo) if p.require_close_inside else True
            green = (c[i] > o[i]) if p.require_candle_color else True

            side = None
            if swept_high and back_inside and red:
                side = "short"
            elif swept_low and back_inside_lo and green:
                side = "long"
            elif swept_high or swept_low:
                continue               # hubo barrido pero no cumplió el filtro

            if side is None:
                continue

            buffer_ = p.sl_buffer
            if p.sl_buffer_atr > 0 and np.isfinite(atr[i]):
                buffer_ = max(buffer_, p.sl_buffer_atr * atr[i])

            entry = float(o[i + 1])
            if side == "short":
                sl = float(h[i]) + buffer_
                risk = sl - entry
                if risk <= 0:
                    continue
                tp_b = rng_lo
                tp_rr = entry - p.tp_a_rr * risk
                tp_a = (tp_rr if p.tp_a_mode == "rr" else
                        mid if p.tp_a_mode == "mid_range" else
                        max(tp_rr, mid))          # "nearest": el más cercano
                if tp_a <= tp_b:
                    tp_a = max(tp_a, tp_b)        # A nunca más lejos que B
                if tp_a >= entry or tp_b >= entry:
                    continue
                sweep_ext = float(h[i])
            else:
                sl = float(l[i]) - buffer_
                risk = entry - sl
                if risk <= 0:
                    continue
                tp_b = rng_hi
                tp_rr = entry + p.tp_a_rr * risk
                tp_a = (tp_rr if p.tp_a_mode == "rr" else
                        mid if p.tp_a_mode == "mid_range" else
                        min(tp_rr, mid))
                if tp_a >= tp_b:
                    tp_a = min(tp_a, tp_b)
                if tp_a <= entry or tp_b <= entry:
                    continue
                sweep_ext = float(l[i])

            rr_b_val = abs(tp_b - entry) / risk
            if p.min_rr_b > 0 and rr_b_val < p.min_rr_b:
                continue        # geometria pobre: el rango no paga el stop

            signals.append(NYSignal(
                day=str(day), time=df.index[i], bar=int(i), side=side,
                entry=entry, sl=float(sl), tp_a=float(tp_a), tp_b=float(tp_b),
                range_high=rng_hi, range_low=rng_lo, range_width=width,
                sweep_extreme=sweep_ext, risk=float(risk),
                rr_a=float(abs(tp_a - entry) / risk),
                rr_b=float(rr_b_val),
                notes=[f"rango {rng_lo:.2f}-{rng_hi:.2f} ({width:.2f})",
                       f"barrido {'maximo' if side == 'short' else 'minimo'} "
                       f"en {sweep_ext:.2f}",
                       f"vela {'roja' if side == 'short' else 'verde'} confirmada"],
            ))
            found += 1

    return signals


# --------------------------------------------------------------------- backtest
@dataclass
class NYExec:
    equity0: float = 1000.0
    risk_pct: float = 1.0          # riesgo TOTAL por señal (las dos operaciones)
    split_risk: bool = True        # True -> cada operación arriesga la mitad
    max_risk_pct_hard: float = 5.0
    slippage_entry: float = 0.05   # en precio
    slippage_stop: float = 0.10
    compounding: bool = True


def _simulate_one(df: pd.DataFrame, start: int, side: str, entry: float,
                  sl: float, tp: float, max_bars: int,
                  slip_stop: float, day: str, days: np.ndarray,
                  close_at_session_end: bool) -> Dict:
    """Recorre las velas desde `start` y resuelve una operación.

    Pesimista: si una vela toca stop y objetivo, se asume el STOP.
    """
    h = df["high"].to_numpy(float)
    l = df["low"].to_numpy(float)
    c = df["close"].to_numpy(float)
    risk = abs(entry - sl)
    mae = mfe = 0.0

    for k in range(start, min(start + max_bars, len(df))):
        if close_at_session_end and days[k] != day:
            return {"exit": float(c[k - 1]), "bar": k - 1, "reason": "fin de sesion",
                    "mae": mae, "mfe": mfe}
        if side == "long":
            mfe = max(mfe, (h[k] - entry) / risk)
            mae = min(mae, (l[k] - entry) / risk)
            if l[k] <= sl:
                return {"exit": sl - slip_stop, "bar": k, "reason": "stop",
                        "mae": mae, "mfe": mfe}
            if h[k] >= tp:
                return {"exit": tp, "bar": k, "reason": "objetivo",
                        "mae": mae, "mfe": mfe}
        else:
            mfe = max(mfe, (entry - l[k]) / risk)
            mae = min(mae, (entry - h[k]) / risk)
            if h[k] >= sl:
                return {"exit": sl + slip_stop, "bar": k, "reason": "stop",
                        "mae": mae, "mfe": mfe}
            if l[k] <= tp:
                return {"exit": tp, "bar": k, "reason": "objetivo",
                        "mae": mae, "mfe": mfe}

    last = min(start + max_bars, len(df)) - 1
    return {"exit": float(c[last]), "bar": last, "reason": "tiempo",
            "mae": mae, "mfe": mfe}


def run_ny_backtest(df: pd.DataFrame, signals: List[NYSignal], inst: Instrument,
                    p: NYRangeParams, ex: NYExec) -> Dict:
    """Simula las DOS operaciones de cada señal de forma independiente."""
    tz = ZoneInfo(p.tz)
    days = df.index.tz_convert(tz).strftime("%Y-%m-%d").to_numpy()
    spread_p = inst.pips_to_price(inst.spread_pips)

    equity = ex.equity0
    rows: List[Dict] = []
    eq_times = [df.index[0]]
    eq_vals = [equity]
    skipped = 0

    for s in signals:
        start = s.bar + 1
        if start >= len(df):
            continue
        entry = (s.entry + spread_p + ex.slippage_entry if s.side == "long"
                 else s.entry - ex.slippage_entry)
        sl = s.sl
        risk_price = abs(entry - sl)
        if risk_price <= 0:
            continue

        pct = ex.risk_pct / 2.0 if ex.split_risk else ex.risk_pct
        base = equity if ex.compounding else ex.equity0
        sz = position_size(base, pct, entry, sl, inst, ex.max_risk_pct_hard)
        if not sz.tradable or sz.lots <= 0:
            skipped += 1
            continue

        pip_val = inst.pip_value(entry)
        for label, tp in (("A", s.tp_a), ("B", s.tp_b)):
            r = _simulate_one(df, start, s.side, entry, sl, tp, p.max_hold_bars,
                              ex.slippage_stop, s.day, days, p.close_at_session_end)
            direction = 1.0 if s.side == "long" else -1.0
            pnl_price = direction * (r["exit"] - entry)
            gross = (pnl_price / inst.pip_size) * pip_val * sz.lots
            commission = inst.commission_per_lot_roundturn * sz.lots
            pnl = gross - commission
            equity += pnl
            rows.append({
                "day": s.day, "entry_time": df.index[start],
                "exit_time": df.index[r["bar"]], "operacion": label,
                "side": s.side, "entry": entry, "sl": sl, "tp": tp,
                "exit_price": r["exit"], "lots": sz.lots,
                "risk_amount": sz.risk_amount, "pnl": pnl,
                "r_multiple": pnl / max(sz.risk_amount, 1e-12),
                "rr_objetivo": abs(tp - entry) / risk_price,
                "costs": commission, "reason": r["reason"],
                "bars_held": r["bar"] - start + 1,
                "mae_r": r["mae"], "mfe_r": r["mfe"],
                "range_width": s.range_width, "equity_after": equity,
            })
            eq_times.append(df.index[r["bar"]])
            eq_vals.append(equity)

    trades = pd.DataFrame(rows)
    if not trades.empty:
        trades = trades.sort_values("exit_time").reset_index(drop=True)
    curve = pd.Series(eq_vals, index=pd.DatetimeIndex(eq_times)).sort_index()
    return {"trades": trades, "equity_curve": curve, "skipped_untradable": skipped}


def por_operacion(trades: pd.DataFrame) -> pd.DataFrame:
    """Desglose separado de la operación A y la B. Casi siempre tienen perfiles
    muy distintos: A gana a menudo poco, B gana poco a menudo pero mucho."""
    if trades.empty:
        return pd.DataFrame()
    out = []
    for label, g in trades.groupby("operacion"):
        wins = g[g["r_multiple"] > 0]
        out.append({
            "operacion": label,
            "trades": len(g),
            "win_rate_%": round(100.0 * len(wins) / len(g), 1),
            "R_medio": round(float(g["r_multiple"].mean()), 3),
            "R_total": round(float(g["r_multiple"].sum()), 2),
            "pnl": round(float(g["pnl"].sum()), 2),
            "rr_objetivo_medio": round(float(g["rr_objetivo"].mean()), 2),
        })
    return pd.DataFrame(out)
