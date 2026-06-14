# Import required libraries
import requests
import pandas as pd
import datetime as dt, time
import talib as ta
import hmac
import hashlib
import json

# Load API credentials
with open("cread.json", "r") as file:
    cread = json.load(file)

key = cread['api_key']
secret = cread['api_secret']
secret_bytes = bytes(secret, encoding='utf-8')

# Trade configuration
trade_cap = 120  # INR per trade
Currency = "INR"
fee_margin = 0.998  # 0.2% trading fee margin

# Precision dictionary for coins
precision_dict = {
    "STX": 4,
    "UMA": 4,
    "METIS": 4,
    "ASR": 2,
    "MLN": 2,
    "CITY": 2,
    "PSG": 2,
    "EGLD": 4,
    # Add more coins and their precision here
}

# Timestamp function
def get_timestamp():
    return int(round(time.time() * 1000))

# Fetch available balance using correct CoinDCX endpoint
def get_balance(asset="INR"):
    try:
        timeStamp = get_timestamp()
        body = {"timestamp": timeStamp}
        json_body = json.dumps(body, separators=(',', ':'))
        signature = hmac.new(secret_bytes, json_body.encode(), hashlib.sha256).hexdigest()

        url = "https://api.coindcx.com/exchange/v1/users/balances"
        headers = {
            'Content-Type': 'application/json',
            'X-AUTH-APIKEY': key,
            'X-AUTH-SIGNATURE': signature
        }

        response = requests.post(url, data=json_body, headers=headers, timeout=10)
        response.raise_for_status()
        data = response.json()

        for d in data:
            if d['currency'] == asset:
                available = float(d['balance']) - float(d['locked_balance'])
                return max(0.0, available)
        return 0.0
    except Exception as e:
        print("Error fetching balance:", e)
        return 0.0

# Download market symbols
try:
    url = "https://api.coindcx.com/exchange/v1/markets"
    response = requests.get(url, timeout=10)
    response.raise_for_status()
    data = response.json()
except requests.exceptions.RequestException as e:
    print("Error fetching markets:", e)
    data = []

# Prepare INR pairs
inr_pair = [i[:-3] + "_" + i[-3:] for i in data if i[-3:] == Currency]
status = {x: {"traded": None, 'qty': None} for x in inr_pair}

# Data Downloader with RSI calculation
def data_downloader(name, interval):
    try:
        url = f"https://public.coindcx.com/market_data/candles?pair=I-{name}&interval={interval}&limit=20"
        response = requests.get(url, timeout=10)
        response.raise_for_status()
        data = response.json()
        df = pd.DataFrame(data)
        df['date_time'] = df['time'].apply(lambda x: time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(int(str(x)[:-3]))))
        df['date_time'] = pd.to_datetime(df['date_time'])
        df = df.sort_values(by='date_time').reset_index(drop=True)
        df = df[['date_time','open','high','low','close','volume']]
        df['rsi'] = ta.RSI(df['close'], timeperiod=14)
        return df
    except requests.exceptions.RequestException as e:
        print(f"Error fetching data for {name}: {e}")
        return pd.DataFrame()
    except ValueError as e:
        print(f"JSON decoding error for {name}: {e}")
        return pd.DataFrame()

# Place order function with precision handling
def place_order(side, symbol, price, qty):
    try:
        coin = symbol.replace("INR", "")
        # Round quantity based on coin precision
        if coin in precision_dict:
            qty = round(qty, precision_dict[coin])
        else:
            qty = round(qty, 2)  # default 2 decimals
        price = float(price)
        qty = float(qty)

        body = {
            "side": side,
            "order_type": "limit_order",
            "market": symbol,
            "price_per_unit": price,
            "total_quantity": qty,
            "timestamp": get_timestamp()
        }

        json_body = json.dumps(body, separators=(',', ':'))
        signature = hmac.new(secret_bytes, json_body.encode(), hashlib.sha256).hexdigest()
        url = "https://api.coindcx.com/exchange/v1/orders/create"
        headers = {
            'Content-Type': 'application/json',
            'X-AUTH-APIKEY': key,
            'X-AUTH-SIGNATURE': signature
        }

        response = requests.post(url, data=json_body, headers=headers, timeout=10)
        response.raise_for_status()
        data = response.json()
        print("Order Response:", data)
        return data

    except requests.exceptions.HTTPError:
        print(f"HTTP error placing {side} order for {symbol}: {response.text}")
        return None
    except Exception as e:
        print(f"Error placing {side} order for {symbol}: {e}")
        return None

# Main trading loop
while True:
    for pair in inr_pair:
        df = data_downloader(pair, "15m")
        if df.empty:
            continue

        rsi = df.iloc[-1]['rsi']
        close = df.iloc[-1]['close']

        # Skip coins with price < 50
        if close < 50:
            continue

        coin = pair.replace("_", "")

        # BUY condition
        if rsi < 20 and status[pair]['traded'] is None:
            available_inr = get_balance("INR")
            qty = round((trade_cap / close) * fee_margin, 6)

            cost = qty * close
            if cost > available_inr:
                print(f"Not enough INR to buy {pair} at {close}, Available: {available_inr}")
                continue

            place_order("buy", coin, close, qty)
            print(f"{pair} Buy Trade at {close}  {dt.datetime.now().time()}")
            status[pair]['traded'] = "Bought"
            status[pair]['qty'] = qty

        # SELL condition
        if rsi > 80 and status[pair]['traded'] is None:
            available_coin = get_balance(coin)
            qty = round((trade_cap / close) * fee_margin, 6)

            if qty > available_coin:
                print(f"Not enough {coin} to sell {pair} at {close}, Available: {available_coin}")
                continue

            place_order("sell", coin, close, qty)
            print(f"{pair} Sell Trade at {close}  {dt.datetime.now().time()}")
            status[pair]['traded'] = "Sold"
            status[pair]['qty'] = qty

        # Exit BUY trade (sell when RSI > 80)
        if status[pair]['traded'] == "Bought" and rsi > 80:
            qty1 = status[pair]['qty']
            available_coin = get_balance(coin)
            if qty1 > available_coin:
                qty1 = available_coin
            if qty1 > 0:
                place_order("sell", coin, close, qty1)
                print(f"{pair} Buy Trade Exit at {close}  {dt.datetime.now().time()}")
            status[pair]['traded'] = None
            status[pair]['qty'] = None

        # Exit SELL trade (buy when RSI < 20)
        if status[pair]['traded'] == "Sold" and rsi < 20:
            qty2 = status[pair]['qty']
            available_inr = get_balance("INR")
            cost = qty2 * close
            if cost > available_inr:
                qty2 = round(available_inr / close * fee_margin, 6)
            if qty2 > 0:
                place_order("buy", coin, close, qty2)
                print(f"{pair} Sell Trade Exit at {close}  {dt.datetime.now().time()}")
            status[pair]['traded'] = None
            status[pair]['qty'] = None

    # Sleep 60 seconds to avoid API rate limits
    time.sleep(60)










