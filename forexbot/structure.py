"""Estructura de mercado: swings, BOS/CHoCH, order blocks y FVG.

Regla de oro de todo el módulo: **nada se puede usar antes de estar confirmado**.
Cada objeto lleva un campo `confirmed_at` (índice entero de la vela en la que la
información ya era pública). El backtest sólo consume objetos cuyo
`confirmed_at <= i`, de modo que no existe lookahead.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Literal, Optional

import numpy as np
import pandas as pd

Side = Literal["bull", "bear"]


@dataclass
class Swing:
    idx: int              # vela donde está el pivote
    confirmed_at: int     # vela donde el pivote quedó confirmado (idx + right)
    price: float
    kind: Side            # "bull" = swing low (suelo), "bear" = swing high (techo)


@dataclass
class Zone:
    """Zona de oferta/demanda (order block, FVG o rango de swing)."""
    kind: Side            # "bull" = demanda (compras), "bear" = oferta (ventas)
    top: float
    bottom: float
    created_at: int       # vela que originó la zona
    confirmed_at: int     # vela desde la que es operable
    source: str           # "ob" | "fvg" | "swing"
    strength: float = 1.0
    atr_ref: float = 0.0      # ATR de la temporalidad de la zona al crearse
    touches: int = 0
    touch_bars: List[int] = field(default_factory=list)
    mitigated_at: Optional[int] = None

    @property
    def mid(self) -> float:
        return (self.top + self.bottom) / 2.0

    @property
    def height(self) -> float:
        return max(self.top - self.bottom, 0.0)

    def touches_before(self, i: int) -> int:
        """Toques ya ocurridos en la vela `i` o antes (uso causal)."""
        return sum(1 for b in self.touch_bars if b <= i)

    def contains(self, price: float) -> bool:
        return self.bottom <= price <= self.top

    def overlaps(self, low: float, high: float) -> bool:
        return not (high < self.bottom or low > self.top)


def find_swings(df: pd.DataFrame, left: int = 3, right: int = 3) -> List[Swing]:
    """Pivotes tipo fractal de Williams (equivalente a ta.pivothigh/pivotlow)."""
    highs = df["high"].to_numpy(dtype=float)
    lows = df["low"].to_numpy(dtype=float)
    n = len(df)
    out: List[Swing] = []
    for i in range(left, n - right):
        win_h = highs[i - left : i + right + 1]
        win_l = lows[i - left : i + right + 1]
        if highs[i] == win_h.max() and (win_h == highs[i]).sum() == 1:
            out.append(Swing(i, i + right, float(highs[i]), "bear"))
        if lows[i] == win_l.min() and (win_l == lows[i]).sum() == 1:
            out.append(Swing(i, i + right, float(lows[i]), "bull"))
    out.sort(key=lambda s: (s.confirmed_at, s.idx))
    return out


def structure_bias(df: pd.DataFrame, swings: List[Swing]) -> pd.Series:
    """Sesgo estructural por vela: +1 alcista, -1 bajista, 0 sin definir.

    Se actualiza con BOS (ruptura a favor) y CHoCH (ruptura en contra), usando
    únicamente swings ya confirmados y cierres de vela.
    """
    n = len(df)
    close = df["close"].to_numpy(dtype=float)
    bias = np.zeros(n, dtype=float)

    pending = sorted(swings, key=lambda s: s.confirmed_at)
    p = 0
    last_high: Optional[float] = None
    last_low: Optional[float] = None
    state = 0.0

    for i in range(n):
        while p < len(pending) and pending[p].confirmed_at <= i:
            s = pending[p]
            if s.kind == "bear":
                last_high = s.price
            else:
                last_low = s.price
            p += 1
        if last_high is not None and close[i] > last_high:
            state = 1.0
            last_high = None          # consumido: espera nuevo techo
        elif last_low is not None and close[i] < last_low:
            state = -1.0
            last_low = None
        bias[i] = state
    return pd.Series(bias, index=df.index, name="bias")


def _impulse_threshold(df: pd.DataFrame, atr_series: pd.Series, mult: float) -> np.ndarray:
    return (atr_series.to_numpy(dtype=float) * mult)


def find_order_blocks(
    df: pd.DataFrame,
    atr_series: pd.Series,
    swings: List[Swing],
    impulse_atr_mult: float = 1.2,
    lookback_break: int = 30,
    max_zones: int = 400,
) -> List[Zone]:
    """Order blocks: última vela contraria antes de un impulso que rompe estructura.

    Condiciones (todas verificables al cierre de la vela de ruptura `i`):
      1. La vela `i` es impulsiva: |close-open| >= impulse_atr_mult * ATR.
      2. Su cierre rompe el último swing confirmado opuesto (BOS).
      3. La zona es el cuerpo+mecha de la última vela contraria previa.
    """
    o = df["open"].to_numpy(dtype=float)
    h = df["high"].to_numpy(dtype=float)
    l = df["low"].to_numpy(dtype=float)
    c = df["close"].to_numpy(dtype=float)
    n = len(df)
    thr = _impulse_threshold(df, atr_series, impulse_atr_mult)

    pending = sorted(swings, key=lambda s: s.confirmed_at)
    p = 0
    last_high: Optional[float] = None
    last_low: Optional[float] = None
    zones: List[Zone] = []

    for i in range(1, n):
        while p < len(pending) and pending[p].confirmed_at <= i:
            s = pending[p]
            if s.kind == "bear":
                last_high = s.price
            else:
                last_low = s.price
            p += 1
        if not np.isfinite(thr[i]) or thr[i] <= 0:
            continue
        rng = abs(c[i] - o[i])
        if rng < thr[i]:
            continue

        bull_break = last_high is not None and c[i] > last_high and c[i] > o[i]
        bear_break = last_low is not None and c[i] < last_low and c[i] < o[i]
        if not (bull_break or bear_break):
            continue

        j = i - 1
        stop = max(0, i - lookback_break)
        if bull_break:
            while j > stop and c[j] >= o[j]:
                j -= 1
            if c[j] < o[j]:
                zones.append(
                    Zone("bull", float(max(h[j], o[j])), float(l[j]), j, i, "ob",
                         strength=float(rng / thr[i]),
                         atr_ref=float(atr_series.iloc[i]))
                )
            last_high = None
        else:
            while j > stop and c[j] <= o[j]:
                j -= 1
            if c[j] > o[j]:
                zones.append(
                    Zone("bear", float(h[j]), float(min(l[j], o[j])), j, i, "ob",
                         strength=float(rng / thr[i]),
                         atr_ref=float(atr_series.iloc[i]))
                )
            last_low = None

    return zones[-max_zones:]


def find_fvg(df: pd.DataFrame, atr_series: pd.Series, min_atr_frac: float = 0.15) -> List[Zone]:
    """Fair Value Gaps (imbalances de 3 velas). Confirmados al cierre de la vela 3."""
    h = df["high"].to_numpy(dtype=float)
    l = df["low"].to_numpy(dtype=float)
    a = atr_series.to_numpy(dtype=float)
    zones: List[Zone] = []
    for i in range(2, len(df)):
        if not np.isfinite(a[i]) or a[i] <= 0:
            continue
        floor = a[i] * min_atr_frac
        if l[i] - h[i - 2] > floor:                      # hueco alcista
            zones.append(Zone("bull", float(l[i]), float(h[i - 2]), i - 1, i, "fvg",
                              atr_ref=float(a[i])))
        elif l[i - 2] - h[i] > floor:                    # hueco bajista
            zones.append(Zone("bear", float(l[i - 2]), float(h[i]), i - 1, i, "fvg",
                              atr_ref=float(a[i])))
    return zones


def update_zone_state(zones: List[Zone], df: pd.DataFrame) -> None:
    """Marca toques y mitigación (precio atravesó la zona por completo)."""
    h = df["high"].to_numpy(dtype=float)
    l = df["low"].to_numpy(dtype=float)
    for z in zones:
        for i in range(z.confirmed_at + 1, len(df)):
            if z.mitigated_at is not None:
                break
            if z.overlaps(l[i], h[i]):
                z.touches += 1
                z.touch_bars.append(i)
            if z.kind == "bull" and l[i] < z.bottom:
                z.mitigated_at = i
            elif z.kind == "bear" and h[i] > z.top:
                z.mitigated_at = i


def merge_zones(zones: List[Zone], tolerance: float = 0.0) -> List[Zone]:
    """Fusiona zonas del mismo tipo que se solapan (evita señales duplicadas)."""
    if not zones:
        return []
    out: List[Zone] = []
    for z in sorted(zones, key=lambda x: (x.kind, x.bottom)):
        merged = False
        for w in out:
            if w.kind != z.kind:
                continue
            if z.bottom - tolerance <= w.top and z.top + tolerance >= w.bottom:
                w.top = max(w.top, z.top)
                w.bottom = min(w.bottom, z.bottom)
                w.confirmed_at = min(w.confirmed_at, z.confirmed_at)
                w.strength = max(w.strength, z.strength)
                merged = True
                break
        if not merged:
            out.append(z)
    return out
