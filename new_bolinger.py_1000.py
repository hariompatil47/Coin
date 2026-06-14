# Import required libraries
import requests
import pandas as pd
import datetime as dt
import time
import talib as ta
import hmac
import hashlib
import json

# Read API credentials from file
with open("cread.json", "r") as file:
    cread = json.load(file)

# Assign API Key and Secret
key = cread['api_key']
secret = cread['api_secret']
secret_bytes = bytes(secret, encoding='utf-8')

# Generate timestamp
timeStamp = int(round(time.time() * 1000))

# Download symbol names and convert
url = "https://api.coindcx.com/exchange/v1/markets"
try:
    response = requests.get(url, timeout=10)
    response.raise_for_status()
    data = response.json()
except Exception as e:
    print("Error fetching market symbols:", e)
    data = []

Currency = "INR"
inr_pair = [i[:-3] + "_" + i[-3:] for i in data if i.endswith(Currency)]

# Data Downloader with Bollinger Bands calculation
def data_downloader(name, interval):
    try:
        url = f"https://public.coindcx.com/market_data/candles?pair=I-{name}&interval={interval}&limit=20"
        response = requests.get(url, timeout=10)
        response.raise_for_status()
        data = response.json()
    except Exception as e:
        print(f"Error fetching candles for {name}: {e}")
        return None

    if not isinstance(data, list) or len(data) == 0:
        return None

    df = pd.DataFrame(data)
    df['date_time'] = df['time'].apply(
        lambda x: time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(int(str(x)[:-3])))
    )
    df['date_time'] = pd.to_datetime(df['date_time'])
    df = df.sort_values(by='date_time').reset_index(drop=True)
    df = df[['date_time', 'open', 'high', 'low', 'close', 'volume']]
    df['upperband'], df['middleband'], df['lowerband'] = ta.BBANDS(
        df.close, timeperiod=20, nbdevup=2, nbdevdn=2, matype=0
    )
    return df

# Order Function
def place_order(side, symbol, price, qty):
    price = float(price)
    qty = float(qty)   # allow fractional qty
    timeStamp = int(round(time.time() * 1000))

    body = {
        "side": side,
        "order_type": "limit_order",
        "market": symbol,
        "price_per_unit": price,
        "total_quantity": qty,
        "timestamp": timeStamp
    }
    json_body = json.dumps(body, separators=(',', ':'))
    signature = hmac.new(secret_bytes, json_body.encode(), hashlib.sha256).hexdigest()

    url = "https://api.coindcx.com/exchange/v1/orders/create"
    headers = {
        'Content-Type': 'application/json',
        'X-AUTH-APIKEY': key,
        'X-AUTH-SIGNATURE': signature
    }
    try:
        response = requests.post(url, data=json_body, headers=headers, timeout=10)
        return response.json()
    except Exception as e:
        print(f"Order placement error for {symbol}: {e}")
        return None

# Trading settings
trade_cap = 300
status = {x: {"traded": None, 'qty': None} for x in inr_pair}

# Main loop
while True:
    for pair in inr_pair:
        df = data_downloader(pair, '15m')
        if df is None:
            continue

        close = df.iloc[-1]['close']
        upper_band = df.iloc[-1]['upperband']
        lower_band = df.iloc[-1]['lowerband']

        # ✅ Only trade coins with price greater than 1000 INR
        if close <= 50:
            continue

        buy_price = df.iloc[-1]['open']
        target_price = buy_price * 1.035  # 3.5% profit target

        # Sell condition
        if close > upper_band and status[pair]['traded'] is None:
            pair1 = pair.replace("_", "")
            Quantity = round(trade_cap / close, 6)
            res = place_order("sell", pair1, close, Quantity)
            print(f"{pair} Sell Trade at {close}  {dt.datetime.now().time()}")
            status[pair]['traded'] = "Bought"
            status[pair]['qty'] = Quantity

        # Buy condition
        if close < lower_band and status[pair]['traded'] is None:
            pair2 = pair.replace("_", "")
            Quantity = round(trade_cap / close, 6)
            res = place_order("buy", pair2, close, Quantity)
            print(f"{pair} Buy Trade at {close}  {dt.datetime.now().time()}")
            status[pair]['traded'] = "Sold"
            status[pair]['qty'] = Quantity

        # Buy Exit (profit 3.5%)
        if status[pair]['traded'] == "Bought" and close >= target_price:
            pair2 = pair.replace("_", "")
            qty1 = status[pair]['qty']
            res = place_order("sell", pair2, close, qty1)
            print(f"{pair} Buy Trade Exit at {close}  {dt.datetime.now().time()}")
            status[pair]['traded'] = None
            status[pair]['qty'] = None

        # Sell Exit
        if status[pair]['traded'] == "Sold" and close > lower_band:
            pair2 = pair.replace("_", "")
            qty2 = status[pair]['qty']
            res = place_order("buy", pair2, close, qty2)
            print(f"{pair} Sell Trade Exit at {close}  {dt.datetime.now().time()}")
            status[pair]['traded'] = None
            status[pair]['qty'] = None

    time.sleep(5)  # small delay to avoid API overload
