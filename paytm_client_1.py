"""
paytm_client.py — Paytm Money REST API wrapper
Docs: https://developer.paytmmoney.com/docs/api/
"""

import requests
import logging

log = logging.getLogger("NSETrader.PaytmClient")

BASE_URL = "https://developer.paytmmoney.com"


class PaytmMoneyClient:
    def __init__(self, api_key: str, access_token: str, client_id: str, security_ids: dict):
        self.api_key       = api_key
        self.access_token  = access_token
        self.client_id     = client_id
        self.security_ids  = security_ids

    def _headers(self):
        return {
            "x-jwt-token" : self.access_token,
            "Content-Type": "application/json",
        }

    def _security_id(self, symbol: str) -> str:
        sid = self.security_ids.get(symbol.upper())
        if not sid:
            raise ValueError(f"Security ID for '{symbol}' not found in config SECURITY_IDS.")
        return sid

    def _post(self, path: str, payload: dict) -> dict:
        url  = BASE_URL + path
        resp = requests.post(url, headers=self._headers(), json=payload, timeout=15)
        resp.raise_for_status()
        return resp.json()

    # ── Market Data ──────────────────────────────────────────────────────────

    def get_ltp(self, symbol: str) -> float:
        """Return Last Traded Price."""
        url  = BASE_URL + "/data/v1/price/live"
        resp = requests.get(
            url,
            headers=self._headers(),
            params={"mode": "LTP", "pref": f"NSE:{symbol}-EQ"},
            timeout=10,
        )
        resp.raise_for_status()
        return float(resp.json()["data"][0]["last_price"])

    def get_candles(self, symbol: str, timeframe: str,
                    from_dt: str, to_dt: str) -> list:
        """
        Fetch intraday OHLCV candles.
        Builds URL manually to avoid requests encoding colons/spaces in params.
        from_dt / to_dt format: "YYYY-MM-DD HH:MM:SS"
        """
        # Build query string manually — do NOT pass via params dict
        # because requests will percent-encode spaces and colons which breaks Paytm API
        query = (
            f"symbol=NSE:{symbol}-EQ"
            f"&resolution={timeframe}"
            f"&from={from_dt.replace(' ', '%20')}"
            f"&to={to_dt.replace(' ', '%20')}"
        )
        url  = f"{BASE_URL}/data/v1/history/intraday?{query}"
        resp = requests.get(url, headers=self._headers(), timeout=15)

        if resp.status_code == 404:
            log.debug(f"[CANDLES] 404 for {symbol} — no data yet")
            return []
        if resp.status_code == 429:
            log.warning(f"[CANDLES] Rate limited — sleeping 2s")
            import time; time.sleep(2)
            return []

        resp.raise_for_status()
        return resp.json().get("candles", [])

    # ── Order Placement ──────────────────────────────────────────────────────

    def place_market_order(self, symbol: str, txn_type: str, quantity: int) -> dict:
        """txn_type: 'B' = Buy, 'S' = Sell/Short. Product 'I' = Intraday MIS."""
        payload = {
            "txn_type"   : txn_type,
            "exchange"   : "NSE",
            "segment"    : "E",
            "product"    : "I",
            "security_id": self._security_id(symbol),
            "quantity"   : quantity,
            "validity"   : "DAY",
            "order_type" : "MARKET",
            "price"      : 0,
            "source"     : "W",
        }
        result = self._post("/orders/v1/place/regular", payload)
        log.info(f"[ORDER] {txn_type} {symbol} x{quantity} MARKET → {result}")
        return result

    def place_sl_market_order(self, symbol: str, txn_type: str,
                               quantity: int, trigger_price: float) -> dict:
        """SL-M order — triggers market order when price crosses trigger_price."""
        payload = {
            "txn_type"     : txn_type,
            "exchange"     : "NSE",
            "segment"      : "E",
            "product"      : "I",
            "security_id"  : self._security_id(symbol),
            "quantity"     : quantity,
            "validity"     : "DAY",
            "order_type"   : "SL-M",
            "trigger_price": trigger_price,
            "price"        : 0,
            "source"       : "W",
        }
        result = self._post("/orders/v1/place/regular", payload)
        log.info(f"[SL-M] {txn_type} {symbol} x{quantity} trigger@{trigger_price} → {result}")
        return result

    def place_limit_order(self, symbol: str, txn_type: str,
                          quantity: int, price: float) -> dict:
        payload = {
            "txn_type"   : txn_type,
            "exchange"   : "NSE",
            "segment"    : "E",
            "product"    : "I",
            "security_id": self._security_id(symbol),
            "quantity"   : quantity,
            "validity"   : "DAY",
            "order_type" : "LIMIT",
            "price"      : price,
            "source"     : "W",
        }
        result = self._post("/orders/v1/place/regular", payload)
        log.info(f"[ORDER] {txn_type} {symbol} x{quantity} LIMIT@{price} → {result}")
        return result

    # ── Positions ────────────────────────────────────────────────────────────

    def get_positions(self) -> list:
        url  = BASE_URL + "/orders/v1/position"
        resp = requests.get(url, headers=self._headers(), timeout=10)
        resp.raise_for_status()
        return resp.json().get("data", [])

    # ── OAuth Token Refresh ──────────────────────────────────────────────────

    @staticmethod
    def get_access_token(api_key: str, api_secret: str, request_token: str) -> str:
        url  = f"{BASE_URL}/accounts/v2/gettoken"
        resp = requests.post(url, json={
            "api_key"        : api_key,
            "api_secret_key" : api_secret,
            "request_token"  : request_token,
        }, timeout=10)
        resp.raise_for_status()
        return resp.json().get("access_token")
