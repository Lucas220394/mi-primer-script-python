"""Pruebas de la estrategia RANGO NY + toma de liquidez.

Escenarios construidos a mano: cada test fabrica un día de velas M30 con una
situación concreta y comprueba que la regla se aplica exactamente.
"""
from __future__ import annotations

import os
import sys
import unittest

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from forexbot.ny_range import (NYExec, NYRangeParams, find_signals,
                               run_ny_backtest)
from forexbot.risk import Instrument

# 10:00 Uruguay = 13:00 UTC. El rango son las velas 13:00..15:30 UTC.
BASE = "2026-03-10"


def build_day(rango_ohlc, post_ohlc, base_day: str = BASE) -> pd.DataFrame:
    """Construye un día M30 desde las 13:00 UTC (10:00 UY)."""
    filas = list(rango_ohlc) + list(post_ohlc)
    idx = pd.date_range(f"{base_day} 13:00", periods=len(filas), freq="30min", tz="UTC")
    return pd.DataFrame(
        [{"open": o, "high": h, "low": l, "close": c, "volume": 1.0}
         for o, h, l, c in filas], index=idx)


# rango: 10:00-13:00 UY = 6 velas. Máximo 2410, mínimo 2390.
RANGO = [
    (2400, 2405, 2395, 2402),
    (2402, 2410, 2398, 2405),   # máximo del rango = 2410
    (2405, 2408, 2390, 2395),   # mínimo del rango = 2390
    (2395, 2400, 2392, 2398),
    (2398, 2403, 2394, 2400),
    (2400, 2404, 2396, 2401),
]


class TestDeteccionDeBarrido(unittest.TestCase):
    def test_barrido_del_maximo_con_vela_roja_da_venta(self):
        post = [
            (2408, 2415, 2399, 2404),   # mecha a 2415 > 2410, cierra dentro y ROJA
            (2404, 2406, 2400, 2402),   # vela de entrada
        ]
        df = build_day(RANGO, post)
        sig = find_signals(df, NYRangeParams(sl_buffer=0.5))
        self.assertEqual(len(sig), 1)
        s = sig[0]
        self.assertEqual(s.side, "short")
        self.assertAlmostEqual(s.range_high, 2410.0)
        self.assertAlmostEqual(s.range_low, 2390.0)
        self.assertAlmostEqual(s.entry, 2404.0)          # apertura de la SIGUIENTE
        self.assertAlmostEqual(s.sl, 2415.5)             # mecha + 0,50 de colchón
        self.assertAlmostEqual(s.tp_b, 2390.0)           # extremo opuesto
        self.assertAlmostEqual(s.rr_a, 1.2, places=6)

    def test_barrido_del_minimo_con_vela_verde_da_compra(self):
        post = [
            (2392, 2403, 2385, 2402),   # mecha a 2385 < 2390, cierra dentro y VERDE
            (2402, 2405, 2400, 2404),
        ]
        df = build_day(RANGO, post)
        sig = find_signals(df, NYRangeParams(sl_buffer=0.5))
        self.assertEqual(len(sig), 1)
        s = sig[0]
        self.assertEqual(s.side, "long")
        self.assertAlmostEqual(s.entry, 2402.0)
        self.assertAlmostEqual(s.sl, 2384.5)
        self.assertAlmostEqual(s.tp_b, 2410.0)

    def test_barrido_del_maximo_con_vela_verde_se_descarta(self):
        """Toma liquidez arriba pero cierra VERDE -> fuera."""
        post = [
            (2401, 2415, 2400, 2409),   # verde
            (2409, 2412, 2405, 2407),
        ]
        df = build_day(RANGO, post)
        self.assertEqual(len(find_signals(df, NYRangeParams())), 0)

    def test_barrido_del_minimo_con_vela_roja_se_descarta(self):
        post = [
            (2401, 2402, 2385, 2392),   # roja
            (2392, 2396, 2390, 2394),
        ]
        df = build_day(RANGO, post)
        self.assertEqual(len(find_signals(df, NYRangeParams())), 0)

    def test_cierre_fuera_del_rango_no_es_barrido(self):
        """Rompe y CIERRA fuera: es continuación, no toma de liquidez."""
        post = [
            (2401, 2418, 2400, 2416),   # cierra por encima de 2410
            (2416, 2420, 2412, 2414),
        ]
        df = build_day(RANGO, post)
        self.assertEqual(len(find_signals(df, NYRangeParams())), 0)

    def test_sin_salir_del_rango_no_hay_senal(self):
        post = [(2401, 2408, 2394, 2396), (2396, 2400, 2392, 2398)]
        df = build_day(RANGO, post)
        self.assertEqual(len(find_signals(df, NYRangeParams())), 0)

    def test_solo_una_senal_por_dia(self):
        post = [
            (2408, 2415, 2399, 2404),   # primer barrido válido
            (2404, 2406, 2400, 2402),
            (2405, 2416, 2401, 2403),   # segundo barrido válido, debe ignorarse
            (2403, 2405, 2400, 2401),
        ]
        df = build_day(RANGO, post)
        self.assertEqual(len(find_signals(df, NYRangeParams())), 1)

    def test_barrido_fuera_de_la_ventana_horaria_se_ignora(self):
        """sweep_end = 18:00 UY = 21:00 UTC. Un barrido posterior no cuenta."""
        relleno = [(2400, 2404, 2396, 2401)] * 10   # hasta pasadas las 21:00 UTC
        post = relleno + [(2408, 2415, 2399, 2404), (2404, 2406, 2400, 2402)]
        df = build_day(RANGO, post)
        self.assertEqual(len(find_signals(df, NYRangeParams())), 0)

    def test_colchon_del_stop_configurable(self):
        post = [(2408, 2415, 2399, 2404), (2404, 2406, 2400, 2402)]
        df = build_day(RANGO, post)
        s = find_signals(df, NYRangeParams(sl_buffer=2.0))[0]
        self.assertAlmostEqual(s.sl, 2417.0)


class TestObjetivos(unittest.TestCase):
    def _senal(self, **kw):
        post = [(2408, 2415, 2399, 2404), (2404, 2406, 2400, 2402)]
        df = build_day(RANGO, post)
        return find_signals(df, NYRangeParams(sl_buffer=0.5, **kw))[0]

    def test_modo_rr(self):
        s = self._senal(tp_a_mode="rr", tp_a_rr=1.2)
        riesgo = s.sl - s.entry                      # 11,5
        self.assertAlmostEqual(s.tp_a, s.entry - 1.2 * riesgo, places=6)

    def test_modo_mitad_del_rango(self):
        s = self._senal(tp_a_mode="mid_range")
        self.assertAlmostEqual(s.tp_a, 2400.0)       # (2410 + 2390) / 2

    def test_modo_mas_cercano(self):
        """'nearest' toma el objetivo que llegue antes de los dos."""
        s = self._senal(tp_a_mode="nearest")
        riesgo = s.sl - s.entry
        self.assertAlmostEqual(s.tp_a, max(s.entry - 1.2 * riesgo, 2400.0), places=6)

    def test_a_nunca_mas_lejos_que_b(self):
        s = self._senal(tp_a_rr=10.0)                # R:R absurdo a propósito
        self.assertGreaterEqual(s.tp_a, s.tp_b)      # en corto, A por encima de B


class TestBacktestNY(unittest.TestCase):
    def _inst(self):
        return Instrument("XAUUSD", pip_size=0.1, contract_size=100,
                          min_lot=0.01, lot_step=0.01, spread_pips=0.0)

    def test_dos_operaciones_por_senal(self):
        post = [
            (2408, 2415, 2399, 2404),
            (2404, 2406, 2385, 2390),   # baja: toca A y despues B
            (2390, 2392, 2388, 2389),
        ]
        df = build_day(RANGO, post)
        p = NYRangeParams(sl_buffer=0.5)
        sig = find_signals(df, p)
        res = run_ny_backtest(df, sig, self._inst(), p,
                              NYExec(equity0=1000.0, risk_pct=1.0,
                                     slippage_entry=0.0, slippage_stop=0.0))
        t = res["trades"]
        self.assertEqual(len(t), 2)
        self.assertEqual(set(t["operacion"]), {"A", "B"})
        # ambas comparten entrada y stop
        self.assertEqual(t["entry"].nunique(), 1)
        self.assertEqual(t["sl"].nunique(), 1)
        self.assertTrue((t["reason"] == "objetivo").all())

    def test_stop_tiene_prioridad_sobre_objetivo(self):
        post = [
            (2408, 2415, 2399, 2404),
            (2404, 2416, 2385, 2400),   # la vela toca stop (2415,5) y objetivos
            (2400, 2402, 2398, 2399),
        ]
        df = build_day(RANGO, post)
        p = NYRangeParams(sl_buffer=0.5)
        sig = find_signals(df, p)
        res = run_ny_backtest(df, sig, self._inst(), p,
                              NYExec(equity0=1000.0, risk_pct=1.0,
                                     slippage_entry=0.0, slippage_stop=0.0))
        t = res["trades"]
        self.assertTrue((t["reason"] == "stop").all())
        self.assertTrue((t["pnl"] < 0).all())

    def test_riesgo_repartido_entre_las_dos(self):
        post = [(2408, 2415, 2399, 2404), (2404, 2406, 2385, 2390),
                (2390, 2392, 2388, 2389)]
        df = build_day(RANGO, post)
        p = NYRangeParams(sl_buffer=0.5)
        sig = find_signals(df, p)
        res = run_ny_backtest(df, sig, self._inst(), p,
                              NYExec(equity0=10000.0, risk_pct=2.0, split_risk=True,
                                     slippage_entry=0.0, slippage_stop=0.0))
        t = res["trades"]
        # cada operación arriesga el 1 % -> las dos juntas, el 2 %
        for _, fila in t.iterrows():
            self.assertLessEqual(fila["risk_amount"], 10000.0 * 0.01 * 1.05)


if __name__ == "__main__":
    unittest.main(verbosity=2)
