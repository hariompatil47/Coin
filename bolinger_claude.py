import requests
import pandas as pd
import datetime as dt
import time
import talib as ta
import hmac
import hashlib
import json
import os
from pathlib import Path


# Load credentials
with open("cread.json", "r") as file:
    cread = json.load(file)

# API credentials
key = cread['api_key']
secret = cread['api_secret']
secret_bytes = bytes(secret, encoding='utf-8')

# Trading parameters
BASE_CURRENCY = "USDT"  # Changed from INR to USDT
TRADE_CAP = 1.0  # Changed to 1 USDT per trade
STOP_LOSS_PERCENT = 2.0  # 2% stop loss
MIN_VOLUME_MULTIPLIER = 1.5  # Volume should be 1.5x average
CANDLE_INTERVAL = "15m"  # Changed from 5m to 15m
CANDLE_LIMIT = 50
MAX_POSITIONS = 3  # Maximum concurrent positions
MIN_BALANCE_RESERVE = 2.0  # Keep at least 2 USDT as reserve
USE_MARKET_ORDERS_ENTRY = True  # Use market orders for ENTRY
USE_MARKET_ORDERS_EXIT = True   # ALWAYS use market orders for EXIT

# Logging setup
LOG_FILE = "trading_log.json"
POSITIONS_FILE = "positions.json"


def load_positions():
    """Load active positions from file"""
    if os.path.exists(POSITIONS_FILE):
        try:
            with open(POSITIONS_FILE, 'r') as f:
                return json.load(f)
        except:
            return {}
    return {}


def save_positions(positions):
    """Save positions to file"""
    with open(POSITIONS_FILE, 'w') as f:
        json.dump(positions, f, indent=2)


def log_trade(trade_data):
    """Log trade data to JSON file"""
    trade_data['timestamp'] = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    # Load existing logs
    if os.path.exists(LOG_FILE):
        try:
            with open(LOG_FILE, 'r') as f:
                trade_history = json.load(f)
        except:
            trade_history = []
    else:
        trade_history = []
    
    trade_history.append(trade_data)
    
    # Save to file
    with open(LOG_FILE, 'w') as f:
        json.dump(trade_history, f, indent=2)
    
    # Print to console
    print(f"\n{'='*60}")
    print(json.dumps(trade_data, indent=2))
    print(f"{'='*60}\n")


def get_trading_pairs():
    """Fetch all USDT trading pairs from CoinDCX"""
    try:
        url = "https://api.coindcx.com/exchange/v1/markets"
        response = requests.get(url, timeout=10)
        data = response.json()
        
        usdt_pairs = []
        for market in data:
            # Look for pairs ending with USDT
            if market.endswith("USDT"):
                # Format: BTC_USDT
                base = market[:-4]  # Remove USDT
                pair = f"{base}_USDT"
                usdt_pairs.append(pair)
        
        print(f"\nFound {len(usdt_pairs)} USDT trading pairs")
        return usdt_pairs
        
    except Exception as e:
        log_trade({
            "type": "error",
            "message": f"Failed to fetch USDT pairs: {str(e)}"
        })
        return []


def data_downloader(name, interval, limit=50):
    """Download market data and calculate indicators"""
    try:
        # CoinDCX API format: I-BTC_USDT for spot pairs
        url = f"https://public.coindcx.com/market_data/candles?pair=B-{name}&interval={interval}&limit={limit}"
        response = requests.get(url, timeout=10)
        data = response.json()
        
        if not data or len(data) < 20:
            return None
        
        df = pd.DataFrame(data)
        df['date_time'] = df['time'].apply(
            lambda x: time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(int(str(x)[:-3])))
        )
        df['date_time'] = pd.to_datetime(df['date_time'])
        df = df.sort_values(by='date_time')
        df = df.reset_index(drop=True)
        df = df[['date_time', 'open', 'high', 'low', 'close', 'volume']]
        
        # Convert to float
        df[['open', 'high', 'low', 'close', 'volume']] = df[['open', 'high', 'low', 'close', 'volume']].astype(float)
        
        # Calculate Bollinger Bands
        df['upperband'], df['middleband'], df['lowerband'] = ta.BBANDS(
            df.close, timeperiod=20, nbdevup=2, nbdevdn=2, matype=0
        )
        
        # Calculate average volume
        df['avg_volume'] = df['volume'].rolling(window=20).mean()
        
        return df
        
    except Exception as e:
        return None


def get_active_orders():
    """Get all active (pending) orders"""
    try:
        timeStamp = int(round(time.time() * 1000))
        body = {"timestamp": timeStamp}
        json_body = json.dumps(body, separators=(',', ':'))
        signature = hmac.new(secret_bytes, json_body.encode(), hashlib.sha256).hexdigest()
        
        url = "https://api.coindcx.com/exchange/v1/orders/active_orders"
        headers = {
            'Content-Type': 'application/json',
            'X-AUTH-APIKEY': key,
            'X-AUTH-SIGNATURE': signature
        }
        
        response = requests.post(url, data=json_body, headers=headers, timeout=10)
        data = response.json()
        
        if isinstance(data, dict) and 'orders' in data:
            return data['orders']
        return []
        
    except Exception as e:
        return []


def get_available_balance():
    """Get available USDT balance"""
    try:
        timeStamp = int(round(time.time() * 1000))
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
        data = response.json()
        
        if isinstance(data, list):
            for balance in data:
                if balance['currency'] == 'USDT':
                    return float(balance['balance'])
        return 0.0
        
    except Exception as e:
        log_trade({
            "type": "error",
            "message": f"Failed to get balance: {str(e)}"
        })
        return 0.0


# Track pairs that don't support market orders
market_order_blacklist = set()


def place_order(side, symbol, price, qty, order_type="market_order"):
    """Place order on CoinDCX with validation and automatic fallback"""
    try:
        # For USDT pairs, quantity needs proper decimal handling
        # Convert qty to appropriate precision based on price
        if price > 100:
            qty = round(qty, 4)  # High price coins need more decimal places
        elif price > 1:
            qty = round(qty, 3)
        else:
            qty = round(qty, 2)
        
        if qty <= 0:
            log_trade({
                "type": "error",
                "pair": symbol,
                "message": "Invalid quantity (must be > 0)",
                "quantity": qty
            })
            return None
        
        # Validate price
        price = float(price)
        if price <= 0:
            log_trade({
                "type": "error",
                "pair": symbol,
                "message": "Invalid price (must be > 0)",
                "price": price
            })
            return None
        
        # Check if this pair is blacklisted for market orders
        if symbol in market_order_blacklist and order_type == "market_order":
            print(f"   Note: {symbol} doesn't support market orders, using limit order")
            order_type = "limit_order"
        
        # Generate timestamp
        timeStamp = int(round(time.time() * 1000))
        
        # Build order body
        body = {
            "side": side,
            "order_type": order_type,
            "market": symbol,
            "total_quantity": qty,
            "timestamp": timeStamp
        }
        
        # Only add price for limit orders
        if order_type == "limit_order":
            body["price_per_unit"] = price
        
        json_body = json.dumps(body, separators=(',', ':'))
        signature = hmac.new(secret_bytes, json_body.encode(), hashlib.sha256).hexdigest()
        
        url = "https://api.coindcx.com/exchange/v1/orders/create"
        headers = {
            'Content-Type': 'application/json',
            'X-AUTH-APIKEY': key,
            'X-AUTH-SIGNATURE': signature
        }
        
        response = requests.post(url, data=json_body, headers=headers, timeout=10)
        data = response.json()
        
        # Check for errors
        if 'code' in data and data.get('status') == 'error':
            # If market order not allowed, retry with limit order
            if data.get('message') == "Order type not allowed" and order_type == "market_order":
                print(f"   Market order rejected for {symbol}, retrying with limit order...")
                market_order_blacklist.add(symbol)
                
                log_trade({
                    "type": "warning",
                    "message": f"Market order not supported for {symbol}, using limit order fallback",
                    "pair": symbol
                })
                
                return place_order(side, symbol, price, qty, "limit_order")
            
            log_trade({
                "type": "order_failed",
                "pair": symbol,
                "side": side,
                "order_type": order_type,
                "error_code": data.get('code'),
                "error_message": data.get('message'),
                "price": price,
                "quantity": qty
            })
            return None
        
        # Log successful order response
        if 'id' in data:
            log_trade({
                "type": "order_success",
                "pair": symbol,
                "side": side,
                "order_type": order_type,
                "order_id": data.get('id'),
                "price": price,
                "quantity": qty
            })
        
        return data
        
    except Exception as e:
        log_trade({
            "type": "error",
            "pair": symbol,
            "side": side,
            "message": f"Order placement error: {str(e)}"
        })
        return None


def check_volume_condition(df):
    """Check if current volume is higher than average"""
    if len(df) < 20:
        return False
    
    current_volume = df.iloc[-1]['volume']
    avg_volume = df.iloc[-1]['avg_volume']
    
    if pd.isna(avg_volume) or avg_volume == 0:
        return False
    
    return current_volume >= (avg_volume * MIN_VOLUME_MULTIPLIER)


def calculate_stop_loss(entry_price):
    """Calculate stop loss price for LONG position"""
    return entry_price * (1 - STOP_LOSS_PERCENT / 100)


def main():
    """Main trading loop - LONG ONLY STRATEGY"""
    trading_pairs = get_trading_pairs()
    
    if not trading_pairs:
        print(f"ERROR: Could not fetch {BASE_CURRENCY} trading pairs. Exiting.")
        return
    
    # Check initial balance
    initial_balance = get_available_balance()
    if initial_balance < TRADE_CAP:
        print(f"\nERROR: Insufficient {BASE_CURRENCY} balance!")
        print(f"Current balance: {initial_balance} {BASE_CURRENCY}")
        print(f"Required: {TRADE_CAP} {BASE_CURRENCY} per trade")
        
        print("\nYou need USDT to trade:")
        print("1. Go to CoinDCX")
        print("2. Trade INR/USDT")
        print("3. Buy USDT with your INR")
        print("4. Then restart this bot")
        return
    
    # Load existing positions
    positions = load_positions()
    
    # Track pending orders to calculate locked funds
    pending_orders_value = 0
    
    log_trade({
        "type": "info",
        "message": "LONG ONLY Trading Bot Started",
        "base_currency": BASE_CURRENCY,
        "strategy": "Buy on Lower Band + Sell on Middle Band or Stop Loss",
        "pairs_count": len(trading_pairs),
        "trade_cap_per_position": TRADE_CAP,
        "stop_loss_percent": STOP_LOSS_PERCENT,
        "min_volume_multiplier": MIN_VOLUME_MULTIPLIER,
        "max_concurrent_positions": MAX_POSITIONS,
        "min_balance_reserve": MIN_BALANCE_RESERVE,
        "candle_interval": CANDLE_INTERVAL,
        "active_positions": len([p for p in positions.values() if p.get('position') == 'long']),
        "current_balance": initial_balance
    })
    
    iteration = 0
    last_balance_check = 0
    
    while True:
        try:
            iteration += 1
            
            # Check active orders and calculate locked funds every 5 iterations
            if iteration % 5 == 0 or iteration == 1:
                active_orders = get_active_orders()
                pending_buy_orders = [o for o in active_orders if o.get('side') == 'buy']
                pending_orders_value = sum([
                    float(o.get('price_per_unit', 0)) * float(o.get('unfilled_quantity', 0)) 
                    for o in pending_buy_orders
                ])
                
                # Log pending orders for debugging
                if len(pending_buy_orders) > 0 and iteration % 10 == 0:
                    print(f"\n--- Pending Buy Orders ---")
                    for po in pending_buy_orders:
                        print(f"   {po.get('market')} - ID: {po.get('id')} - Qty: {po.get('unfilled_quantity')}")
                
                last_balance_check = iteration
            
            # Get current balance
            current_balance = get_available_balance()
            active_pos = len([p for p in positions.values() if p.get('position') == 'long'])
            
            print(f"\n{'='*60}")
            print(f"Iteration {iteration} - {dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
            print(f"Balance: {current_balance:.4f} {BASE_CURRENCY} | Pending Orders: {len(pending_buy_orders)} ({pending_orders_value:.4f} {BASE_CURRENCY})")
            print(f"Active Positions: {active_pos}/{MAX_POSITIONS}")
            print(f"{'='*60}")
            
            for pair in trading_pairs:
                # Skip if already in position
                if pair not in positions:
                    positions[pair] = {
                        "position": None,
                        "qty": None,
                        "entry_price": None,
                        "stop_loss": None,
                        "entry_time": None
                    }
                
                df = data_downloader(pair, CANDLE_INTERVAL, CANDLE_LIMIT)
                
                if df is None or len(df) < 20:
                    continue
                
                close = df.iloc[-1]['close']
                upper_band = df.iloc[-1]['upperband']
                lower_band = df.iloc[-1]['lowerband']
                middle_band = df.iloc[-1]['middleband']
                volume_ok = check_volume_condition(df)
                
                pair_symbol = pair.replace("_", "")
                
                # Skip if bands are not calculated
                if pd.isna(upper_band) or pd.isna(lower_band) or pd.isna(middle_band):
                    continue
                
                # ===== BUY ENTRY SIGNAL =====
                if (positions[pair]['position'] is None and 
                    close < lower_band and 
                    volume_ok):
                    
                    # Check if we already have a pending order for this pair
                    has_pending_order = any(
                        order.get('market') == pair_symbol 
                        for order in pending_buy_orders
                    )
                    
                    if has_pending_order:
                        if iteration % 20 == 0:
                            print(f"   Skipping {pair} - Already has pending buy order")
                        continue
                    
                    # Check if we're at max positions
                    total_commitments = active_pos + len(pending_buy_orders)
                    if total_commitments >= MAX_POSITIONS:
                        continue
                    
                    # CHECK AVAILABLE BALANCE
                    required_amount = TRADE_CAP + MIN_BALANCE_RESERVE
                    
                    if current_balance < required_amount:
                        if iteration % 20 == 0:
                            log_trade({
                                "type": "warning",
                                "message": "Insufficient balance for new trade",
                                "available": current_balance,
                                "required": required_amount,
                                "pending_orders": len(pending_buy_orders),
                                "pair": pair
                            })
                        continue
                    
                    # Calculate quantity based on TRADE_CAP
                    quantity = TRADE_CAP / close
                    
                    # Apply proper rounding based on price
                    if close > 100:
                        quantity = round(quantity, 4)
                    elif close > 1:
                        quantity = round(quantity, 3)
                    else:
                        quantity = round(quantity, 2)
                    
                    if quantity > 0:
                        print(f"\nBUY SIGNAL: {pair}")
                        print(f"   Price: {close:.6f} {BASE_CURRENCY} | Lower Band: {lower_band:.6f}")
                        print(f"   Quantity: {quantity} | Investment: {close * quantity:.6f} {BASE_CURRENCY}")
                        print(f"   Available Balance: {current_balance:.6f} {BASE_CURRENCY}")
                        
                        order_type = "market_order" if USE_MARKET_ORDERS_ENTRY else "limit_order"
                        print(f"   Order Type: {order_type}")
                        res = place_order("buy", pair_symbol, close, quantity, order_type)
                        
                        if res and 'id' in res:
                            stop_loss_price = calculate_stop_loss(close)
                            
                            positions[pair] = {
                                "position": "long",
                                "qty": quantity,
                                "entry_price": float(close),
                                "stop_loss": float(stop_loss_price),
                                "entry_time": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                                "order_id": res.get('id'),
                                "order_filled": False
                            }
                            
                            save_positions(positions)
                            
                            # Update pending orders count
                            pending_buy_orders.append({
                                'id': res.get('id'),
                                'market': pair_symbol,
                                'side': 'buy'
                            })
                            
                            log_trade({
                                "type": "ENTRY",
                                "action": "BUY",
                                "pair": pair,
                                "price": float(close),
                                "quantity": quantity,
                                "investment": float(close * quantity),
                                "stop_loss": float(stop_loss_price),
                                "target": float(middle_band),
                                "upper_band": float(upper_band),
                                "lower_band": float(lower_band),
                                "middle_band": float(middle_band),
                                "volume_condition": "HIGH",
                                "order_id": res.get('id'),
                                "order_status": res.get('status'),
                                "full_response": res
                            })
                        else:
                            print(f"ERROR: BUY order failed for {pair}")
                
                # ===== SELL EXIT SIGNAL =====
                elif positions[pair]['position'] == 'long':
                    entry_price = positions[pair]['entry_price']
                    stop_loss = positions[pair]['stop_loss']
                    qty = positions[pair]['qty']
                    entry_time = positions[pair].get('entry_time', 'Unknown')
                    
                    exit_reason = None
                    
                    # Check profit target (middle band)
                    if close >= middle_band:
                        exit_reason = "TARGET_HIT (Middle Band)"
                    # Check stop loss
                    elif close <= stop_loss:
                        exit_reason = "STOP_LOSS"
                    
                    if exit_reason:
                        print(f"\nSELL SIGNAL: {pair}")
                        print(f"   Reason: {exit_reason}")
                        print(f"   Entry: {entry_price:.6f} | Exit: {close:.6f} {BASE_CURRENCY}")
                        
                        # CRITICAL: Always use market order for exits
                        order_type = "market_order" if USE_MARKET_ORDERS_EXIT else "limit_order"
                        print(f"   Order Type: {order_type} (EXIT - Priority Execution)")
                        res = place_order("sell", pair_symbol, close, qty, order_type)
                        
                        if res and 'id' in res:
                            profit = (close - entry_price) * qty
                            profit_percent = ((close - entry_price) / entry_price) * 100
                            
                            log_trade({
                                "type": "EXIT",
                                "action": "SELL",
                                "pair": pair,
                                "entry_price": float(entry_price),
                                "exit_price": float(close),
                                "quantity": qty,
                                "profit_usdt": float(profit),
                                "profit_percent": float(profit_percent),
                                "exit_reason": exit_reason,
                                "entry_time": entry_time,
                                "holding_duration": "Check timestamps",
                                "order_id": res.get('id'),
                                "order_status": res.get('status'),
                                "full_response": res
                            })
                            
                            # Reset position
                            positions[pair] = {
                                "position": None,
                                "qty": None,
                                "entry_price": None,
                                "stop_loss": None,
                                "entry_time": None
                            }
                            
                            save_positions(positions)
                            
                            print(f"   Profit: {profit:.6f} {BASE_CURRENCY} ({profit_percent:.2f}%)")
                        else:
                            print(f"ERROR: SELL order failed for {pair}")
            
            # Sleep before next iteration (15 min candles = check every 3 minutes)
            print(f"\nSleeping for 180 seconds (3 minutes)...")
            time.sleep(180)
            
        except KeyboardInterrupt:
            log_trade({
                "type": "info",
                "message": "Trading bot stopped by user",
                "final_positions": positions
            })
            print("\n\nBot stopped by user. Positions saved to positions.json")
            break
            
        except Exception as e:
            log_trade({
                "type": "error",
                "message": f"Main loop error: {str(e)})",
                "error_details": str(e)
            })
            print(f"\n❌ ERROR: {str(e)}")
            print("Waiting 30 seconds before retry...")
            time.sleep(30)


if __name__ == "__main__":
    # Set UTF-8 encoding for Windows console
    import sys
    if sys.platform == "win32":
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
    
    print("\n" + "="*60)
    print("CRYPTO TRADING BOT - LONG ONLY STRATEGY")
    print("="*60)
    print("\nWARNING: Trading with REAL MONEY")
    print(f"Base Currency: {BASE_CURRENCY}")
    print("Strategy: Buy when price crosses BELOW lower Bollinger Band")
    print("          Sell when price reaches MIDDLE band or STOP LOSS")
    print("\nSettings:")
    print(f"   Trade Capital: {TRADE_CAP} {BASE_CURRENCY} per position")
    print(f"   Stop Loss: {STOP_LOSS_PERCENT}%")
    print(f"   Volume Filter: {MIN_VOLUME_MULTIPLIER}x average")
    print(f"   Max Positions: {MAX_POSITIONS}")
    print(f"   Balance Reserve: {MIN_BALANCE_RESERVE} {BASE_CURRENCY}")
    print(f"   Candle Interval: {CANDLE_INTERVAL}")
    print(f"   Entry Orders: {'MARKET (Instant)' if USE_MARKET_ORDERS_ENTRY else 'LIMIT'}")
    print(f"   Exit Orders: {'MARKET (Guaranteed)' if USE_MARKET_ORDERS_EXIT else 'LIMIT'}")
    print("\n   ** EXIT ORDERS USE MARKET TYPE TO GUARANTEE SL/PROFIT EXECUTION **")
    print("\n   NOTE: Make sure you have USDT in your wallet!")
    print("   If you only have INR, convert it to USDT first on CoinDCX")
    print("\n" + "="*60)
    
    response = input("\nWARNING: Type 'START' to begin trading with real money: ")
    
    if response.upper() == "START":
        print("\nStarting bot...\n")
        main()
    else:
        print("\nBot not started. Exiting.")