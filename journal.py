"""
journal.py — Persistent trade journal.
Every signal, entry, exit and skip is logged here with full reasoning.
File: trade_log.json  (human-readable, load into Excel or any JSON viewer)
"""

import os
import json
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
log = logging.getLogger("NSETrader.Journal")


class TradeJournal:
    """
    Stores every trade decision in a JSON file.

    Schema per record
    ─────────────────
    {
      "id"          : int,
      "timestamp"   : ISO8601 string (IST),
      "symbol"      : str,
      "action"      : "BUY" | "SELL_SHORT" | "SKIPPED",
      "entry_price" : float | null,
      "stoploss"    : float | null,
      "target"      : float | null,
      "quantity"    : int   | null,
      "indicators"  : { "rsi": float, "price_action": str },
      "reasoning"   : str,          ← plain-English explanation
      "status"      : "OPEN" | "CLOSED" | "SKIPPED",
      "exit_price"  : float | null,
      "exit_time"   : ISO8601 | null,
      "exit_reason" : str    | null,
      "pnl"         : float  | null   ← INR profit/loss
    }
    """

    def __init__(self, filepath: str):
        self.filepath = filepath
        self.records: list[dict] = []
        if os.path.exists(filepath):
            with open(filepath, encoding="utf-8") as f:
                try:
                    self.records = json.load(f)
                except json.JSONDecodeError:
                    log.warning(f"[JOURNAL] Could not parse {filepath}; starting fresh.")
                    self.records = []

    # ── persistence ─────────────────────────────────────────────────────────

    def _save(self):
        with open(self.filepath, "w", encoding="utf-8") as f:
            json.dump(self.records, f, indent=2, default=str)

    # ── logging ─────────────────────────────────────────────────────────────

    def log_signal(
        self,
        symbol: str,
        action: str,           # "BUY" | "SELL_SHORT" | "SKIPPED"
        entry: float | None,
        stoploss: float | None,
        target: float | None,
        rsi: float,
        price_action_reason: str,
        quantity: int | None,
        reasoning: str,
    ) -> int:
        """Log a new trade signal or skip decision. Returns record ID."""
        record = {
            "id"         : len(self.records) + 1,
            "timestamp"  : datetime.now(IST).isoformat(),
            "symbol"     : symbol,
            "action"     : action,
            "entry_price": entry,
            "stoploss"   : stoploss,
            "target"     : target,
            "quantity"   : quantity,
            "indicators" : {
                "rsi"         : round(rsi, 2) if rsi else None,
                "price_action": price_action_reason,
            },
            "reasoning"  : reasoning,
            "status"     : "OPEN" if action in ("BUY", "SELL_SHORT") else "SKIPPED",
            "exit_price" : None,
            "exit_time"  : None,
            "exit_reason": None,
            "pnl"        : None,
        }
        self.records.append(record)
        self._save()

        prefix = "✅" if action == "BUY" else ("🔻" if action == "SELL_SHORT" else "⏭️")
        log.info(
            f"[JOURNAL #{record['id']}] {prefix} {action} {symbol} "
            f"entry={entry} SL={stoploss} TGT={target} qty={quantity} | "
            f"RSI={round(rsi,2) if rsi else 'N/A'} | {reasoning}"
        )
        return record["id"]

    def log_exit(self, trade_id: int, exit_price: float, exit_reason: str):
        """Update an existing trade record with exit info and PnL."""
        for rec in self.records:
            if rec["id"] == trade_id:
                rec["exit_price"] = exit_price
                rec["exit_time"]  = datetime.now(IST).isoformat()
                rec["exit_reason"]= exit_reason
                rec["status"]     = "CLOSED"

                if rec["action"] == "BUY" and rec["entry_price"]:
                    rec["pnl"] = round(
                        (exit_price - rec["entry_price"]) * (rec["quantity"] or 1), 2
                    )
                elif rec["action"] == "SELL_SHORT" and rec["entry_price"]:
                    rec["pnl"] = round(
                        (rec["entry_price"] - exit_price) * (rec["quantity"] or 1), 2
                    )

                self._save()
                emoji = "💚" if (rec["pnl"] or 0) >= 0 else "❤️"
                log.info(
                    f"[JOURNAL #{trade_id}] {emoji} EXIT {rec['symbol']} "
                    f"@ {exit_price} | Reason: {exit_reason} | PnL: ₹{rec['pnl']}"
                )
                return
        log.warning(f"[JOURNAL] Trade ID {trade_id} not found for exit update.")

    # ── reporting ────────────────────────────────────────────────────────────

    def summary(self):
        """Print end-of-day P&L summary to log."""
        closed = [r for r in self.records if r["status"] == "CLOSED"]
        skipped = [r for r in self.records if r["status"] == "SKIPPED"]
        if not closed and not skipped:
            log.info("[SUMMARY] No trades today.")
            return

        pnls      = [r["pnl"] for r in closed if r["pnl"] is not None]
        total_pnl = round(sum(pnls), 2)
        wins      = sum(1 for p in pnls if p > 0)
        losses    = sum(1 for p in pnls if p < 0)
        win_rate  = round(wins / len(pnls) * 100, 1) if pnls else 0

        log.info("=" * 55)
        log.info("  END-OF-DAY SUMMARY")
        log.info(f"  Executed : {len(closed)}  |  Skipped: {len(skipped)}")
        log.info(f"  Wins     : {wins}  |  Losses : {losses}  |  Win%: {win_rate}%")
        log.info(f"  Total PnL: ₹{total_pnl}")
        log.info("=" * 55)

        for r in closed:
            emoji = "✅" if (r["pnl"] or 0) >= 0 else "❌"
            log.info(
                f"  {emoji} #{r['id']:>3} {r['symbol']:<12} {r['action']:<11} "
                f"entry={r['entry_price']}  exit={r['exit_price']}  "
                f"PnL=₹{r['pnl']}  [{r['exit_reason']}]"
            )
