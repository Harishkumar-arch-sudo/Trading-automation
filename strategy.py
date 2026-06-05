"""
strategy.py — RSI + Price Action intraday strategy engine
"""

import logging
import pandas as pd
from datetime import datetime, time as dtime
from zoneinfo import ZoneInfo

from indicators import compute_rsi, price_action_signal
from journal import TradeJournal
from paytm_client import PaytmMoneyClient

IST = ZoneInfo("Asia/Kolkata")
log = logging.getLogger("NSETrader.Strategy")


class RSIPriceActionStrategy:
    """
    ╔══════════════════════════════════════════════════════════╗
    ║  ENTRY RULES                                             ║
    ║  LONG  : RSI < RSI_OVERSOLD  AND price action BULLISH   ║
    ║  SHORT : RSI > RSI_OVERBOUGHT AND price action BEARISH  ║
    ║                                                          ║
    ║  EXIT RULES (whichever fires first)                      ║
    ║  1. SL-M stoploss order triggered by broker             ║
    ║  2. Target hit (monitored in loop, market order exit)   ║
    ║  3. Force square-off at SQUARE_OFF_TIME                 ║
    ╚══════════════════════════════════════════════════════════╝
    """

    def __init__(self, client: PaytmMoneyClient, journal: TradeJournal, cfg: dict):
        self.client  = client
        self.journal = journal
        self.cfg     = cfg
        # symbol → { tid, side, qty, entry, sl, tgt, sl_order_id }
        self.open_trades: dict[str, dict] = {}

    # ── helpers ─────────────────────────────────────────────────────────────

    def _now_ist(self) -> dtime:
        return datetime.now(IST).time()

    @staticmethod
    def _parse_time(s: str) -> dtime:
        h, m = map(int, s.split(":"))
        return dtime(h, m)

    def _candles_df(self, symbol: str) -> pd.DataFrame:
        today = datetime.now(IST).strftime("%Y-%m-%d")
        raw = self.client.get_candles(
            symbol,
            self.cfg["CANDLE_TF"],
            f"{today} 09:15:00",
            f"{today} 15:30:00",
        )
        if not raw:
            return pd.DataFrame()
        df = pd.DataFrame(raw, columns=["timestamp", "open", "high", "low", "close", "volume"])
        df[["open", "high", "low", "close", "volume"]] = (
            df[["open", "high", "low", "close", "volume"]].astype(float)
        )
        return df

    def _calc_qty(self, price: float) -> int:
        qty = int(self.cfg["MAX_CAPITAL_PER_TRADE"] / price)
        return max(qty, 1)

    # ── main loop call ───────────────────────────────────────────────────────

    def run_once(self):
        now          = self._now_ist()
        square_off   = self._parse_time(self.cfg["SQUARE_OFF_TIME"])
        no_new_trade = self._parse_time(self.cfg["NO_NEW_TRADE_AFTER"])

        # 1 ── Force square-off
        if now >= square_off:
            self._square_off_all("End-of-day auto square-off")
            return

        # 2 ── Monitor existing positions for target/SL
        self._monitor_open_trades()

        # 3 ── New signal scan
        if now >= no_new_trade:
            log.info(f"[LOOP] After {self.cfg['NO_NEW_TRADE_AFTER']} — no new entries.")
            return

        if len(self.open_trades) >= self.cfg["MAX_OPEN_TRADES"]:
            log.info(f"[LOOP] Max open trades ({self.cfg['MAX_OPEN_TRADES']}) reached.")
            return

        for symbol in self.cfg["WATCHLIST"]:
            if symbol in self.open_trades:
                continue
            try:
                self._evaluate(symbol)
            except Exception as exc:
                log.error(f"[ERROR] {symbol}: {exc}", exc_info=True)

    # ── signal evaluation ────────────────────────────────────────────────────

    def _evaluate(self, symbol: str):
        df = self._candles_df(symbol)
        min_candles = self.cfg["RSI_PERIOD"] + 5
        if len(df) < min_candles:
            log.debug(f"[SKIP] {symbol}: only {len(df)} candles, need {min_candles}")
            return

        rsi              = compute_rsi(df["close"], self.cfg["RSI_PERIOD"])
        pa_signal, pa_reason = price_action_signal(df)
        ltp              = float(df["close"].iloc[-1])
        qty              = self._calc_qty(ltp)

        sl_mult  = self.cfg["STOPLOSS_PCT"]  / 100
        tgt_mult = self.cfg["TARGET_PCT"]    / 100

        ob = self.cfg["RSI_OVERBOUGHT"]
        os_ = self.cfg["RSI_OVERSOLD"]

        # ── LONG ──────────────────────────────────────────────────────────
        if rsi < os_ and pa_signal == "BULLISH":
            sl  = round(ltp * (1 - sl_mult), 2)
            tgt = round(ltp * (1 + tgt_mult), 2)
            reasoning = (
                f"LONG entry triggered. "
                f"RSI={round(rsi,2)} is below oversold threshold ({os_}), "
                f"suggesting the stock is oversold and due for a bounce. "
                f"Price action confirms upward momentum: {pa_reason}. "
                f"Entry={ltp}, SL={sl} ({self.cfg['STOPLOSS_PCT']}% below entry), "
                f"Target={tgt} ({self.cfg['TARGET_PCT']}% above entry), "
                f"Qty={qty}, Capital=₹{round(ltp*qty,2)}."
            )
            tid = self.journal.log_signal(
                symbol, "BUY", ltp, sl, tgt, rsi, pa_reason, qty, reasoning
            )
            self._enter_long(symbol, qty, ltp, sl, tgt, tid)

        # ── SHORT ─────────────────────────────────────────────────────────
        elif rsi > ob and pa_signal == "BEARISH":
            sl  = round(ltp * (1 + sl_mult), 2)
            tgt = round(ltp * (1 - tgt_mult), 2)
            reasoning = (
                f"SHORT entry triggered. "
                f"RSI={round(rsi,2)} is above overbought threshold ({ob}), "
                f"suggesting the stock is overbought and due for a pullback. "
                f"Price action confirms downward momentum: {pa_reason}. "
                f"Entry={ltp}, SL={sl} ({self.cfg['STOPLOSS_PCT']}% above entry), "
                f"Target={tgt} ({self.cfg['TARGET_PCT']}% below entry), "
                f"Qty={qty}, Capital=₹{round(ltp*qty,2)}."
            )
            tid = self.journal.log_signal(
                symbol, "SELL_SHORT", ltp, sl, tgt, rsi, pa_reason, qty, reasoning
            )
            self._enter_short(symbol, qty, ltp, sl, tgt, tid)

        else:
            # Log every skip so you can review why no trade was taken
            skip_reason = (
                f"No signal. RSI={round(rsi,2)} "
                f"(need <{os_} for LONG or >{ob} for SHORT). "
                f"Price action={pa_signal} ({pa_reason})."
            )
            self.journal.log_signal(
                symbol, "SKIPPED", ltp, None, None,
                rsi, pa_reason, None, skip_reason
            )

    # ── order execution ──────────────────────────────────────────────────────

    def _enter_long(self, symbol, qty, entry, sl, tgt, tid):
        log.info(f"[ENTER LONG] {symbol} x{qty} entry≈{entry} SL={sl} TGT={tgt}")
        self.client.place_market_order(symbol, "B", qty)
        sl_resp = self.client.place_sl_market_order(symbol, "S", qty, sl)
        sl_order_id = sl_resp.get("data", {}).get("order_id")
        self.open_trades[symbol] = {
            "tid": tid, "side": "LONG", "qty": qty,
            "entry": entry, "sl": sl, "tgt": tgt,
            "sl_order_id": sl_order_id,
        }

    def _enter_short(self, symbol, qty, entry, sl, tgt, tid):
        log.info(f"[ENTER SHORT] {symbol} x{qty} entry≈{entry} SL={sl} TGT={tgt}")
        self.client.place_market_order(symbol, "S", qty)
        sl_resp = self.client.place_sl_market_order(symbol, "B", qty, sl)
        sl_order_id = sl_resp.get("data", {}).get("order_id")
        self.open_trades[symbol] = {
            "tid": tid, "side": "SHORT", "qty": qty,
            "entry": entry, "sl": sl, "tgt": tgt,
            "sl_order_id": sl_order_id,
        }

    # ── monitoring ───────────────────────────────────────────────────────────

    def _monitor_open_trades(self):
        for symbol, trade in list(self.open_trades.items()):
            try:
                ltp = self.client.get_ltp(symbol)
            except Exception as exc:
                log.warning(f"[MONITOR] Quote error for {symbol}: {exc}")
                continue

            tid = trade["tid"]

            if trade["side"] == "LONG":
                if ltp >= trade["tgt"]:
                    log.info(f"[TARGET HIT] {symbol} LONG @ {ltp} (target={trade['tgt']})")
                    self._exit_trade(symbol, trade, ltp, "Target hit")
                elif ltp <= trade["sl"]:
                    log.info(f"[SL HIT] {symbol} LONG @ {ltp} (sl={trade['sl']})")
                    self._exit_trade(symbol, trade, ltp, "Stoploss hit")
                else:
                    log.debug(f"[HOLD] {symbol} LONG ltp={ltp} SL={trade['sl']} TGT={trade['tgt']}")

            elif trade["side"] == "SHORT":
                if ltp <= trade["tgt"]:
                    log.info(f"[TARGET HIT] {symbol} SHORT @ {ltp} (target={trade['tgt']})")
                    self._exit_trade(symbol, trade, ltp, "Target hit")
                elif ltp >= trade["sl"]:
                    log.info(f"[SL HIT] {symbol} SHORT @ {ltp} (sl={trade['sl']})")
                    self._exit_trade(symbol, trade, ltp, "Stoploss hit")
                else:
                    log.debug(f"[HOLD] {symbol} SHORT ltp={ltp} SL={trade['sl']} TGT={trade['tgt']}")

    def _exit_trade(self, symbol: str, trade: dict, ltp: float, reason: str):
        """Place exit market order and record in journal."""
        txn = "S" if trade["side"] == "LONG" else "B"
        try:
            self.client.place_market_order(symbol, txn, trade["qty"])
        except Exception as exc:
            log.error(f"[EXIT ERROR] {symbol}: {exc}")
        self.journal.log_exit(trade["tid"], ltp, reason)
        del self.open_trades[symbol]

    def _square_off_all(self, reason: str):
        if not self.open_trades:
            return
        log.warning(f"[SQUARE-OFF] {reason} — {len(self.open_trades)} position(s) open.")
        for symbol, trade in list(self.open_trades.items()):
            try:
                ltp = self.client.get_ltp(symbol)
            except Exception:
                ltp = trade["entry"]
            self._exit_trade(symbol, trade, ltp, reason)
