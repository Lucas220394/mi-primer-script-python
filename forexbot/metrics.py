"""Métricas de rendimiento y análisis de robustez.

Lo que importa no es el % de aciertos: es la ESPERANZA MATEMÁTICA.
    esperanza_R = win_rate * R_medio_ganador - (1 - win_rate) * R_medio_perdedor
Un 90% de aciertos con perdedores de -5R es una cuenta muerta.
Un 40% de aciertos con ganadores de +3R es un negocio.
"""
from __future__ import annotations

from typing import Dict, List, Optional

import numpy as np
import pandas as pd


def summarize(trades: pd.DataFrame, equity: pd.Series, equity0: float) -> Dict:
    if trades is None or len(trades) == 0:
        return {"trades": 0, "nota": "sin operaciones"}

    r = trades["r_multiple"].to_numpy(float)
    pnl = trades["pnl"].to_numpy(float)
    wins = r[r > 0]
    losses = r[r <= 0]

    gross_win = pnl[pnl > 0].sum()
    gross_loss = -pnl[pnl <= 0].sum()
    equity_final = float(equity.iloc[-1])

    dd_abs, dd_pct = _drawdown(equity)
    days = max((equity.index[-1] - equity.index[0]).days, 1)
    years = days / 365.25
    cagr = ((equity_final / equity0) ** (1 / years) - 1) * 100 if equity_final > 0 else -100.0

    exp_r = float(r.mean())
    std_r = float(r.std(ddof=1)) if len(r) > 1 else 0.0

    return {
        "trades": int(len(r)),
        "win_rate_%": round(100.0 * len(wins) / len(r), 2),
        "profit_factor": round(gross_win / gross_loss, 3) if gross_loss > 0 else float("inf"),
        "esperanza_R": round(exp_r, 4),
        "R_medio_ganador": round(float(wins.mean()), 3) if len(wins) else 0.0,
        "R_medio_perdedor": round(float(losses.mean()), 3) if len(losses) else 0.0,
        "mejor_R": round(float(r.max()), 2),
        "peor_R": round(float(r.min()), 2),
        "payoff": round(abs(wins.mean() / losses.mean()), 3) if len(wins) and len(losses) and losses.mean() != 0 else 0.0,
        "equity_inicial": round(equity0, 2),
        "equity_final": round(equity_final, 2),
        "retorno_%": round(100.0 * (equity_final / equity0 - 1), 2),
        "CAGR_%": round(cagr, 2),
        "max_drawdown_%": round(dd_pct, 2),
        "max_drawdown_abs": round(dd_abs, 2),
        "sharpe_por_trade": round(exp_r / std_r, 3) if std_r > 0 else 0.0,
        "SQN": round(np.sqrt(len(r)) * exp_r / std_r, 2) if std_r > 0 else 0.0,
        "racha_perdedora_max": int(_max_streak(r <= 0)),
        "racha_ganadora_max": int(_max_streak(r > 0)),
        "coste_total": round(float(trades["costs"].sum()), 2),
        "barras_medias": round(float(trades["bars_held"].mean()), 1),
        "MAE_medio_R": round(float(trades["mae_r"].mean()), 2),
        "MFE_medio_R": round(float(trades["mfe_r"].mean()), 2),
        "salidas": trades["reason"].value_counts().to_dict(),
    }


def _drawdown(equity: pd.Series) -> tuple:
    eq = equity.to_numpy(float)
    peak = np.maximum.accumulate(eq)
    dd = peak - eq
    dd_pct = 100.0 * dd / np.where(peak > 0, peak, np.nan)
    return float(np.nanmax(dd)), float(np.nanmax(dd_pct))


def _max_streak(mask: np.ndarray) -> int:
    best = cur = 0
    for v in mask:
        cur = cur + 1 if v else 0
        best = max(best, cur)
    return best


def monte_carlo(
    r_multiples: np.ndarray,
    risk_pct: float,
    equity0: float,
    n_sims: int = 5000,
    n_trades: Optional[int] = None,
    ruin_level: float = 0.5,
    seed: int = 7,
) -> Dict:
    """Reordena aleatoriamente las operaciones (bootstrap) para responder a
    la única pregunta que importa antes de arriesgar dinero real:
    *¿qué tan mal puede ir esto aunque la estrategia sea buena?*
    """
    r = np.asarray(r_multiples, dtype=float)
    if r.size == 0:
        return {}
    rng = np.random.default_rng(seed)
    k = n_trades or r.size
    finals, dds, ruined = np.empty(n_sims), np.empty(n_sims), 0

    for s in range(n_sims):
        seq = rng.choice(r, size=k, replace=True)
        eq = equity0
        peak = eq
        maxdd = 0.0
        broke = False
        for x in seq:
            eq += eq * (risk_pct / 100.0) * x       # riesgo compuesto
            peak = max(peak, eq)
            maxdd = max(maxdd, (peak - eq) / peak if peak > 0 else 0.0)
            if eq <= equity0 * ruin_level:
                broke = True
        finals[s] = eq
        dds[s] = 100.0 * maxdd
        ruined += int(broke)

    return {
        "simulaciones": n_sims,
        "operaciones_por_sim": k,
        "equity_p05": round(float(np.percentile(finals, 5)), 2),
        "equity_mediana": round(float(np.percentile(finals, 50)), 2),
        "equity_p95": round(float(np.percentile(finals, 95)), 2),
        "prob_perdida": round(float((finals < equity0).mean() * 100), 1),
        f"prob_caer_{int(ruin_level*100)}%": round(100.0 * ruined / n_sims, 1),
        "drawdown_mediano_%": round(float(np.percentile(dds, 50)), 1),
        "drawdown_p95_%": round(float(np.percentile(dds, 95)), 1),
    }


def win_rate_needed(rr: float) -> float:
    """% de aciertos mínimo para NO perder dinero con una relación R:R dada."""
    return 100.0 / (1.0 + rr)


def report(summary: Dict, mc: Optional[Dict] = None) -> str:
    lines = ["", "=" * 62, "  RESULTADOS DEL BACKTEST", "=" * 62]
    for k, v in summary.items():
        lines.append(f"  {k:<22} {v}")
    if mc:
        lines += ["", "-" * 62, "  MONTE CARLO (reordenando las mismas operaciones)", "-" * 62]
        for k, v in mc.items():
            lines.append(f"  {k:<22} {v}")
    lines.append("=" * 62)
    return "\n".join(lines)
