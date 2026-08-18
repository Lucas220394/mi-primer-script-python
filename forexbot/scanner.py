"""Escáner de señales en vivo.

Diseño deliberado: **este bot NO envía órdenes al bróker**. Detecta el setup,
calcula stop, objetivos y tamaño de posición, y te avisa. La ejecución la
confirmas tú. Es la diferencia entre una herramienta y una máquina de perder
dinero desatendida mientras duermes.

Si algún día quieres automatizar la ejecución, hazlo sólo después de:
  1. backtest con walk-forward positivo,
  2. 3 meses en demo con los mismos parámetros,
  3. 1 mes en real con el tamaño mínimo.
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict
from typing import Dict, List, Optional

import pandas as pd

from . import indicators as I
from .data import resample
from .risk import Instrument, position_size
from .strategy import MTFZoneStrategy, Signal, StrategyParams


def scan(
    ltf: pd.DataFrame,
    sp: StrategyParams,
    inst: Instrument,
    equity: float,
    risk_pct: float,
    max_risk_pct_hard: float = 5.0,
    lookback_bars: int = 3,
    min_score: float = 0.0,
) -> List[Dict]:
    """Devuelve las señales aparecidas en las últimas `lookback_bars` velas.

    Ojo: la última vela puede estar SIN CERRAR. Una señal sobre vela abierta
    puede desaparecer. Opera sólo con velas cerradas.
    """
    htf = resample(ltf, sp.htf)
    signals = MTFZoneStrategy(sp).generate(ltf, htf)
    cutoff = len(ltf) - 1 - lookback_bars
    out: List[Dict] = []

    for s in signals:
        if s.bar < cutoff or s.score < min_score:
            continue
        sz = position_size(equity, risk_pct, s.entry, s.sl, inst, max_risk_pct_hard)
        rr2 = abs(s.tp2 - s.entry) / max(abs(s.entry - s.sl), 1e-12)
        out.append({
            "hora_utc": s.time.isoformat(),
            "simbolo": inst.symbol,
            "direccion": "COMPRA" if s.side == "long" else "VENTA",
            "entrada": round(s.entry, 6),
            "stop_loss": round(s.sl, 6),
            "tp1": round(s.tp1, 6),
            "tp2": round(s.tp2, 6),
            "sl_pips": round(sz.sl_pips, 1),
            "rr_final": round(rr2, 2),
            "lotes": sz.lots,
            "riesgo_usd": round(sz.risk_amount, 2),
            "riesgo_%": round(sz.risk_pct_real, 2),
            "operable": sz.tradable,
            "aviso": sz.reason,
            "score": round(s.score, 1),
            "motivos": s.reasons,
            "vela_cerrada": s.bar < len(ltf) - 1,
        })
    return out


def format_alert(sig: Dict) -> str:
    estado = "OK" if sig["operable"] else "NO OPERABLE"
    cerrada = "vela cerrada" if sig["vela_cerrada"] else "VELA EN CURSO (no confirmada)"
    lines = [
        f"[{estado}] {sig['direccion']} {sig['simbolo']}  (score {sig['score']}/100)",
        f"  {sig['hora_utc']}  -  {cerrada}",
        f"  Entrada  : {sig['entrada']}",
        f"  Stop loss: {sig['stop_loss']}  ({sig['sl_pips']} pips)",
        f"  TP1 (1R) : {sig['tp1']}   -> cierra 50% y pasa el stop a break-even",
        f"  TP2      : {sig['tp2']}   (R:R {sig['rr_final']})",
        f"  Tamano   : {sig['lotes']} lotes  |  riesgo {sig['riesgo_usd']} USD "
        f"({sig['riesgo_%']}%)",
        f"  Motivos  : {', '.join(sig['motivos'])}",
    ]
    if sig["aviso"]:
        lines.append(f"  AVISO    : {sig['aviso']}")
    return "\n".join(lines)


def send_telegram(text: str, token: Optional[str] = None,
                  chat_id: Optional[str] = None) -> bool:
    """Alerta por Telegram. Credenciales por variables de entorno:
    TELEGRAM_BOT_TOKEN y TELEGRAM_CHAT_ID (nunca las escribas en el código)."""
    import requests

    token = token or os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = chat_id or os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        return False
    r = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={"chat_id": chat_id, "text": text},
        timeout=20,
    )
    return r.ok


def save_journal(signals: List[Dict], path: str = "journal.jsonl") -> None:
    """Diario de operaciones. Sin registro no hay mejora posible."""
    with open(path, "a", encoding="utf-8") as fh:
        for s in signals:
            fh.write(json.dumps(s, ensure_ascii=False) + "\n")
