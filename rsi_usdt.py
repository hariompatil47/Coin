import requests
import pandas as pd
import datetime as dt, time
import talib as ta
import hmac
import hashlib
import base64
import json

with open("cread.json","r") as file:
	cread = json.load(file)




# Enter your API Key and Secret here.
key = cread['api_key']
secret = cread['api_secret']

# python3
secret_bytes = bytes(secret, encoding='utf-8')

# Generating a timestamp.
timeStamp = int(round(time.time() * 1000))

#Download Symbol name And Convert
url = "https://api.coindcx.com/exchange/v1/markets_details"
response = requests.get(url)
data = response.json()
s = pd.DataFrame(data)
print(s)
# Download Symbol name And Convert
Currency = "USDT"

usdt_pair = []
for i in data:
    if i[-4:] == Currency:
        x = i[:-4] + "_" + i[-4:]
        usdt_pair.append(x)

# Data Downloader 
def data_downloader(name,interval):
    url = f"https://public.coindcx.com/market_data/candles?pair=B-{name}&interval={interval}&limit=20"
    response = requests.get(url)
    data = response.json()
    df = pd.DataFrame(data)
    df['date_time'] = df['timestamp'].apply(lambda x: time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(int(str(x)[:-3]))))
    df['date_time'] = pd.to_datetime(df['date_time'])
    df = df.sort_values(by = 'date_time')
    df = df.reset_index(drop =True)
    df = df[['date_time','open','high','low','close','volume']]
    df['rsi'] = ta.RSI(df['close'], timeperiod=14)
    # df['upperband'], df['middleband'], df['lowerband'] = ta.BBANDS(df.close, timeperiod=10, nbdevup=2, nbdevdn=2, matype=0)
    return df

# Order Function
def place_order(side,symbol,price,qty):
    body = {"side": side,"order_type": "limit_order", 
      "market": symbol,"price_per_unit":price, 
      "total_quantity": qty,"timestamp": timeStamp}
    json_body = json.dumps(body, separators = (',', ':'))
    signature = hmac.new(secret_bytes, json_body.encode(), hashlib.sha256).hexdigest()
    url = "https://api.coindcx.com/exchange/v1/orders/create"
    headers = {'Content-Type': 'application/json','X-AUTH-APIKEY': key,'X-AUTH-SIGNATURE': signature}
    response = requests.post(url, data = json_body, headers = headers)
    data = response.json()
    return data

trade_cap = 120

status = {x : {"traded":None,'qty':None} for x in usdt_pair}

# Scan Pair Accoring Rsi > 80 and Rsi < 20
while True:
    for pair in usdt_pair:
        df = data_downloader(pair,"1h")
        rsi  = df.iloc[-1]['rsi'] # Rsi Value Of Last Candle
        close = df.iloc[-1]['close'] # Close Value Of Last Candle
        # Sell Side
        if rsi > 80 and status[pair]['traded'] == None:
            pair1 = pair.replace("_","")
            Quantity = int(trade_cap/close)
            res = place_order("sell",pair1,close,Quantity)
            print(f"{pair} Sell Trade at {close}  {dt.datetime.now().time()}")
            status[pair]['traded'] = "Bought"
            status[pair]['qty'] = Quantity

        # Buy Side
        if rsi < 20 and status[pair]['traded'] == None:
            pair2 = pair.replace("_","")
            Quantity = int(trade_cap/close)
            res = place_order("buy",pair2,close,Quantity)
            print(f"{pair} Buy Trade at {close}  {dt.datetime.now().time()}")
            status[pair]['traded'] = "Sold"
            status[pair]['qty'] = Quantity

        # Buy Exit
        if status[pair]['traded'] == "Bought" and rsi > 80:
            pair2 = pair.replace("_","")
            qty1 = status[pair]['qty']
            res = place_order("sell",pair2,close,qty1)
            print(f"{pair} Buy Trade Exit at {close}  {dt.datetime.now().time()}")
            status[pair]['traded'] = None
            status[pair]['qty'] = None

        # Sell Exit
        if status[pair]['traded'] == "Sold" and rsi < 20:
            pair2 = pair.replace("_","")
            qty2 = status[pair]['qty']
            res = place_order("sell",pair2,close,qty2)
            print(f"{pair} Sell Trade Exit at {close}  {dt.datetime.now().time()}")
            status[pair]['traded'] = None
            status[pair]['qty'] = None
