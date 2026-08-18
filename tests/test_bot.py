"""Pruebas del motor. Ejecutar:  python -m unittest discover -s tests -v

La prueba que de verdad importa es `test_sin_lookahead`: comprueba que las
señales generadas sobre un histórico truncado son IDÉNTICAS a las generadas
sobre el histórico completo. Si el motor mirase al futuro, no coincidirían.
"""
from __future__ import annotations

import os
import sys
import unittest

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from forexbot import data as D
from forexbot import indicators as I
from forexbot import metrics as M
from forexbot import structure as S
from forexbot.backtest import ExecConfig, run_backtest
from forexbot.risk import Instrument, get_instrument, position_size
from forexbot.strategy import MTFZoneStrategy, Signal, StrategyParams


class TestIndicadores(unittest.TestCase):
    def setUp(self):
        self.df = D.synthetic(n=1200, timeframe="M15", seed=1)

    def test_atr_positivo_y_causal(self):
        a = I.atr(self.df, 14)
        self.assertTrue((a.dropna() > 0).all())
        # el ATR de las primeras N velas no cambia al añadir datos posteriores
        a_corto = I.atr(self.df.iloc[:600], 14)
        pd.testing.assert_series_equal(a.iloc[:600], a_corto, check_names=False)

    def test_rsi_en_rango(self):
        r = I.rsi(self.df["close"], 14)
        self.assertTrue(((r >= 0) & (r <= 100)).all())

    def test_envolvente_alcista(self):
        df = pd.DataFrame({
            "open":  [1.10, 1.095],
            "high":  [1.101, 1.102],
            "low":   [1.094, 1.094],
            "close": [1.095, 1.101],
            "volume": [1, 1],
        }, index=pd.date_range("2024-01-01", periods=2, freq="15min", tz="UTC"))
        self.assertTrue(bool(I.is_bullish_engulfing(df).iloc[1]))


class TestEstructura(unittest.TestCase):
    def test_pivote_confirmado_con_retraso(self):
        """Un pivote con 3 velas a la derecha no existe hasta 3 velas después."""
        df = D.synthetic(n=800, timeframe="M15", seed=5)
        for sw in S.find_swings(df, 3, 3):
            self.assertEqual(sw.confirmed_at, sw.idx + 3)

    def test_toques_causales(self):
        df = D.synthetic(n=2000, timeframe="H1", seed=6)
        a = I.atr(df, 14)
        zonas = S.find_fvg(df, a)
        S.update_zone_state(zonas, df)
        for z in zonas[:50]:
            # ningún toque puede estar registrado antes de que la zona exista
            self.assertTrue(all(b > z.confirmed_at for b in z.touch_bars))
            self.assertEqual(z.touches_before(z.confirmed_at), 0)


class TestRiesgo(unittest.TestCase):
    def test_cuenta_de_10usd_rechaza_lote_estandar(self):
        """20 pips con lote 0,01 son el 20 % de una cuenta de 10 USD -> descartar."""
        inst = get_instrument("EURUSD")
        sz = position_size(10.0, 2.0, 1.1000, 1.0980, inst, max_risk_pct_hard=5.0)
        self.assertFalse(sz.tradable)
        self.assertAlmostEqual(sz.risk_pct_real, 20.0, places=1)

    def test_cuenta_nano_si_es_operable(self):
        inst = get_instrument("EURUSD_NANO")
        sz = position_size(10.0, 2.0, 1.1000, 1.0980, inst, max_risk_pct_hard=5.0)
        self.assertTrue(sz.tradable)
        self.assertAlmostEqual(sz.lots, 0.001, places=4)
        self.assertAlmostEqual(sz.risk_amount, 0.20, places=2)

    def test_pip_value_par_yen(self):
        """En USDJPY con cuenta en USD el valor del pip depende del precio."""
        inst = get_instrument("USDJPY")
        self.assertAlmostEqual(inst.pip_value(150.0), 1000 / 150.0, places=4)

    def test_winrate_necesario(self):
        self.assertAlmostEqual(M.win_rate_needed(1.0), 50.0, places=6)
        self.assertAlmostEqual(M.win_rate_needed(3.0), 25.0, places=6)


class TestSinLookahead(unittest.TestCase):
    def test_sin_lookahead(self):
        """Las señales del pasado no pueden cambiar al aparecer velas nuevas."""
        sp = StrategyParams(max_zone_touches=2, trigger_window=30)
        ltf = D.synthetic(n=20000, timeframe="M15", seed=21)
        corte = 12000

        completo = MTFZoneStrategy(sp).generate(ltf, D.resample(ltf, sp.htf))
        truncado = ltf.iloc[:corte]
        parcial = MTFZoneStrategy(sp).generate(truncado, D.resample(truncado, sp.htf))

        # margen: descartamos la cola donde el HTF aún no había cerrado su vela
        margen = corte - 400
        a = [(s.bar, s.side, round(s.entry, 6), round(s.sl, 6))
             for s in completo if s.bar < margen]
        b = [(s.bar, s.side, round(s.entry, 6), round(s.sl, 6))
             for s in parcial if s.bar < margen]
        self.assertGreater(len(b), 0, "el test necesita al menos una señal")
        self.assertEqual(a, b, "¡el motor está usando información futura!")


class TestBacktest(unittest.TestCase):
    def test_parcial_en_tp1_da_2R_con_objetivo_3R(self):
        """50 % en 1R + 50 % en 3R = 2R exactos. Escenario deterministico."""
        idx = pd.date_range("2024-01-01", periods=6, freq="15min", tz="UTC")
        # el precio sube en escalera: toca TP1 en la vela 2 y TP2 en la vela 3
        df = pd.DataFrame({
            "open":  [1.1000, 1.1000, 1.1005, 1.1015, 1.1035, 1.1035],
            "high":  [1.1002, 1.1006, 1.1016, 1.1036, 1.1040, 1.1040],
            "low":   [1.0998, 1.0999, 1.1004, 1.1014, 1.1032, 1.1032],
            "close": [1.1000, 1.1005, 1.1015, 1.1035, 1.1035, 1.1035],
            "volume": [1.0] * 6,
        }, index=idx)
        sig = Signal(time=idx[0], bar=0, side="long", entry=1.1000, sl=1.0990,
                     tp1=1.1010, tp2=1.1030, atr=0.0005, score=80.0,
                     zone_top=1.1002, zone_bottom=1.0995)
        inst = Instrument("TEST", pip_size=0.0001, contract_size=100_000,
                          min_lot=0.001, lot_step=0.001, spread_pips=0.0)
        sp = StrategyParams(tp1_r=1.0, tp2_r=3.0, partial_at_tp1=0.5,
                            breakeven_after_tp1=True, max_hold_bars=99)
        ex = ExecConfig(equity0=100.0, risk_pct=1.0, slippage_pips_entry=0.0,
                        slippage_pips_stop=0.0)
        res = run_backtest(df, [sig], inst, sp, ex, I.atr(df, 3))

        self.assertEqual(len(res.trades), 1)
        t = res.trades[0]
        self.assertEqual(t.reason, "objetivo")
        self.assertAlmostEqual(t.entry, 1.1000, places=6)
        self.assertAlmostEqual(t.r_multiple, 2.0, places=6)
        # y en dinero: 2R sobre un riesgo de 1 USD
        self.assertAlmostEqual(t.pnl, 2.0 * t.risk_amount, places=8)

    def test_stop_tiene_prioridad_si_la_vela_toca_ambos(self):
        """Si en la misma vela caben stop y objetivo, se asume el STOP."""
        idx = pd.date_range("2024-01-01", periods=4, freq="15min", tz="UTC")
        df = pd.DataFrame({
            "open":  [1.1000, 1.1000, 1.1000, 1.1000],
            "high":  [1.1001, 1.1001, 1.1040, 1.1001],   # la vela 2 toca TP2...
            "low":   [1.0999, 1.0999, 1.0985, 1.0999],   # ...y tambien el stop
            "close": [1.1000, 1.1000, 1.1000, 1.1000],
            "volume": [1.0] * 4,
        }, index=idx)
        sig = Signal(time=idx[0], bar=0, side="long", entry=1.1000, sl=1.0990,
                     tp1=1.1010, tp2=1.1030, atr=0.0005, score=80.0,
                     zone_top=1.1002, zone_bottom=1.0995)
        inst = Instrument("TEST", pip_size=0.0001, contract_size=100_000,
                          min_lot=0.001, lot_step=0.001, spread_pips=0.0)
        sp = StrategyParams(tp1_r=1.0, tp2_r=3.0, partial_at_tp1=0.5)
        ex = ExecConfig(equity0=100.0, risk_pct=1.0, slippage_pips_entry=0.0,
                        slippage_pips_stop=0.0)
        res = run_backtest(df, [sig], inst, sp, ex, I.atr(df, 3))
        self.assertEqual(res.trades[0].reason, "stop")
        self.assertLess(res.trades[0].pnl, 0)

    def test_equity_coherente_con_pnl(self):
        sp = StrategyParams()
        ltf = D.synthetic(n=20000, timeframe="M15", seed=11)
        sig = MTFZoneStrategy(sp).generate(ltf, D.resample(ltf, sp.htf))
        ex = ExecConfig(equity0=10.0)
        res = run_backtest(ltf, sig, get_instrument("EURUSD_NANO"), sp, ex,
                           I.atr(ltf, 14))
        if res.trades:
            esperado = ex.equity0 + sum(t.pnl for t in res.trades)
            self.assertAlmostEqual(res.equity_curve.iloc[-1], esperado, places=6)

    def test_entrada_nunca_en_la_vela_de_la_senal(self):
        """La ejecución es en la apertura de la vela SIGUIENTE, nunca en la señal."""
        sp = StrategyParams()
        ltf = D.synthetic(n=20000, timeframe="M15", seed=11)
        sig = MTFZoneStrategy(sp).generate(ltf, D.resample(ltf, sp.htf))
        res = run_backtest(ltf, sig, get_instrument("EURUSD_NANO"), sp,
                           ExecConfig(), I.atr(ltf, 14))
        horas_senal = {s.time for s in sig}
        for t in res.trades:
            self.assertNotIn(t.entry_time, horas_senal)


class TestMetricas(unittest.TestCase):
    def test_esperanza_manda_sobre_winrate(self):
        """90 % de aciertos con perdedores de -5R = esperanza negativa."""
        r = np.array([0.2] * 90 + [-5.0] * 10)
        mc = M.monte_carlo(r, risk_pct=2.0, equity0=10.0, n_sims=400, n_trades=200)
        self.assertLess(r.mean(), 0)
        self.assertGreater(mc["prob_perdida"], 95.0)

    def test_resumen_campos_clave(self):
        trades = pd.DataFrame({
            "r_multiple": [1.0, -1.0, 2.0, -1.0],
            "pnl": [0.2, -0.2, 0.4, -0.2],
            "costs": [0.0] * 4, "bars_held": [10] * 4,
            "mae_r": [-0.5] * 4, "mfe_r": [1.0] * 4,
            "reason": ["objetivo", "stop", "objetivo", "stop"],
        })
        eq = pd.Series([10, 10.2, 10.0, 10.4, 10.2],
                       index=pd.date_range("2024-01-01", periods=5, freq="D", tz="UTC"))
        s = M.summarize(trades, eq, 10.0)
        self.assertEqual(s["trades"], 4)
        self.assertEqual(s["win_rate_%"], 50.0)
        self.assertAlmostEqual(s["esperanza_R"], 0.25, places=4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
