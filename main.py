
import time, logging, json, os
from datetime import datetime
from zoneinfo import ZoneInfo
import yfinance as yf
import pandas as pd
import numpy as np
import requests

IST = ZoneInfo("Asia/Kolkata")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[logging.StreamHandler(), logging.FileHandler("trader.log")]
)
log = logging.getLogger("NSETrader")

from config import CONFIG

# ── Yahoo Finance symbol map ──────────────────────────────
def yf_symbol(s):
    return s.replace("MM","M&M") + ".NS"

# ── RSI ──────────────────────────────────────────────────
def rsi(closes, period=14):
    d = closes.diff()
    g = d.clip(lower=0).ewm(com=period-1, min_periods=period).mean()
    l = (-d).clip(lower=0).ewm(com=period-1, min_periods=period).mean()
    return float(100 - 100/(1 + g/l.replace(0,np.nan))).iloc[-1] if hasattr((100 - 100/(1 + g/l.replace(0,np.nan))),"iloc") else float((100 - 100/(1 + g/l.replace(0,np.nan))).iloc[-1])

def compute_rsi(closes, period=14):
    if len(closes) < period+1: return 50.0
    d = closes.diff()
    g = d.clip(lower=0).ewm(com=period-1, min_periods=period).mean()
    l = (-d).clip(lower=0).ewm(com=period-1, min_periods=period).mean()
    rs = g / l.replace(0, np.nan)
    return float((100 - 100/(1+rs)).iloc[-1])

# ── Price Action ─────────────────────────────────────────
def price_action(df):
    if len(df) < 4: return "NEUTRAL","Not enough candles"
    c1,c2,c3,c4 = df.iloc[-4],df.iloc[-3],df.iloc[-2],df.iloc[-1]
    avg_vol = df["Volume"].rolling(10).mean().iloc[-1]
    if c4["Close"]>c4["Open"] and c4["Close"]>c3["High"] and c4["Volume"]>avg_vol*1.2:
        return "BULLISH",f"Breakout above prev high {round(c3['High'],2)} with high volume"
    if c2["Close"]<c2["Open"] and c3["Close"]<c3["Open"] and c4["Close"]>c4["Open"] and c4["Close"]>c2["Open"]:
        return "BULLISH","Bullish engulfing after 2 red candles"
    if c4["Close"]<c4["Open"] and c4["Close"]<c3["Low"] and c4["Volume"]>avg_vol*1.2:
        return "BEARISH",f"Breakdown below prev low {round(c3['Low'],2)} with high volume"
    if c2["Close"]>c2["Open"] and c3["Close"]>c3["Open"] and c4["Close"]<c4["Open"] and c4["Close"]<c2["Open"]:
        return "BEARISH","Bearish engulfing after 2 green candles"
    return "NEUTRAL","No clear pattern"

# ── Paytm Order ──────────────────────────────────────────
def place_order(symbol, txn_type, qty):
    sid = CONFIG["SECURITY_IDS"].get(symbol)
    if not sid: log.error(f"No security ID for {symbol}"); return
    payload = {"txn_type":txn_type,"exchange":"NSE","segment":"E","product":"I",
               "security_id":sid,"quantity":qty,"validity":"DAY","order_type":"MARKET","price":0,"source":"W"}
    r = requests.post("https://developer.paytmmoney.com/orders/v1/place/regular",
                      headers={"x-jwt-token":CONFIG["ACCESS_TOKEN"],"Content-Type":"application/json"},
                      json=payload, timeout=15)
    log.info(f"ORDER {txn_type} {symbol} x{qty}: {r.status_code} {r.text[:100]}")
    return r.json()

def place_sl(symbol, txn_type, qty, trigger):
    sid = CONFIG["SECURITY_IDS"].get(symbol)
    if not sid: return
    payload = {"txn_type":txn_type,"exchange":"NSE","segment":"E","product":"I",
               "security_id":sid,"quantity":qty,"validity":"DAY","order_type":"SL-M",
               "trigger_price":trigger,"price":0,"source":"W"}
    r = requests.post("https://developer.paytmmoney.com/orders/v1/place/regular",
                      headers={"x-jwt-token":CONFIG["ACCESS_TOKEN"],"Content-Type":"application/json"},
                      json=payload, timeout=15)
    log.info(f"SL {txn_type} {symbol} trigger@{trigger}: {r.status_code}")

# ── Journal ──────────────────────────────────────────────
journal = []
def save_journal():
    open("trade_log.json","w").write(json.dumps(journal, indent=2, default=str))

def log_trade(symbol, action, entry, sl, tgt, qty, rsi_val, pa, reason):
    rec = {"id":len(journal)+1,"time":datetime.now(IST).isoformat(),"symbol":symbol,
           "action":action,"entry":entry,"sl":sl,"tgt":tgt,"qty":qty,
           "rsi":round(rsi_val,2),"pa":pa,"reason":reason,
           "status":"OPEN","exit":None,"pnl":None}
    journal.append(rec)
    save_journal()
    log.info(f"TRADE #{rec['id']} {action} {symbol} entry={entry} SL={sl} TGT={tgt} | RSI={round(rsi_val,2)} | {reason}")
    return rec["id"]

def log_exit(tid, exit_price, reason):
    for r in journal:
        if r["id"]==tid:
            r["exit"]=exit_price; r["status"]="CLOSED"; r["exit_reason"]=reason
            r["pnl"]=round((exit_price-r["entry"])*r["qty"],2) if r["action"]=="BUY" else round((r["entry"]-exit_price)*r["qty"],2)
            save_journal()
            log.info(f"EXIT #{tid} {r['symbol']} @{exit_price} | {reason} | PnL=Rs.{r['pnl']}")

# ── Main Strategy ────────────────────────────────────────
open_trades = {}

def evaluate(symbol):
    try:
        df = yf.download(yf_symbol(symbol), period="1d", interval="5m", progress=False)
        if len(df) < 19:
            log.debug(f"[SKIP] {symbol}: only {len(df)} candles")
            return
        closes = df["Close"].squeeze()
        rsi_val = compute_rsi(closes, CONFIG["RSI_PERIOD"])
        pa_sig, pa_reason = price_action(df)
        ltp = float(closes.iloc[-1])
        qty = max(1, int(CONFIG["MAX_CAPITAL_PER_TRADE"]/ltp))
        sl_pct = CONFIG["STOPLOSS_PCT"]/100
        tgt_pct = CONFIG["TARGET_PCT"]/100

        if rsi_val < CONFIG["RSI_OVERSOLD"] and pa_sig=="BULLISH":
            sl=round(ltp*(1-sl_pct),2); tgt=round(ltp*(1+tgt_pct),2)
            reason=f"RSI={round(rsi_val,2)} < {CONFIG['RSI_OVERSOLD']} (oversold) + {pa_reason}"
            tid=log_trade(symbol,"BUY",ltp,sl,tgt,qty,rsi_val,pa_reason,reason)
            place_order(symbol,"B",qty)
            place_sl(symbol,"S",qty,sl)
            open_trades[symbol]={"tid":tid,"side":"LONG","qty":qty,"entry":ltp,"sl":sl,"tgt":tgt}

        elif rsi_val > CONFIG["RSI_OVERBOUGHT"] and pa_sig=="BEARISH":
            sl=round(ltp*(1+sl_pct),2); tgt=round(ltp*(1-tgt_pct),2)
            reason=f"RSI={round(rsi_val,2)} > {CONFIG['RSI_OVERBOUGHT']} (overbought) + {pa_reason}"
            tid=log_trade(symbol,"SELL_SHORT",ltp,sl,tgt,qty,rsi_val,pa_reason,reason)
            place_order(symbol,"S",qty)
            place_sl(symbol,"B",qty,sl)
            open_trades[symbol]={"tid":tid,"side":"SHORT","qty":qty,"entry":ltp,"sl":sl,"tgt":tgt}
        else:
            log.info(f"[SKIP] {symbol}: RSI={round(rsi_val,2)} PA={pa_sig}")
    except Exception as e:
        log.error(f"[ERROR] {symbol}: {e}")

def monitor():
    for symbol, t in list(open_trades.items()):
        try:
            ltp = float(yf.download(yf_symbol(symbol), period="1d", interval="1m", progress=False)["Close"].iloc[-1])
        except: continue
        if t["side"]=="LONG":
            if ltp>=t["tgt"]: place_order(symbol,"S",t["qty"]); log_exit(t["tid"],ltp,"Target hit"); del open_trades[symbol]
            elif ltp<=t["sl"]: log_exit(t["tid"],ltp,"Stoploss hit"); del open_trades[symbol]
            else: log.info(f"[HOLD] {symbol} LONG ltp={ltp} SL={t['sl']} TGT={t['tgt']} PnL=Rs.{round((ltp-t['entry'])*t['qty'],2)}")
        elif t["side"]=="SHORT":
            if ltp<=t["tgt"]: place_order(symbol,"B",t["qty"]); log_exit(t["tid"],ltp,"Target hit"); del open_trades[symbol]
            elif ltp>=t["sl"]: log_exit(t["tid"],ltp,"Stoploss hit"); del open_trades[symbol]
            else: log.info(f"[HOLD] {symbol} SHORT ltp={ltp} SL={t['sl']} TGT={t['tgt']} PnL=Rs.{round((t['entry']-ltp)*t['qty'],2)}")

def square_off_all(reason):
    for symbol, t in list(open_trades.items()):
        txn = "S" if t["side"]=="LONG" else "B"
        place_order(symbol, txn, t["qty"])
        try: ltp = float(yf.download(yf_symbol(symbol),period="1d",interval="1m",progress=False)["Close"].iloc[-1])
        except: ltp = t["entry"]
        log_exit(t["tid"], ltp, reason)
        del open_trades[symbol]

# ── Run ──────────────────────────────────────────────────
log.info("="*55)
log.info("  NSE Trader | Yahoo Finance + Paytm Money Orders")
log.info(f"  Stocks: {len(CONFIG['WATCHLIST'])} | SL:{CONFIG['STOPLOSS_PCT']}% TGT:{CONFIG['TARGET_PCT']}%")
log.info("="*55)

scan_idx = 0
batch = 5

try:
    while True:
        now = datetime.now(IST)
        if now.hour < 9 or (now.hour==9 and now.minute<15):
            secs = ((9*60+15) - (now.hour*60+now.minute))*60
            log.info(f"Market opens in {secs//60}m — waiting...")
            time.sleep(min(secs,60)); continue
        if now.hour > 15 or (now.hour==15 and now.minute>=10):
            square_off_all("End of day"); break

        monitor()

        if not (now.hour==14 and now.minute>=45):
            if len(open_trades) < CONFIG["MAX_OPEN_TRADES"]:
                wl = CONFIG["WATCHLIST"]
                chunk = wl[scan_idx:scan_idx+batch] or wl[:batch]
                scan_idx = (scan_idx+batch) % len(wl)
                log.info(f"[SCAN] {chunk}")
                for s in chunk:
                    if s not in open_trades and len(open_trades)<CONFIG["MAX_OPEN_TRADES"]:
                        evaluate(s)
                        time.sleep(0.5)

        log.info(f"[LOOP] Open trades: {list(open_trades.keys())} | Sleeping 30s...")
        time.sleep(30)

except KeyboardInterrupt:
    log.info("Stopping — squaring off...")
    square_off_all("Manual stop")
