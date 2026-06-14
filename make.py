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
Currency_INR = "INR"
Currency_USD = "USDT"
inr_pairs = [i['symbol'] for i in data if i['quote_currency_short_name'] == Currency_INR]
usd_pairs = [i['symbol'] for i in data if i['quote_currency_short_name'] == Currency_USD]

# Get order book data
def get_order_book(symbol):
    url = f"https://api.coindcx.com/exchange/v1/orderbook?pair={symbol}"
    response = requests.get(url)
    data = response.json()
    return data

# Place order function
def place_order(side, symbol, price, qty):
    timeStamp = int(round(time.time() * 1000))
    
    body = {
        "side": side,
        "order_type": "limit_order",
        "market": symbol,
        "price_per_unit": float(price),
        "total_quantity": int(qty),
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
status = {x: {"traded": None, 'qty': None} for x in inr_pairs}

# Scan pairs according to the order book data
while True:
    for pair in inr_pairs:
        # Get corresponding USD pair
        base_currency = pair.split('_')[0]
        usd_pair = f"{base_currency}_{Currency_USD}"
        
        if usd_pair in usd_pairs:
            # Get order book data for both INR and USD pairs
            order_book_inr = get_order_book(pair)
            order_book_usd = get_order_book(usd_pair)
            
            # Extract best bid and ask prices
            best_bid_inr = float(order_book_inr['bids'][0]['price'])
            best_ask_inr = float(order_book_inr['asks'][0]['price'])
            best_bid_usd = float(order_book_usd['bids'][0]['price'])
            best_ask_usd = float(order_book_usd['asks'][0]['price'])
            
            # Place buy order in INR if condition is met
            if status[pair]['traded'] is None:
                Quantity = int(trade_cap / best_ask_inr)
                res_buy_inr = place_order("buy", pair, best_ask_inr, Quantity)
                print(f"Buy Trade in {pair} at {best_ask_inr} INR  {dt.datetime.now().time()}")
                status[pair]['traded'] = "Bought"
                status[pair]['qty'] = Quantity
            
            # Place sell order in USD if condition is met
            if status[pair]['traded'] == "Bought" and status[pair]['qty'] is not None:
                qty = status[pair]['qty']
                res_sell_usd = place_order("sell", usd_pair, best_bid_usd, qty)
                print(f"Sell Trade in {usd_pair} at {best_bid_usd} USD  {dt.datetime.now().time()}")
                status[pair]['traded'] = None
                status[pair]['qty'] = None

        time.sleep(1)  # Sleep to avoid hitting API rate limits
