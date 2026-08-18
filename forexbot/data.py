"""Carga de datos OHLCV desde varias fuentes.

Todas las funciones devuelven un DataFrame con índice DatetimeIndex en UTC y
columnas: open, high, low, close, volume (ordenado y sin duplicados).
"""
from __future__ import annotations

from typing import Optional

import numpy as np
import pandas as pd

_COLS = ["open", "high", "low", "close", "volume"]

# Equivalencias de temporalidad -> regla de resample de pandas
TF_RULE = {
    "M1": "1min", "M5": "5min", "M15": "15min", "M30": "30min",
    "H1": "1h", "H4": "4h", "D1": "1D", "W1": "1W",
}
TF_MINUTES = {
    "M1": 1, "M5": 5, "M15": 15, "M30": 30,
    "H1": 60, "H4": 240, "D1": 1440, "W1": 10080,
}


def _normalize(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df.columns = [str(c).lower() for c in df.columns]
    rename = {"adj close": "adj_close", "vol": "volume", "tick_volume": "volume"}
    df = df.rename(columns=rename)
    if "volume" not in df.columns:
        df["volume"] = 0.0
    missing = [c for c in _COLS if c not in df.columns]
    if missing:
        raise ValueError(f"Faltan columnas {missing}. Recibidas: {list(df.columns)}")
    df = df[_COLS].astype(float)
    if not isinstance(df.index, pd.DatetimeIndex):
        raise ValueError("El índice debe ser DatetimeIndex")
    if df.index.tz is None:
        df.index = df.index.tz_localize("UTC")
    else:
        df.index = df.index.tz_convert("UTC")
    df = df[~df.index.duplicated(keep="last")].sort_index()
    return df.dropna(subset=["open", "high", "low", "close"])


def load_csv(path: str, time_col: Optional[str] = None) -> pd.DataFrame:
    """CSV exportado de TradingView, MT4/MT5, Dukascopy, etc."""
    raw = pd.read_csv(path)
    raw.columns = [str(c).strip().lower() for c in raw.columns]
    if time_col is None:
        for cand in ("time", "date", "datetime", "timestamp", "fecha"):
            if cand in raw.columns:
                time_col = cand
                break
    if time_col is None:
        raise ValueError("No encuentro la columna de tiempo; pasa time_col=...")
    ts = raw[time_col]
    if np.issubdtype(ts.dtype, np.number):
        unit = "s" if float(ts.max()) < 1e11 else "ms"
        idx = pd.to_datetime(ts, unit=unit, utc=True)
    else:
        idx = pd.to_datetime(ts, utc=True, format="mixed")
    raw = raw.drop(columns=[time_col])
    raw.index = idx
    return _normalize(raw)


def load_yfinance(symbol: str, interval: str = "15m", period: str = "60d") -> pd.DataFrame:
    """Forex (EURUSD=X), oro (GC=F), petróleo (CL=F), gas (NG=F),
    cripto (BTC-USD), acciones (NVDA, TSLA)."""
    import yfinance as yf

    df = yf.download(symbol, interval=interval, period=period,
                     progress=False, auto_adjust=False)
    if df is None or df.empty:
        raise RuntimeError(f"yfinance no devolvió datos para {symbol}")
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    return _normalize(df)


def load_binance(symbol: str = "BTCUSDT", interval: str = "15m",
                 limit: int = 1000) -> pd.DataFrame:
    """Cripto vía API pública de Binance (sin API key). limit <= 1000."""
    import requests

    r = requests.get(
        "https://api.binance.com/api/v3/klines",
        params={"symbol": symbol.upper(), "interval": interval, "limit": int(limit)},
        timeout=30,
    )
    r.raise_for_status()
    rows = r.json()
    df = pd.DataFrame(rows, columns=[
        "open_time", "open", "high", "low", "close", "volume",
        "close_time", "qav", "trades", "tbb", "tbq", "ignore"])
    df.index = pd.to_datetime(df["open_time"], unit="ms", utc=True)
    return _normalize(df[["open", "high", "low", "close", "volume"]])


def load_mt5(symbol: str, timeframe: str = "M15", bars: int = 5000) -> pd.DataFrame:
    """MetaTrader 5 (solo Windows, con la terminal abierta)."""
    import MetaTrader5 as mt5  # type: ignore

    tf_map = {"M1": mt5.TIMEFRAME_M1, "M5": mt5.TIMEFRAME_M5,
              "M15": mt5.TIMEFRAME_M15, "M30": mt5.TIMEFRAME_M30,
              "H1": mt5.TIMEFRAME_H1, "H4": mt5.TIMEFRAME_H4,
              "D1": mt5.TIMEFRAME_D1}
    if not mt5.initialize():
        raise RuntimeError(f"MT5 initialize() falló: {mt5.last_error()}")
    try:
        rates = mt5.copy_rates_from_pos(symbol, tf_map[timeframe.upper()], 0, bars)
    finally:
        mt5.shutdown()
    if rates is None or len(rates) == 0:
        raise RuntimeError(f"MT5 sin datos para {symbol}")
    df = pd.DataFrame(rates)
    df.index = pd.to_datetime(df["time"], unit="s", utc=True)
    return _normalize(df)


def resample(df: pd.DataFrame, timeframe: str) -> pd.DataFrame:
    """Agrega a una temporalidad mayor. Etiqueta = apertura de la vela."""
    rule = TF_RULE.get(timeframe.upper(), timeframe)
    out = df.resample(rule, label="left", closed="left").agg(
        {"open": "first", "high": "max", "low": "min",
         "close": "last", "volume": "sum"}
    )
    return out.dropna(subset=["open", "high", "low", "close"])


def synthetic(
    n: int = 20000,
    timeframe: str = "M15",
    start: str = "2023-01-01",
    seed: int = 42,
    price0: float = 1.1000,
    ann_vol: float = 0.08,
    trend_strength: float = 0.6,
) -> pd.DataFrame:
    """Serie sintética con tendencias, rangos y saltos de volatilidad.

    Sirve para probar el motor sin conexión. **No sustituye datos reales**:
    los resultados sobre datos sintéticos no predicen nada del mercado.
    """
    rng = np.random.default_rng(seed)
    mins = TF_MINUTES[timeframe.upper()]
    bars_per_year = 365 * 24 * 60 / mins
    sigma = ann_vol / np.sqrt(bars_per_year)

    # Régimen oculto: 0 = rango, 1 = tendencia alcista, 2 = tendencia bajista
    regime = np.zeros(n, dtype=int)
    r = 0
    for i in range(n):
        if rng.random() < 1 / 400:
            r = int(rng.integers(0, 3))
        regime[i] = r
    drift = np.where(regime == 1, sigma * trend_strength,
                     np.where(regime == 2, -sigma * trend_strength, 0.0))
    vol = sigma * (1.0 + 0.6 * np.abs(np.sin(np.arange(n) / 500)))
    ret = drift + rng.standard_normal(n) * vol
    close = price0 * np.exp(np.cumsum(ret))
    open_ = np.r_[price0, close[:-1]]
    wick = np.abs(rng.standard_normal(n)) * vol * close * 0.8
    high = np.maximum(open_, close) + wick
    low = np.minimum(open_, close) - np.abs(rng.standard_normal(n)) * vol * close * 0.8
    idx = pd.date_range(start, periods=n, freq=TF_RULE[timeframe.upper()], tz="UTC")
    df = pd.DataFrame({"open": open_, "high": high, "low": low,
                       "close": close, "volume": rng.integers(50, 500, n)}, index=idx)
    # Los mercados de forex no cotizan el fin de semana
    df = df[df.index.dayofweek < 5]
    return _normalize(df)
