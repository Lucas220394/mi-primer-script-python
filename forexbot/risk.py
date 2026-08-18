"""Gestión de riesgo: especificación del instrumento, stop loss y tamaño de posición.

Esta es la parte que decide si una cuenta sobrevive. La estrategia sólo decide
*dónde* entrar; el riesgo decide *cuánto* y *hasta dónde aguantas*.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import math


@dataclass
class Instrument:
    """Especificación del símbolo tal y como la publica tu bróker.

    value_per_pip_per_lot: cuánto vale 1 pip con 1 lote, en la divisa de la
    cuenta. Si tu par no cotiza contra la divisa de la cuenta (p.ej. USDJPY con
    cuenta en USD), déjalo en None y se aproxima con el precio actual.
    """
    symbol: str
    pip_size: float = 0.0001
    contract_size: float = 100_000.0
    min_lot: float = 0.01
    lot_step: float = 0.01
    max_lot: float = 100.0
    spread_pips: float = 1.0
    commission_per_lot_roundturn: float = 0.0
    value_per_pip_per_lot: Optional[float] = None
    quote_is_account_ccy: bool = True
    base_is_account_ccy: bool = False

    def pip_value(self, price: float) -> float:
        """Valor de 1 pip con 1 lote, en divisa de la cuenta."""
        if self.value_per_pip_per_lot is not None:
            return self.value_per_pip_per_lot
        raw = self.pip_size * self.contract_size          # en divisa cotizada
        if self.quote_is_account_ccy:
            return raw
        if self.base_is_account_ccy:                      # p.ej. USDJPY, cuenta USD
            return raw / max(price, 1e-9)
        return raw                                        # aproximación

    def price_to_pips(self, price_distance: float) -> float:
        return price_distance / self.pip_size

    def pips_to_price(self, pips: float) -> float:
        return pips * self.pip_size

    def round_lots(self, lots: float) -> float:
        if lots <= 0:
            return 0.0
        steps = math.floor(lots / self.lot_step + 1e-9)
        return min(max(steps * self.lot_step, 0.0), self.max_lot)


# Presets habituales. Verifica siempre contra la ficha de TU bróker.
PRESETS = {
    # --- Forex mayores (cuenta en USD) ---
    "EURUSD": Instrument("EURUSD", 0.0001, 100_000, spread_pips=0.8),
    "GBPUSD": Instrument("GBPUSD", 0.0001, 100_000, spread_pips=1.2),
    "AUDUSD": Instrument("AUDUSD", 0.0001, 100_000, spread_pips=1.0),
    "USDJPY": Instrument("USDJPY", 0.01, 100_000, spread_pips=1.0,
                         quote_is_account_ccy=False, base_is_account_ccy=True),
    # --- Cuenta "nano/cent": lote mínimo 0.001 (imprescindible con 10 USD) ---
    "EURUSD_NANO": Instrument("EURUSD", 0.0001, 100_000, min_lot=0.001,
                              lot_step=0.001, spread_pips=1.0),
    # --- Materias primas ---
    "XAUUSD": Instrument("XAUUSD", 0.1, 100, min_lot=0.01, lot_step=0.01,
                         spread_pips=3.0),          # 1 lote = 100 oz -> 10 USD/pip
    "USOIL":  Instrument("USOIL", 0.01, 1_000, min_lot=0.01, lot_step=0.01,
                         spread_pips=3.0),
    "NATGAS": Instrument("NATGAS", 0.001, 10_000, min_lot=0.01, lot_step=0.01,
                         spread_pips=5.0),
    # --- Cripto / acciones (1 "lote" = 1 unidad; el pip es 1 punto) ---
    "BTCUSD": Instrument("BTCUSD", 1.0, 1, min_lot=0.001, lot_step=0.001,
                         spread_pips=20.0, value_per_pip_per_lot=1.0),
    "ETHUSD": Instrument("ETHUSD", 0.1, 1, min_lot=0.01, lot_step=0.01,
                         spread_pips=5.0, value_per_pip_per_lot=0.1),
    "NVDA":   Instrument("NVDA", 0.01, 1, min_lot=1, lot_step=1,
                         spread_pips=5.0, value_per_pip_per_lot=0.01),
    "TSLA":   Instrument("TSLA", 0.01, 1, min_lot=1, lot_step=1,
                         spread_pips=8.0, value_per_pip_per_lot=0.01),
}


def get_instrument(name: str) -> Instrument:
    key = name.upper().replace("/", "").replace("=X", "").replace("-", "")
    if key in PRESETS:
        return PRESETS[key]
    return Instrument(name)


@dataclass
class SizingResult:
    lots: float
    risk_amount: float
    risk_pct_real: float
    sl_pips: float
    tradable: bool
    reason: str = ""


def position_size(
    equity: float,
    risk_pct: float,
    entry: float,
    stop: float,
    inst: Instrument,
    max_risk_pct_hard: float = 5.0,
) -> SizingResult:
    """Tamaño por riesgo fijo. Si el lote mínimo obliga a arriesgar más de
    `max_risk_pct_hard`, la operación se marca como NO operable.

    Esto es lo que protege una cuenta de 10 USD: es preferible no operar a
    entrar con un tamaño que convierte un stop normal en un margin call.
    """
    sl_price = abs(entry - stop)
    if sl_price <= 0:
        return SizingResult(0.0, 0.0, 0.0, 0.0, False, "stop invalido")
    sl_pips = inst.price_to_pips(sl_price)
    pip_val = inst.pip_value(entry)
    risk_amount = equity * risk_pct / 100.0
    raw_lots = risk_amount / max(sl_pips * pip_val, 1e-12)
    lots = inst.round_lots(raw_lots)

    if lots < inst.min_lot:
        forced = inst.min_lot
        forced_risk = forced * sl_pips * pip_val
        forced_pct = 100.0 * forced_risk / max(equity, 1e-9)
        if forced_pct <= max_risk_pct_hard + 1e-9:
            return SizingResult(forced, forced_risk, forced_pct, sl_pips, True,
                                f"lote minimo: riesgo real {forced_pct:.2f}%")
        return SizingResult(
            0.0, 0.0, forced_pct, sl_pips, False,
            f"NO OPERABLE: el lote minimo ({inst.min_lot}) arriesga "
            f"{forced_pct:.1f}% (> {max_risk_pct_hard}%). Reduce el stop, "
            f"usa cuenta nano/cent o espera a tener mas capital.",
        )

    real_risk = lots * sl_pips * pip_val
    return SizingResult(lots, real_risk, 100.0 * real_risk / max(equity, 1e-9),
                        sl_pips, True)


def stop_from_zone(
    side: str,
    zone_top: float,
    zone_bottom: float,
    atr_value: float,
    buffer_atr: float = 0.5,
    min_sl_atr: float = 1.0,
    entry: Optional[float] = None,
) -> float:
    """Stop estructural: al otro lado de la zona + colchón de ATR.

    El colchón es lo que evita que te barran por la mecha exacta. El mínimo en
    ATR evita stops absurdamente cortos cuando la zona es muy fina.
    """
    if side == "long":
        sl = zone_bottom - buffer_atr * atr_value
        if entry is not None:
            sl = min(sl, entry - min_sl_atr * atr_value)
        return sl
    sl = zone_top + buffer_atr * atr_value
    if entry is not None:
        sl = max(sl, entry + min_sl_atr * atr_value)
    return sl


def kelly_fraction(win_rate: float, avg_win_r: float, avg_loss_r: float = 1.0) -> float:
    """Kelly para apuestas con R asimétrico. Opera SIEMPRE con una fracción
    (1/4 de Kelly o menos): Kelly pleno tiene drawdowns intolerables."""
    if avg_loss_r <= 0 or avg_win_r <= 0:
        return 0.0
    b = avg_win_r / avg_loss_r
    p = win_rate
    q = 1.0 - p
    return max((b * p - q) / b, 0.0)
