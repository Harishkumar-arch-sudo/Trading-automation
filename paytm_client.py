"""
paytm_client.py
"""
import requests
import logging
import time

log = logging.getLogger("NSETrader.PaytmClient")
BASE_URL = "https://developer.paytmmoney.com"

class PaytmMoneyClient:
    def __init__(self, api_key, access_token, client_id, security_ids):
        self.api_key = api_key
        self.access_token = access_token
        self.client_id = client_id
        self.security_ids = security_ids

    def _headers(self):
        return {"x-jwt-token": self.access_token, "Content-Type": "application/json"}

    def _security_id(self, symbol):
        sid = self.security_ids.get(symbol.upper())
        if not sid:
            raise ValueError(f"Security ID for {symbol} not found in config")
        return sid

    def get_ltp(self, symbol):
        url = BASE_URL + "/data/v1/price/live"
        resp = requests.get(url, headers=self._headers(), params={"mode":"LTP","pref":f"NSE:{symbol}-EQ"}, timeout=10)
        resp.raise_for_status()
        return float(resp.json()["data"][0]["last_price"])

    def get_candles(self, symbol, timeframe, from_dt, to_dt):
        import requests as _r
        # Convert timeframe minutes to interval string
        interval_map = {"1":"1","3":"3","5":"5","15":"15","30":"30","60":"60"}
        interval = interval_map.get(str(timeframe), "5")
        # Extract date part only
        from_date = from_dt.split(" ")[0]
        to_date = to_dt.split(" ")[0]
        url = "https://developer.paytmmoney.com/data/v1/price-charts/sym"
        payload = {
            "cont": False,
            "exchange": "NSE",
            "expiry": None,
            "fromDate": from_date,
            "instType": "ES",
            "interval": "MINUTE_" + interval if interval != "60" else "HOUR",
            "monthId": None,
            "series": None,
            "strike": None,
            "symbol": symbol,
            "toDate": to_date
        }
        resp = _r.get(url, headers=self._headers(), params=payload, timeout=15)
        if resp.status_code in (404, 429, 400):
            return []
        resp.raise_for_status()
        data = resp.json()
        candles = data.get("data", data.get("candles", []))
        return candles

    def place_market_order(self, symbol, txn_type, quantity):
        payload = {"txn_type":txn_type,"exchange":"NSE","segment":"E","product":"I","security_id":self._security_id(symbol),"quantity":quantity,"validity":"DAY","order_type":"MARKET","price":0,"source":"W"}
        r = requests.post(BASE_URL+"/orders/v1/place/regular", headers=self._headers(), json=payload, timeout=15)
        r.raise_for_status()
        return r.json()

    def place_sl_market_order(self, symbol, txn_type, quantity, trigger_price):
        payload = {"txn_type":txn_type,"exchange":"NSE","segment":"E","product":"I","security_id":self._security_id(symbol),"quantity":quantity,"validity":"DAY","order_type":"SL-M","trigger_price":trigger_price,"price":0,"source":"W"}
        r = requests.post(BASE_URL+"/orders/v1/place/regular", headers=self._headers(), json=payload, timeout=15)
        r.raise_for_status()
        return r.json()

    def get_positions(self):
        r = requests.get(BASE_URL+"/orders/v1/position", headers=self._headers(), timeout=10)
        r.raise_for_status()
        return r.json().get("data", [])

    @staticmethod
    def get_access_token(api_key, api_secret, request_token):
        r = requests.post(BASE_URL+"/accounts/v2/gettoken", json={"api_key":api_key,"api_secret_key":api_secret,"request_token":request_token}, timeout=10)
        r.raise_for_status()
        return r.json().get("access_token")
