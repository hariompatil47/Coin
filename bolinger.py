# Import required libraries
import requests
import pandas as pd
import datetime as dt
import time
import talib as ta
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

# Data Downloader with Bollinger Bands calculation
# Data Downloader https://public.coindcx.com/market_data/candles?pair=B-BTC_USDT&interval=1m
def data_downloader(name, interval):
    url = f"https://public.coindcx.com/market_data/candles?pair=I-{name}&interval={interval}&limit=20"
    response = requests.get(url)
    data = response.json()
    df = pd.DataFrame(data)
    df['date_time'] = df['time'].apply(lambda x: time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(int(str(x)[:-3]))))
    df['date_time'] = pd.to_datetime(df['date_time'])
    df = df.sort_values(by='date_time')
    df = df.reset_index(drop=True)
    df = df[['date_time', 'open', 'high', 'low', 'close', 'volume']]
    df['upperband'], df['middleband'], df['lowerband'] = ta.BBANDS(df.close, timeperiod=20, nbdevup=2, nbdevdn=2, matype=0)
    return df


# Order Function
# Order Function
# Order Function
def place_order(side, symbol, price, qty):
    # Convert Price and Quantity to regular Python types
    price = float(price)
    qty = int(qty)

    # Ensure timestamp is an integer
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
    response = requests.post(url, data=json_body, headers=headers)
    data = response.json()
    return data




trade_cap = 300  # Default value
status = {x: {"traded": None, 'qty': None} for x in inr_pair}

# Scan Pair According to Bollinger Bands
while True:
    for pair in inr_pair:
        df = data_downloader(pair, '15m')
        close = df.iloc[-1]['close']  # Close Value Of Last Candle
        upper_band = df.iloc[-1]['upperband']
        lower_band = df.iloc[-1]['lowerband']
        
        # Calculate target price for profit-taking
        buy_price = df.iloc[-1]['open']  # Assume buy price is open price of current candle
        target_price = buy_price * 1.035  # Target price is 3.5% higher than the buy price
       
        # Sell Side current closing price is above the upper Bollinger Band no activity
        if close > upper_band and status[pair]['traded'] is None:
            pair1 = pair.replace("_", "")
            Quantity = int(trade_cap / close)
            res = place_order("sell", pair1, close, Quantity)
            print(f"{pair} Sell Trade at {close}  {dt.datetime.now().time()}")
            status[pair]['traded'] = "Bought"
            status[pair]['qty'] = Quantity

        # Buy Side current closing price is lower than the lower Bollinger Band indicate buying
        
        if close < lower_band and status[pair]['traded'] is None and close >= 70:
            pair2 = pair.replace("_", "")
            Quantity = int(trade_cap / close)
            res = place_order("buy", pair2, close, Quantity)
            print(f"{pair} Buy Trade at {close}  {dt.datetime.now().time()}")
            status[pair]['traded'] = "Sold"
            status[pair]['qty'] = Quantity


        # Buy Exit based on profit target 3.5 %
        if status[pair]['traded'] == "Bought" and close >= target_price:
            pair2 = pair.replace("_", "")
            qty1 = status[pair]['qty']
            res = place_order("sell", pair2, close, qty1)
            print(f"{pair} Buy Trade Exit at {close}  {dt.datetime.now().time()}")
            status[pair]['traded'] = None
            status[pair]['qty'] = None

        # Sell Exit executed previously 
        if status[pair]['traded'] == "Sold" and close > lower_band:
            pair2 = pair.replace("_", "")
            qty2 = status[pair]['qty']
            res = place_order("buy", pair2, close, qty2)
            print(f"{pair} Sell Trade Exit at {close}  {dt.datetime.now().time()}")
            status[pair]['traded'] = None
            status[pair]['qty'] = None


