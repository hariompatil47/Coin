# Import required libraries
import requests
import pandas as pd
import datetime as dt
import time
import hmac
import hashlib
import base64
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
response = requests.get(url)
data = response.json()
Currency = "INR"
inr_pair = [i[:-3] + "_" + i[-3:] for i in data if i[-3:] == Currency]

# Data Downloader with RSI calculation
# Data Downloader with RSI calculation
# Data Downloader with RSI calculation
def data_downloader(name, interval):
    url = f"https://public.coindcx.com/market_data/candles?pair=I-{name}&interval={interval}&limit=20"
    response = requests.get(url)
    data = response.json()
    df = pd.DataFrame(data)
    df['date_time'] = pd.to_datetime(df['time'])  # Change this line
    df = df.sort_values(by='date_time')
    df['close_shifted'] = df['close'].shift(1)
    df['roc'] = ((df['close'] - df['close_shifted']) / df['close_shifted']) * 100
    return df



# Order Function
def place_order(side, symbol, price, qty):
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
    response = requests.post(url, data=json_body, headers=headers)
    data = response.json()
    return data

trade_cap = 120
status = {x: {"traded": None, 'qty': None} for x in inr_pair}

# Scan Pair According to RSI
while True:
    for pair in inr_pair:
        df = data_downloader(pair, "15m")
        roc = df.iloc[-1]['roc']  # ROC Value Of Last Candle
        close = df.iloc[-1]['close']  # Close Value Of Last Candle
        
        # Sell Side
        if roc > 0 and status[pair]['traded'] is None:
            Quantity = int(trade_cap / close)
            res = place_order("sell", pair, close, Quantity)
            print(f"{pair} Sell Trade at {close}  {dt.datetime.now().time()}")
            status[pair]['traded'] = "Bought"
            status[pair]['qty'] = Quantity

        # Buy Side
        if roc < 0 and status[pair]['traded'] is None:
            Quantity = int(trade_cap / close)
            res = place_order("buy", pair, close, Quantity)
            print(f"{pair} Buy Trade at {close}  {dt.datetime.now().time()}")
            status[pair]['traded'] = "Sold"
            status[pair]['qty'] = Quantity

        # Buy Exit
        if status[pair]['traded'] == "Bought" and roc <= 0:
            qty1 = status[pair]['qty']
            res = place_order("sell", pair, close, qty1)
            print(f"{pair} Buy Trade Exit at {close}  {dt.datetime.now().time()}")
            status[pair]['traded'] = None
            status[pair]['qty'] = None

        # Sell Exit
        if status[pair]['traded'] == "Sold" and roc >= 0:
            qty2 = status[pair]['qty']
            res = place_order("sell", pair, close, qty2)
            print(f"{pair} Sell Trade Exit at {close}  {dt.datetime.now().time()}")
            status[pair]['traded'] = None
            status[pair]['qty'] = None
