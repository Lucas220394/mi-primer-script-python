"""Estrategia MTF-Zone: zona en temporalidad alta, gatillo en temporalidad baja.

Flujo (exactamente el que describes al operar a mano, pero sistematizado):

  1. HTF (H4/D1)  -> ¿dónde estoy? Sesgo estructural + zonas de oferta/demanda.
  2. Precio llega a una zona válida y fresca, a favor del sesgo.
  3. LTF (M15/M5) -> ¿qué está haciendo el precio ahí? Se exige un CHoCH
     (cambio de carácter) a favor + vela de confirmación.
  4. Entrada al cierre del gatillo, stop al otro lado de la zona + colchón ATR,
     objetivos por múltiplos de R y por la zona opuesta del HTF.

Todo el cálculo es causal: en la vela `i` sólo se usa información disponible
al cierre de `i`. El HTF se mapea con `searchsorted` a la última vela HTF
**cerrada** antes del cierre de la vela LTF actual.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from . import indicators as I
from . import structure as S


@dataclass
class StrategyParams:
    # --- Temporalidades ---
    htf: str = "H4"
    ltf: str = "M15"

    # --- Estructura ---
    swing_left: int = 3
    swing_right: int = 3
    htf_swing_left: int = 3
    htf_swing_right: int = 3

    # --- Zonas HTF ---
    impulse_atr_mult: float = 1.2
    use_fvg: bool = True
    max_zone_touches: int = 1          # 0 = sólo zonas vírgenes
    zone_max_age_bars: int = 120       # en velas HTF
    zone_atr_max: float = 3.0          # descarta zonas demasiado anchas

    # --- Gatillo LTF ---
    trigger_window: int = 20           # velas LTF para confirmar tras tocar zona
    choch_lookback_slack: int = 2      # tolerancia de velas al buscar el micro-pivote
    require_choch: bool = True
    require_candle: bool = True
    pin_wick_ratio: float = 1.8

    # --- Filtros ---
    atr_period: int = 14
    min_atr_pct: float = 0.0002        # volatilidad mínima (ATR/precio)
    adx_min: float = 0.0               # 0 = desactivado; 18-20 filtra rangos
    ema_trend: int = 200               # filtro de tendencia HTF (0 = off)
    sessions: Optional[List[str]] = None   # ["london", "ny"]
    trade_days: tuple = (0, 1, 2, 3, 4)    # lunes..viernes
    news_blackout: List[str] = field(default_factory=list)  # ISO UTC
    news_blackout_minutes: int = 30

    # --- Salidas ---
    sl_buffer_atr: float = 0.5
    invalidate_atr: float = 1.0        # cierre mas alla de la zona = setup muerto
    min_sl_atr: float = 1.0
    max_sl_atr: float = 5.0
    sl_beyond_zone: bool = True        # si la zona es estrecha, stop tras la zona
    tp1_r: float = 1.0
    tp2_r: float = 3.0
    partial_at_tp1: float = 0.5        # fracción cerrada en TP1
    breakeven_after_tp1: bool = True
    trail_atr: float = 0.0             # 0 = sin trailing; 2.0 = trailing 2*ATR
    max_hold_bars: int = 96            # salida por tiempo (velas LTF)


SESSIONS_UTC = {
    "sydney": (21, 6),
    "tokyo": (0, 9),
    "london": (7, 16),
    "ny": (12, 21),
    "london_ny_overlap": (12, 16),
}


@dataclass
class Signal:
    time: pd.Timestamp
    bar: int
    side: str                  # "long" | "short"
    entry: float
    sl: float
    tp1: float
    tp2: float
    atr: float
    score: float
    zone_top: float
    zone_bottom: float
    reasons: List[str] = field(default_factory=list)


def _last_pivot_since(pivots: List[tuple], since_bar: int) -> Optional[float]:
    """Precio del último pivote confirmado cuyo vértice cae en `since_bar` o después."""
    for idx, price in reversed(pivots):
        if idx >= since_bar:
            return price
        break_early = idx < since_bar
        if break_early:
            return None
    return None


def _in_session(ts: pd.Timestamp, sessions: Optional[List[str]]) -> bool:
    if not sessions:
        return True
    h = ts.hour
    for s in sessions:
        start, end = SESSIONS_UTC[s]
        if start <= end:
            if start <= h < end:
                return True
        elif h >= start or h < end:      # sesión que cruza medianoche
            return True
    return False


def _in_blackout(ts: pd.Timestamp, blackout: List[pd.Timestamp], minutes: int) -> bool:
    if not blackout:
        return False
    delta = pd.Timedelta(minutes=minutes)
    for t in blackout:
        if abs(ts - t) <= delta:
            return True
    return False


class MTFZoneStrategy:
    def __init__(self, params: StrategyParams | None = None):
        self.p = params or StrategyParams()

    # ------------------------------------------------------------------ setup
    def prepare(self, ltf: pd.DataFrame, htf: pd.DataFrame) -> Dict:
        p = self.p
        ctx: Dict = {}

        ctx["ltf_atr"] = I.atr(ltf, p.atr_period)
        ctx["htf_atr"] = I.atr(htf, p.atr_period)
        ctx["ltf_adx"] = I.adx(ltf, 14) if p.adx_min > 0 else None
        ctx["htf_ema"] = I.ema(htf["close"], p.ema_trend) if p.ema_trend else None

        htf_swings = S.find_swings(htf, p.htf_swing_left, p.htf_swing_right)
        ctx["htf_bias"] = S.structure_bias(htf, htf_swings)

        zones = S.find_order_blocks(htf, ctx["htf_atr"], htf_swings, p.impulse_atr_mult)
        if p.use_fvg:
            zones += S.find_fvg(htf, ctx["htf_atr"])
        S.update_zone_state(zones, htf)
        ctx["zones"] = sorted(zones, key=lambda z: z.confirmed_at)

        ctx["ltf_swings"] = S.find_swings(ltf, p.swing_left, p.swing_right)
        ctx["bull_engulf"] = I.is_bullish_engulfing(ltf)
        ctx["bear_engulf"] = I.is_bearish_engulfing(ltf)
        ctx["bull_pin"] = I.is_bullish_pin(ltf, p.pin_wick_ratio)
        ctx["bear_pin"] = I.is_bearish_pin(ltf, p.pin_wick_ratio)

        # Mapa LTF -> última vela HTF CERRADA (sin lookahead).
        htf_open = htf.index.to_numpy()
        tf_delta = (htf.index[1] - htf.index[0]) if len(htf) > 1 else pd.Timedelta(0)
        htf_close_time = htf.index + tf_delta
        ctx["htf_idx_for_ltf"] = np.searchsorted(
            htf_close_time.to_numpy(), ltf.index.to_numpy(), side="right"
        ) - 1
        ctx["htf_open"] = htf_open
        ctx["blackout"] = [pd.Timestamp(t, tz="UTC") if pd.Timestamp(t).tz is None
                           else pd.Timestamp(t) for t in p.news_blackout]
        return ctx

    # ------------------------------------------------------------- generación
    def generate(self, ltf: pd.DataFrame, htf: pd.DataFrame) -> List[Signal]:
        p = self.p
        ctx = self.prepare(ltf, htf)

        o = ltf["open"].to_numpy(float)
        h = ltf["high"].to_numpy(float)
        l = ltf["low"].to_numpy(float)
        c = ltf["close"].to_numpy(float)
        n = len(ltf)
        atr_l = ctx["ltf_atr"].to_numpy(float)
        adx_l = ctx["ltf_adx"].to_numpy(float) if ctx["ltf_adx"] is not None else None
        bias = ctx["htf_bias"].to_numpy(float)
        hmap = ctx["htf_idx_for_ltf"]
        htf_close = htf["close"].to_numpy(float)
        htf_ema = ctx["htf_ema"].to_numpy(float) if ctx["htf_ema"] is not None else None
        zones = ctx["zones"]

        be = ctx["bull_engulf"].to_numpy(bool)
        se = ctx["bear_engulf"].to_numpy(bool)
        bp = ctx["bull_pin"].to_numpy(bool)
        sp = ctx["bear_pin"].to_numpy(bool)

        # swings LTF disponibles por vela (para detectar el CHoCH)
        ltf_swings = sorted(ctx["ltf_swings"], key=lambda s: s.confirmed_at)
        sw_ptr = 0
        conf_highs: List[tuple] = []      # (idx_pivote, precio) ya confirmados
        conf_lows: List[tuple] = []

        # estado de "setup armado" por dirección
        armed: Dict[str, Optional[dict]] = {"long": None, "short": None}
        signals: List[Signal] = []
        stats = {"armados": 0, "choch": 0, "vela": 0,
                 "sl_fuera_rango": 0, "caducados": 0, "invalidados": 0}

        for i in range(n):
            # --- swings LTF confirmados hasta aquí ---
            while sw_ptr < len(ltf_swings) and ltf_swings[sw_ptr].confirmed_at <= i:
                sw = ltf_swings[sw_ptr]
                (conf_highs if sw.kind == "bear" else conf_lows).append((sw.idx, sw.price))
                sw_ptr += 1

            hi = int(hmap[i])
            if hi < 1 or not np.isfinite(atr_l[i]) or atr_l[i] <= 0:
                continue

            ts = ltf.index[i]
            a = atr_l[i]

            # ---------------- filtros de contexto ----------------
            ok_ctx = True
            if ts.dayofweek not in p.trade_days:
                ok_ctx = False
            if not _in_session(ts, p.sessions):
                ok_ctx = False
            if _in_blackout(ts, ctx["blackout"], p.news_blackout_minutes):
                ok_ctx = False
            if a / max(c[i], 1e-9) < p.min_atr_pct:
                ok_ctx = False
            if adx_l is not None and (not np.isfinite(adx_l[i]) or adx_l[i] < p.adx_min):
                ok_ctx = False

            htf_dir = bias[hi]
            if htf_ema is not None and np.isfinite(htf_ema[hi]):
                if htf_dir > 0 and htf_close[hi] < htf_ema[hi]:
                    htf_dir = 0.0
                if htf_dir < 0 and htf_close[hi] > htf_ema[hi]:
                    htf_dir = 0.0

            # ---------------- 1) armar setup al tocar zona ----------------
            if ok_ctx and htf_dir != 0:
                want = "bull" if htf_dir > 0 else "bear"
                side = "long" if want == "bull" else "short"
                if armed[side] is None:
                    z = self._active_zone(zones, want, hi, l[i], h[i], a)
                    if z is not None:
                        armed[side] = {"zone": z, "since": i, "candle": False,
                                       "ext": l[i] if side == "long" else h[i]}
                        stats["armados"] += 1

            # ---------------- 2) caducidad / invalidación ----------------
            for side in ("long", "short"):
                st = armed[side]
                if st is None:
                    continue
                if i - st["since"] > p.trigger_window:
                    armed[side] = None
                    stats["caducados"] += 1
                    continue
                z = st["zone"]
                if side == "long":
                    st["ext"] = min(st["ext"], l[i])
                    if be[i] or bp[i]:
                        st["candle"] = True
                    if c[i] < z.bottom - p.invalidate_atr * a:
                        armed[side] = None
                        stats["invalidados"] += 1
                else:
                    st["ext"] = max(st["ext"], h[i])
                    if se[i] or sp[i]:
                        st["candle"] = True
                    if c[i] > z.top + p.invalidate_atr * a:
                        armed[side] = None
                        stats["invalidados"] += 1

            # ---------------- 3) gatillo LTF ----------------
            for side in ("long", "short"):
                st = armed[side]
                if st is None or not ok_ctx:
                    continue
                z = st["zone"]
                reasons = [f"HTF {'alcista' if side == 'long' else 'bajista'}",
                           f"zona {z.source} {z.bottom:.5f}-{z.top:.5f}",
                           f"toques={z.touches_before(hi)}"]

                # CHoCH = ruptura de la micro-estructura formada DENTRO de la
                # reacción en zona (no del último swing macro: eso ya es un BOS
                # tardío y llega cuando el movimiento se ha ido).
                choch = True
                if p.require_choch:
                    level = _last_pivot_since(
                        conf_highs if side == "long" else conf_lows,
                        st["since"] - p.choch_lookback_slack,
                    )
                    if level is None:
                        continue
                    choch = c[i] > level if side == "long" else c[i] < level
                    if not choch:
                        continue
                    reasons.append(f"CHoCH LTF en {level:.5f}")
                    stats["choch"] += 1

                candle = True
                if p.require_candle:
                    now = (be[i] or bp[i]) if side == "long" else (se[i] or sp[i])
                    candle = bool(now or st["candle"])
                    if candle:
                        reasons.append("vela de confirmacion")
                        stats["vela"] += 1
                if not candle:
                    continue

                entry = c[i]
                if side == "long":
                    sl = st["ext"] - p.sl_buffer_atr * a
                    if p.sl_beyond_zone and z.height <= p.max_sl_atr * a:
                        sl = min(sl, z.bottom - p.sl_buffer_atr * a)
                    sl = min(sl, entry - p.min_sl_atr * a)
                    risk = entry - sl
                    if risk <= 0 or risk > p.max_sl_atr * a:
                        armed[side] = None
                        stats["sl_fuera_rango"] += 1
                        continue
                    tp1, tp2 = entry + p.tp1_r * risk, entry + p.tp2_r * risk
                else:
                    sl = st["ext"] + p.sl_buffer_atr * a
                    if p.sl_beyond_zone and z.height <= p.max_sl_atr * a:
                        sl = max(sl, z.top + p.sl_buffer_atr * a)
                    sl = max(sl, entry + p.min_sl_atr * a)
                    risk = sl - entry
                    if risk <= 0 or risk > p.max_sl_atr * a:
                        armed[side] = None
                        stats["sl_fuera_rango"] += 1
                        continue
                    tp1, tp2 = entry - p.tp1_r * risk, entry - p.tp2_r * risk

                score = self._score(z, i - st["since"], a, risk, adx_l, i)
                signals.append(Signal(ts, i, side, entry, sl, tp1, tp2, a, score,
                                      z.top, z.bottom, reasons))
                armed[side] = None
                armed["short" if side == "long" else "long"] = None

        self.stats = stats
        return signals

    # ------------------------------------------------------------- auxiliares
    def _active_zone(self, zones, kind, hi, low, high, atr_val):
        """Zona válida más cercana al precio, ya confirmada y no mitigada."""
        p = self.p
        best = None
        best_dist = float("inf")
        for z in zones:
            if z.kind != kind or z.confirmed_at > hi:
                continue
            if z.mitigated_at is not None and z.mitigated_at <= hi:
                continue
            if hi - z.confirmed_at > p.zone_max_age_bars:
                continue
            if z.touches_before(hi) > p.max_zone_touches:
                continue
            ref = z.atr_ref if z.atr_ref > 0 else atr_val
            if ref > 0 and z.height > p.zone_atr_max * ref:
                continue
            if not z.overlaps(low, high):
                continue
            dist = abs(z.mid - (low + high) / 2.0)
            if dist < best_dist:
                best, best_dist = z, dist
        return best

    def _score(self, zone, bars_to_trigger, atr_val, risk, adx_l, i) -> float:
        """Puntuación 0-100 de confluencia. Sirve para filtrar las mejores."""
        s = 50.0
        s += 15.0 if not zone.touch_bars else 0.0
        s += min(zone.strength * 5.0, 15.0)
        s += 10.0 if bars_to_trigger <= 4 else 0.0
        if atr_val > 0:
            s += 10.0 if risk <= 1.5 * atr_val else 0.0
        if adx_l is not None and np.isfinite(adx_l[i]):
            s += min(max(adx_l[i] - 20.0, 0.0), 10.0)
        return float(min(s, 100.0))
