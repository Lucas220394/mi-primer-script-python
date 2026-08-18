"""Búsqueda de parámetros con validación walk-forward.

Optimizar sobre todo el histórico es la forma más rápida de engañarse: siempre
aparece una combinación que "gana el 90%". La única cifra que vale es la de los
datos que el optimizador NO vio (out-of-sample).
"""
from __future__ import annotations

import itertools
from dataclasses import replace
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd

from . import indicators as I
from . import metrics as M
from .backtest import ExecConfig, run_backtest
from .data import resample
from .risk import Instrument
from .strategy import MTFZoneStrategy, StrategyParams


def evaluate(ltf: pd.DataFrame, sp: StrategyParams, inst: Instrument,
             ex: ExecConfig) -> Dict:
    htf = resample(ltf, sp.htf)
    if len(htf) < 100 or len(ltf) < 500:
        return {"trades": 0, "esperanza_R": 0.0, "score": -99.0}
    signals = MTFZoneStrategy(sp).generate(ltf, htf)
    res = run_backtest(ltf, signals, inst, sp, ex, I.atr(ltf, sp.atr_period))
    tdf = res.trades_df()
    if len(tdf) == 0:
        return {"trades": 0, "esperanza_R": 0.0, "score": -99.0}
    s = M.summarize(tdf, res.equity_curve, ex.equity0)
    s["score"] = _objective(s)
    s["no_operables"] = res.skipped_untradable
    return s


def _objective(s: Dict) -> float:
    """Prioriza esperanza positiva Y muestra suficiente Y drawdown contenido.

    Penaliza explícitamente las muestras pequeñas: 6 operaciones ganadoras no
    son una estrategia, son suerte.
    """
    n = s.get("trades", 0)
    if n < 20:
        return -50.0 + n
    exp_r = s.get("esperanza_R", 0.0)
    dd = max(s.get("max_drawdown_%", 100.0), 1.0)
    conf = np.sqrt(n)                       # confianza por tamaño de muestra
    return float(exp_r * conf - dd / 50.0)


def grid_search(ltf: pd.DataFrame, base: StrategyParams, grid: Dict[str, List],
                inst: Instrument, ex: ExecConfig, top: int = 10) -> pd.DataFrame:
    keys = list(grid.keys())
    rows = []
    for combo in itertools.product(*(grid[k] for k in keys)):
        params = replace(base, **dict(zip(keys, combo)))
        s = evaluate(ltf, params, inst, ex)
        rows.append({**dict(zip(keys, combo)), **s})
    df = pd.DataFrame(rows).sort_values("score", ascending=False)
    return df.head(top).reset_index(drop=True)


def walk_forward(
    ltf: pd.DataFrame,
    base: StrategyParams,
    grid: Dict[str, List],
    inst: Instrument,
    ex: ExecConfig,
    n_folds: int = 3,
    train_frac: float = 0.7,
) -> Tuple[pd.DataFrame, Dict]:
    """Divide el histórico en tramos. En cada tramo optimiza sobre la primera
    parte y mide sobre la segunda. El resumen agrega SÓLO los out-of-sample.
    """
    n = len(ltf)
    fold = n // n_folds
    rows = []
    oos_r: List[float] = []

    for k in range(n_folds):
        seg = ltf.iloc[k * fold : (k + 1) * fold]
        cut = int(len(seg) * train_frac)
        train, test = seg.iloc[:cut], seg.iloc[cut:]
        best = grid_search(train, base, grid, inst, ex, top=1)
        if best.empty:
            continue
        chosen = {k2: best.iloc[0][k2] for k2 in grid.keys()}
        chosen = {k2: (int(v) if isinstance(v, (np.integer,)) else
                       float(v) if isinstance(v, (np.floating,)) else v)
                  for k2, v in chosen.items()}
        sp_best = replace(base, **chosen)
        oos = evaluate(test, sp_best, inst, ex)
        rows.append({
            "fold": k + 1,
            "params": chosen,
            "IS_esperanza_R": best.iloc[0].get("esperanza_R", 0.0),
            "IS_trades": best.iloc[0].get("trades", 0),
            "OOS_esperanza_R": oos.get("esperanza_R", 0.0),
            "OOS_trades": oos.get("trades", 0),
            "OOS_win_rate_%": oos.get("win_rate_%", 0.0),
            "OOS_profit_factor": oos.get("profit_factor", 0.0),
        })
        oos_r.append(oos.get("esperanza_R", 0.0) * max(oos.get("trades", 0), 0))

    df = pd.DataFrame(rows)
    total_trades = df["OOS_trades"].sum() if not df.empty else 0
    summary = {
        "folds": len(df),
        "OOS_trades_total": int(total_trades),
        "OOS_esperanza_R_ponderada": round(float(sum(oos_r) / total_trades), 4)
        if total_trades else 0.0,
        "folds_OOS_positivos": int((df["OOS_esperanza_R"] > 0).sum()) if not df.empty else 0,
        "veredicto": "",
    }
    if total_trades < 30:
        summary["veredicto"] = (
            f"MUESTRA INSUFICIENTE ({int(total_trades)} operaciones fuera de "
            "muestra). Necesitas mas historico o filtros menos estrictos: por "
            "debajo de ~30 operaciones cualquier conclusion es ruido."
        )
    elif summary["folds"]:
        ok = summary["folds_OOS_positivos"] / summary["folds"]
        if summary["OOS_esperanza_R_ponderada"] > 0.1 and ok >= 0.75:
            summary["veredicto"] = "Robusta en out-of-sample (sigue vigilandola en demo)"
        elif summary["OOS_esperanza_R_ponderada"] > 0:
            summary["veredicto"] = "Marginal: no arriesgues dinero real todavia"
        else:
            summary["veredicto"] = "NO robusta: los parametros estaban sobreajustados"
    return df, summary


DEFAULT_GRID = {
    "impulse_atr_mult": [1.0, 1.4],
    "max_zone_touches": [0, 1, 2],
    "trigger_window": [12, 20, 30],
    "tp2_r": [2.0, 3.0, 4.0],
    "sl_buffer_atr": [0.3, 0.6],
}
