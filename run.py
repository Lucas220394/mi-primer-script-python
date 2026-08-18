#!/usr/bin/env python3
"""CLI del bot MTF-Zone.

    python run.py demo                      # todo el flujo, sin conexion
    python run.py backtest                  # backtest con config.yaml
    python run.py scan                      # señales de las ultimas velas
    python run.py optimize                  # busqueda de parametros
    python run.py walkforward               # validacion honesta (dentro/fuera de muestra)
    python run.py nyrange --detalle         # estrategia RANGO NY (XAUUSD M30)
    python run.py size --equity 10 --sl-pips 20    # calculadora de riesgo
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from typing import Dict

import pandas as pd
import yaml

from forexbot import data as D
from forexbot import indicators as I
from forexbot import metrics as M
from forexbot import scanner as SC
from forexbot.backtest import ExecConfig, run_backtest
from forexbot.ny_range import (NYExec, NYRangeParams, find_signals,
                                por_operacion, run_ny_backtest)
from forexbot.optimize import DEFAULT_GRID, grid_search, walk_forward
from forexbot.risk import get_instrument, position_size
from forexbot.strategy import MTFZoneStrategy, StrategyParams

BANNER = r"""
  MTF-ZONE BOT  ·  zona en temporalidad alta -> gatillo en temporalidad baja
  ---------------------------------------------------------------------
  Esto es una herramienta de analisis y gestion de riesgo, no una maquina
  de imprimir dinero. Ninguna estrategia gana el 80-90% de forma sostenida.
  Lo que decide si ganas es la esperanza matematica y el tamano de posicion.
"""


def load_config(path: str) -> Dict:
    with open(path, "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def build_params(cfg: Dict) -> StrategyParams:
    e = dict(cfg.get("estrategia", {}))
    valid = StrategyParams.__dataclass_fields__.keys()
    return StrategyParams(**{k: v for k, v in e.items() if k in valid})


def build_exec(cfg: Dict) -> ExecConfig:
    e = dict(cfg.get("ejecucion", {}))
    valid = ExecConfig.__dataclass_fields__.keys()
    return ExecConfig(**{k: v for k, v in e.items() if k in valid})


def load_market(cfg: Dict, sp: StrategyParams) -> pd.DataFrame:
    m = cfg.get("mercado", {})
    src = str(m.get("fuente", "synthetic")).lower()
    if src == "synthetic":
        print("  [datos] serie SINTETICA (sin conexion). Los numeros que salgan")
        print("          aqui NO dicen nada del mercado real: usa datos reales.")
        return D.synthetic(n=40000, timeframe=sp.ltf)
    if src == "csv":
        return D.load_csv(m["csv"])
    if src == "yfinance":
        return D.load_yfinance(m["simbolo"], m.get("intervalo", "15m"),
                               m.get("periodo", "60d"))
    if src == "binance":
        return D.load_binance(m["simbolo"], m.get("intervalo", "15m"), 1000)
    if src == "mt5":
        return D.load_mt5(m["simbolo"], sp.ltf, 20000)
    raise ValueError(f"fuente desconocida: {src}")


def cmd_backtest(cfg: Dict) -> int:
    sp, ex = build_params(cfg), build_exec(cfg)
    inst = get_instrument(cfg["mercado"].get("preset_instrumento",
                                             cfg["mercado"]["simbolo"]))
    ltf = load_market(cfg, sp)
    htf = D.resample(ltf, sp.htf)
    print(f"  [datos] {len(ltf)} velas {sp.ltf}  ->  {len(htf)} velas {sp.htf}")
    print(f"          {ltf.index[0]}  ..  {ltf.index[-1]}")

    strat = MTFZoneStrategy(sp)
    signals = strat.generate(ltf, htf)
    print(f"  [señales] {len(signals)}   embudo: {strat.stats}")

    res = run_backtest(ltf, signals, inst, sp, ex, I.atr(ltf, sp.atr_period))
    tdf = res.trades_df()
    if tdf.empty:
        print("  Sin operaciones. Relaja filtros o amplia el historico.")
        return 0

    summary = M.summarize(tdf, res.equity_curve, ex.equity0)
    mc_cfg = cfg.get("monte_carlo", {})
    risk_real = float(tdf["risk_amount"].mean() / ex.equity0 * 100)
    mc = M.monte_carlo(tdf["r_multiple"].to_numpy(), risk_real, ex.equity0,
                       n_sims=int(mc_cfg.get("simulaciones", 5000)),
                       ruin_level=float(mc_cfg.get("nivel_ruina", 0.5)))
    print(M.report(summary, mc))
    if res.skipped_untradable:
        print(f"  !! {res.skipped_untradable} señales descartadas: el lote minimo")
        print(f"     obligaba a arriesgar mas del {ex.max_risk_pct_hard}% de la cuenta.")
    print(f"\n  Punto de equilibrio con R:R 1:{sp.tp2_r:.0f} -> "
          f"{M.win_rate_needed(sp.tp2_r):.1f}% de aciertos.")
    tdf.to_csv("backtest_trades.csv", index=False)
    print("  Operaciones guardadas en backtest_trades.csv")
    return 0


def cmd_scan(cfg: Dict, args) -> int:
    sp, ex = build_params(cfg), build_exec(cfg)
    inst = get_instrument(cfg["mercado"].get("preset_instrumento",
                                             cfg["mercado"]["simbolo"]))
    ltf = load_market(cfg, sp)
    out = SC.scan(ltf, sp, inst, ex.equity0, ex.risk_pct, ex.max_risk_pct_hard,
                  lookback_bars=args.lookback, min_score=ex.min_score)
    if not out:
        print(f"  Sin señales en las ultimas {args.lookback} velas. "
              f"No operar tambien es operar.")
        return 0
    for s in out:
        print("\n" + SC.format_alert(s))
        if args.telegram:
            SC.send_telegram(SC.format_alert(s))
    SC.save_journal(out)
    print("\n  Registrado en journal.jsonl")
    return 0


def cmd_optimize(cfg: Dict) -> int:
    sp, ex = build_params(cfg), build_exec(cfg)
    inst = get_instrument(cfg["mercado"].get("preset_instrumento",
                                             cfg["mercado"]["simbolo"]))
    ltf = load_market(cfg, sp)
    print("  Optimizando (esto tarda)...")
    df = grid_search(ltf, sp, DEFAULT_GRID, inst, ex, top=10)
    cols = [c for c in ["impulse_atr_mult", "max_zone_touches", "trigger_window",
                        "tp2_r", "sl_buffer_atr", "trades", "win_rate_%",
                        "esperanza_R", "profit_factor", "max_drawdown_%", "score"]
            if c in df.columns]
    print(df[cols].to_string(index=False))
    print("\n  OJO: estos son los mejores parametros SOBRE ESTOS DATOS.")
    print("  Valida con:  python run.py walkforward")
    return 0


def cmd_walkforward(cfg: Dict) -> int:
    sp, ex = build_params(cfg), build_exec(cfg)
    inst = get_instrument(cfg["mercado"].get("preset_instrumento",
                                             cfg["mercado"]["simbolo"]))
    ltf = load_market(cfg, sp)
    print("  Walk-forward (optimiza dentro, mide fuera)...")
    df, summary = walk_forward(ltf, sp, DEFAULT_GRID, inst, ex)
    if not df.empty:
        print(df.to_string(index=False))
    print("\n  RESUMEN OUT-OF-SAMPLE")
    for k, v in summary.items():
        print(f"    {k:<28} {v}")
    return 0


def _ny_params(cfg: Dict) -> NYRangeParams:
    e = dict(cfg.get("rango_ny", {}))
    valid = NYRangeParams.__dataclass_fields__.keys()
    return NYRangeParams(**{k: v for k, v in e.items() if k in valid})


def cmd_nyrange(cfg: Dict, args) -> int:
    ny = cfg.get("rango_ny", {})
    p = _ny_params(cfg)
    e = dict(cfg.get("ejecucion_ny", {}))
    ex = NYExec(**{k: v for k, v in e.items() if k in NYExec.__dataclass_fields__})
    inst = get_instrument(ny.get("preset_instrumento", ny.get("simbolo", "XAUUSD")))

    tf = ny.get("timeframe", "M30")
    src = str(cfg.get("mercado", {}).get("fuente", "synthetic")).lower()
    if src == "synthetic":
        print("  [datos] serie SINTETICA de oro (sin conexion). Sirve para ver")
        print("          que el motor funciona, NO para juzgar la estrategia.")
        df = D.synthetic(n=20000, timeframe=tf, price0=2400.0, ann_vol=0.16)
    elif src == "csv":
        df = D.load_csv(cfg["mercado"]["csv"])
    elif src == "yfinance":
        df = D.load_yfinance(ny.get("simbolo_datos", "GC=F"),
                             cfg["mercado"].get("intervalo", "30m"),
                             cfg["mercado"].get("periodo", "60d"))
    else:
        df = D.load_mt5(ny.get("simbolo", "XAUUSD"), tf, 20000)

    if tf.upper() != "M30":
        df = D.resample(df, tf)
    print(f"  [datos] {len(df)} velas {tf}   {df.index[0]}  ..  {df.index[-1]}")
    print(f"  [rango] {p.range_start}-{p.range_end} ({p.tz}), barrido hasta {p.sweep_end}")

    signals = find_signals(df, p, I.atr(df, 14))
    print(f"  [señales] {len(signals)} barridos validos")
    if not signals:
        print("  Sin señales. Revisa el horario, la zona horaria o el historico.")
        return 0

    if args.detalle:
        for s in signals[-10:]:
            print(f"    {s.day} {s.side:<5} entrada {s.entry:.2f} | SL {s.sl:.2f} "
                  f"| A {s.tp_a:.2f} (R:R {s.rr_a:.2f}) | B {s.tp_b:.2f} "
                  f"(R:R {s.rr_b:.2f}) | rango {s.range_width:.2f}")

    res = run_ny_backtest(df, signals, inst, p, ex)
    t = res["trades"]
    if t.empty:
        print("  Ninguna señal resulto operable con el tamaño de cuenta configurado.")
        return 0

    print("\n  DESGLOSE POR OPERACION")
    print(por_operacion(t).to_string(index=False))
    print(M.report(M.summarize(t, res["equity_curve"], ex.equity0)))
    if res["skipped_untradable"]:
        print(f"  !! {res['skipped_untradable']} señales descartadas: el lote minimo")
        print(f"     obligaba a pasar del {ex.max_risk_pct_hard}% de riesgo.")
    t.to_csv("nyrange_trades.csv", index=False)
    print("  Operaciones guardadas en nyrange_trades.csv")
    return 0


def cmd_size(args) -> int:
    inst = get_instrument(args.preset)
    entry = args.entry if args.entry else 1.10000
    sl = entry - inst.pips_to_price(args.sl_pips)
    print(f"\n  Instrumento : {inst.symbol} (lote min {inst.min_lot}, "
          f"spread {inst.spread_pips} pips)")
    print(f"  Cuenta      : {args.equity} USD   |   stop {args.sl_pips} pips\n")
    print(f"  {'riesgo %':>9} {'riesgo $':>9} {'lotes':>8} {'riesgo real %':>14}  estado")
    for pct in (0.5, 1, 2, 3, 5, 10):
        sz = position_size(args.equity, pct, entry, sl, inst, args.max_hard)
        estado = "OK" if sz.tradable else "NO OPERABLE"
        print(f"  {pct:>8.1f}% {args.equity*pct/100:>9.2f} {sz.lots:>8.3f} "
              f"{sz.risk_pct_real:>13.2f}%  {estado}")
    print("\n  Regla practica: si el lote minimo te obliga a arriesgar >5% por")
    print("  operacion, tu cuenta es demasiado pequena para ese stop. Opciones:")
    print("    - cuenta nano/cent (lote 0.001) o bróker con micro-contratos")
    print("    - temporalidad menor -> stops mas cortos (pero mas ruido)")
    print("    - esperar a capitalizar mas antes de operar en real")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Bot MTF-Zone")
    ap.add_argument("-c", "--config", default="config.yaml")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("demo")
    ny = sub.add_parser("nyrange")
    ny.add_argument("--detalle", action="store_true",
                    help="lista las ultimas señales una a una")
    sub.add_parser("backtest")
    sub.add_parser("optimize")
    sub.add_parser("walkforward")

    s = sub.add_parser("scan")
    s.add_argument("--lookback", type=int, default=3)
    s.add_argument("--telegram", action="store_true")

    z = sub.add_parser("size")
    z.add_argument("--equity", type=float, default=10.0)
    z.add_argument("--sl-pips", type=float, default=20.0)
    z.add_argument("--preset", default="EURUSD_NANO")
    z.add_argument("--entry", type=float, default=0.0)
    z.add_argument("--max-hard", type=float, default=5.0)

    args = ap.parse_args()
    print(BANNER)

    if args.cmd == "size":
        return cmd_size(args)

    cfg = load_config(args.config)
    if args.cmd == "demo":
        cfg["mercado"]["fuente"] = "synthetic"
        return cmd_backtest(cfg)
    if args.cmd == "backtest":
        return cmd_backtest(cfg)
    if args.cmd == "scan":
        return cmd_scan(cfg, args)
    if args.cmd == "optimize":
        return cmd_optimize(cfg)
    if args.cmd == "walkforward":
        return cmd_walkforward(cfg)
    if args.cmd == "nyrange":
        return cmd_nyrange(cfg, args)
    return 1


if __name__ == "__main__":
    sys.exit(main())
