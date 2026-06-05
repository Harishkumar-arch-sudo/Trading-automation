"""
indicators.py — Technical indicators used by the strategy
"""

import numpy as np
import pandas as pd


# ─────────────────────────────────────────────────────────────
# RSI  (Wilder's smoothed method via EWM)
# ─────────────────────────────────────────────────────────────

def compute_rsi(closes: pd.Series, period: int = 14) -> float:
    """
    Compute RSI for a closing price series.
    Returns the latest RSI value as a float.
    """
    if len(closes) < period + 1:
        return 50.0   # neutral default when not enough data

    delta    = closes.diff()
    gain     = delta.clip(lower=0)
    loss     = (-delta).clip(lower=0)
    avg_gain = gain.ewm(com=period - 1, min_periods=period).mean()
    avg_loss = loss.ewm(com=period - 1, min_periods=period).mean()
    rs       = avg_gain / avg_loss.replace(0, np.nan)
    rsi      = 100 - (100 / (1 + rs))
    return float(rsi.iloc[-1])


# ─────────────────────────────────────────────────────────────
# PRICE ACTION SIGNAL  (pattern recognition on last 3 candles)
# ─────────────────────────────────────────────────────────────

def price_action_signal(df: pd.DataFrame) -> tuple[str, str]:
    """
    Detect price action momentum patterns on the latest candles.

    Returns
    ───────
    (signal, reason)
      signal : "BULLISH" | "BEARISH" | "NEUTRAL"
      reason : human-readable explanation logged to trade journal
    """
    if len(df) < 4:
        return "NEUTRAL", "Not enough candles for pattern detection"

    c1 = df.iloc[-4]
    c2 = df.iloc[-3]
    c3 = df.iloc[-2]
    c4 = df.iloc[-1]   # most recent (just-closed) candle

    avg_vol = df["volume"].rolling(10).mean().iloc[-1]

    # ── BULLISH patterns ─────────────────────────────────────

    # 1. Breakout candle: green body, breaks above previous candle's high, high volume
    if (c4["close"] > c4["open"] and
            c4["close"] > c3["high"] and
            c4["volume"] > avg_vol * 1.2):
        return "BULLISH", (
            f"Breakout candle (close {c4['close']} > prev high {c3['high']}) "
            f"with {round(c4['volume']/avg_vol,1)}x average volume"
        )

    # 2. Bullish engulfing after 2+ red candles
    if (c2["close"] < c2["open"] and
            c3["close"] < c3["open"] and
            c4["close"] > c4["open"] and
            c4["close"] > c2["open"] and
            c4["open"]  < c3["close"]):
        return "BULLISH", (
            f"Bullish engulfing candle after 2-candle downtrend "
            f"(close={c4['close']} > prev open={c2['open']})"
        )

    # 3. Three consecutive higher closes + increasing volume
    if (c2["close"] > c1["close"] and
            c3["close"] > c2["close"] and
            c4["close"] > c3["close"] and
            c4["volume"] >= c3["volume"]):
        return "BULLISH", (
            f"3 consecutive higher closes ({round(c2['close'],2)}, "
            f"{round(c3['close'],2)}, {round(c4['close'],2)}) with sustained volume"
        )

    # ── BEARISH patterns ─────────────────────────────────────

    # 1. Breakdown candle: red body, breaks below previous candle's low, high volume
    if (c4["close"] < c4["open"] and
            c4["close"] < c3["low"] and
            c4["volume"] > avg_vol * 1.2):
        return "BEARISH", (
            f"Breakdown candle (close {c4['close']} < prev low {c3['low']}) "
            f"with {round(c4['volume']/avg_vol,1)}x average volume"
        )

    # 2. Bearish engulfing after 2+ green candles
    if (c2["close"] > c2["open"] and
            c3["close"] > c3["open"] and
            c4["close"] < c4["open"] and
            c4["close"] < c2["open"] and
            c4["open"]  > c3["close"]):
        return "BEARISH", (
            f"Bearish engulfing candle after 2-candle uptrend "
            f"(close={c4['close']} < prev open={c2['open']})"
        )

    # 3. Three consecutive lower closes + increasing volume
    if (c2["close"] < c1["close"] and
            c3["close"] < c2["close"] and
            c4["close"] < c3["close"] and
            c4["volume"] >= c3["volume"]):
        return "BEARISH", (
            f"3 consecutive lower closes ({round(c2['close'],2)}, "
            f"{round(c3['close'],2)}, {round(c4['close'],2)}) with sustained volume"
        )

    return "NEUTRAL", (
        f"No clear pattern — last close={round(c4['close'],2)}, "
        f"body={round(abs(c4['close']-c4['open']),2)}, "
        f"volume={round(c4['volume']/avg_vol,2)}x avg"
    )
