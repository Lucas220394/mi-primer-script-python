"""Indicadores técnicos base, todos causales (sin mirar al futuro)."""
from __future__ import annotations

import numpy as np
import pandas as pd


def ema(series: pd.Series, length: int) -> pd.Series:
    return series.ewm(span=length, adjust=False, min_periods=length).mean()


def sma(series: pd.Series, length: int) -> pd.Series:
    return series.rolling(length, min_periods=length).mean()


def true_range(df: pd.DataFrame) -> pd.Series:
    prev_close = df["close"].shift(1)
    tr = pd.concat(
        [
            df["high"] - df["low"],
            (df["high"] - prev_close).abs(),
            (df["low"] - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return tr


def atr(df: pd.DataFrame, length: int = 14) -> pd.Series:
    """ATR de Wilder (el mismo que usa TradingView con ta.atr)."""
    tr = true_range(df)
    return tr.ewm(alpha=1.0 / length, adjust=False, min_periods=length).mean()


def rsi(series: pd.Series, length: int = 14) -> pd.Series:
    delta = series.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    avg_gain = gain.ewm(alpha=1.0 / length, adjust=False, min_periods=length).mean()
    avg_loss = loss.ewm(alpha=1.0 / length, adjust=False, min_periods=length).mean()
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    out = 100.0 - (100.0 / (1.0 + rs))
    return out.fillna(50.0)


def adx(df: pd.DataFrame, length: int = 14) -> pd.Series:
    """ADX de Wilder. Mide fuerza de tendencia, no dirección."""
    up = df["high"].diff()
    down = -df["low"].diff()
    plus_dm = np.where((up > down) & (up > 0), up, 0.0)
    minus_dm = np.where((down > up) & (down > 0), down, 0.0)
    atr_ = true_range(df).ewm(alpha=1.0 / length, adjust=False, min_periods=length).mean()
    plus_di = 100 * pd.Series(plus_dm, index=df.index).ewm(
        alpha=1.0 / length, adjust=False, min_periods=length
    ).mean() / atr_
    minus_di = 100 * pd.Series(minus_dm, index=df.index).ewm(
        alpha=1.0 / length, adjust=False, min_periods=length
    ).mean() / atr_
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0.0, np.nan)
    return dx.ewm(alpha=1.0 / length, adjust=False, min_periods=length).mean()


def body(df: pd.DataFrame) -> pd.Series:
    return (df["close"] - df["open"]).abs()


def is_bullish_engulfing(df: pd.DataFrame) -> pd.Series:
    prev_o, prev_c = df["open"].shift(1), df["close"].shift(1)
    cond = (
        (df["close"] > df["open"])
        & (prev_c < prev_o)
        & (df["close"] >= prev_o)
        & (df["open"] <= prev_c)
    )
    return cond.fillna(False)


def is_bearish_engulfing(df: pd.DataFrame) -> pd.Series:
    prev_o, prev_c = df["open"].shift(1), df["close"].shift(1)
    cond = (
        (df["close"] < df["open"])
        & (prev_c > prev_o)
        & (df["close"] <= prev_o)
        & (df["open"] >= prev_c)
    )
    return cond.fillna(False)


def is_bullish_pin(df: pd.DataFrame, wick_ratio: float = 2.0) -> pd.Series:
    rng = (df["high"] - df["low"]).replace(0.0, np.nan)
    lower_wick = df[["open", "close"]].min(axis=1) - df["low"]
    upper_wick = df["high"] - df[["open", "close"]].max(axis=1)
    cond = (lower_wick > wick_ratio * body(df)) & (lower_wick > upper_wick) & (rng > 0)
    return cond.fillna(False)


def is_bearish_pin(df: pd.DataFrame, wick_ratio: float = 2.0) -> pd.Series:
    rng = (df["high"] - df["low"]).replace(0.0, np.nan)
    lower_wick = df[["open", "close"]].min(axis=1) - df["low"]
    upper_wick = df["high"] - df[["open", "close"]].max(axis=1)
    cond = (upper_wick > wick_ratio * body(df)) & (upper_wick > lower_wick) & (rng > 0)
    return cond.fillna(False)
