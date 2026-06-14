import requests
import json
import time
import hmac
import hashlib
from datetime import datetime

# Load credentials
with open("cread.json", "r") as file:
    cread = json.load(file)

api_key = cread['api_key']
api_secret = cread['api_secret']
secret_bytes = bytes(api_secret, encoding='utf-8')

# Configuration
MIN_PROFIT_PERCENT = 0.2  # Minimum 0.2% profit after fees (LOWERED - was 0.5%)
TRADE_AMOUNT_USDT = 3  # Amount per arbitrage cycle (CHANGE THIS: 3-4 for small wallet)
FEE_PERCENT = 0.1  # CoinDCX maker/taker fee (0.1%)
MAX_SLIPPAGE = 0.3  # Maximum 0.3% slippage tolerance
ENABLE_LIVE_TRADING = True  # SET TO False TO DISABLE TRADING
MAX_TRADES_PER_SESSION = 5  # Safety limit
ORDER_TIMEOUT = 30  # Seconds to wait for order completion

# API endpoints
COINDCX_API = "https://api.coindcx.com"
PUBLIC_API = "https://public.coindcx.com"

# Global counters
trades_executed = 0
total_profit = 0.0

def get_signature(secret_key, message):
    """Generate HMAC signature"""
    signature = hmac.new(
        secret_key,
        message.encode(),
        hashlib.sha256
    ).hexdigest()
    return signature

def get_markets():
    """Get all active markets from CoinDCX"""
    try:
        url = f"{COINDCX_API}/exchange/v1/markets"
        response = requests.get(url, timeout=10)
        markets = response.json()
        
        # Filter for USDT pairs only
        usdt_markets = [m for m in markets if m.endswith('USDT')]
        print(f"Found {len(usdt_markets)} USDT markets")
        return usdt_markets
    except Exception as e:
        print(f"Error fetching markets: {e}")
        return []

def get_ticker_data():
    """Get current ticker data for all pairs"""
    try:
        url = f"{COINDCX_API}/exchange/ticker"
        response = requests.get(url, timeout=10)
        data = response.json()
        
        # Convert to dictionary for easy lookup
        ticker_dict = {}
        for ticker in data:
            market = ticker['market']
            try:
                bid = float(ticker.get('bid', 0)) if ticker.get('bid') != '' else 0
                ask = float(ticker.get('ask', 0)) if ticker.get('ask') != '' else 0
                last = float(ticker.get('last_price', 0)) if ticker.get('last_price') != '' else 0
                
                ticker_dict[market] = {
                    'bid': bid,
                    'ask': ask,
                    'last_price': last
                }
            except (ValueError, TypeError):
                # Skip pairs with invalid data
                continue
        return ticker_dict
    except Exception as e:
        print(f"Error fetching ticker: {e}")
        return {}

def find_triangular_pairs(markets):
    """Find all valid triangular arbitrage opportunities"""
    triangular_pairs = []
    
    # Extract base currencies
    bases = set()
    for market in markets:
        base = market.replace('USDT', '')
        bases.add(base)
    
    print(f"Found {len(bases)} base currencies")
    
    # Find triangular combinations
    for base1 in bases:
        pair_a = f"{base1}USDT"
        if pair_a not in markets:
            continue
            
        for base2 in bases:
            if base1 == base2:
                continue
                
            pair_b = f"{base2}USDT"
            pair_c = f"{base1}{base2}"
            pair_c_alt = f"{base2}{base1}"
            
            # Check if all required pairs exist
            if pair_b in markets:
                if pair_c in markets:
                    triangular_pairs.append({
                        'pair_a': pair_a,
                        'pair_b': pair_b,
                        'pair_c': pair_c,
                        'direction': 'forward'
                    })
                elif pair_c_alt in markets:
                    triangular_pairs.append({
                        'pair_a': pair_a,
                        'pair_b': pair_b,
                        'pair_c': pair_c_alt,
                        'direction': 'reverse'
                    })
    
    print(f"Found {len(triangular_pairs)} triangular opportunities")
    return triangular_pairs

def calculate_arbitrage_profit(triangle, ticker_data, start_amount):
    """
    Calculate potential profit for a triangular arbitrage
    Returns: (profit_percent, profit_amount, path_description)
    """
    pair_a = triangle['pair_a']
    pair_b = triangle['pair_b']
    pair_c = triangle['pair_c']
    
    # Check if all pairs have valid data
    if pair_a not in ticker_data or pair_b not in ticker_data or pair_c not in ticker_data:
        return 0, 0, ""
    
    try:
        # Step 1: USDT -> Base1
        price_a = ticker_data[pair_a]['ask']  # We buy, so use ask
        if price_a == 0:
            return 0, 0, ""
        
        amount_base1 = (start_amount / price_a) * (1 - FEE_PERCENT/100)
        
        # Step 2: Base1 -> Base2
        if triangle['direction'] == 'forward':
            # Base1/Base2 pair (e.g., BTC/ETH)
            price_c = ticker_data[pair_c]['ask']
            if price_c == 0:
                return 0, 0, ""
            amount_base2 = (amount_base1 / price_c) * (1 - FEE_PERCENT/100)
        else:
            # Base2/Base1 pair (e.g., ETH/BTC)
            price_c = ticker_data[pair_c]['bid']
            if price_c == 0:
                return 0, 0, ""
            amount_base2 = (amount_base1 * price_c) * (1 - FEE_PERCENT/100)
        
        # Step 3: Base2 -> USDT
        price_b = ticker_data[pair_b]['bid']  # We sell, so use bid
        if price_b == 0:
            return 0, 0, ""
        
        final_usdt = (amount_base2 * price_b) * (1 - FEE_PERCENT/100)
        
        # Calculate profit
        profit_amount = final_usdt - start_amount
        profit_percent = (profit_amount / start_amount) * 100
        
        path = f"{pair_a} -> {pair_c} -> {pair_b}"
        
        return profit_percent, profit_amount, path
        
    except Exception as e:
        return 0, 0, ""

def get_balance():
    """Get USDT balance"""
    try:
        timeStamp = int(round(time.time() * 1000))
        body = {"timestamp": timeStamp}
        json_body = json.dumps(body, separators=(',', ':'))
        signature = get_signature(secret_bytes, json_body)
        
        url = f"{COINDCX_API}/exchange/v1/users/balances"
        headers = {
            'Content-Type': 'application/json',
            'X-AUTH-APIKEY': api_key,
            'X-AUTH-SIGNATURE': signature
        }
        
        response = requests.post(url, data=json_body, headers=headers, timeout=10)
        balances = response.json()
        
        for bal in balances:
            if bal['currency'] == 'USDT':
                return float(bal['balance'])
        return 0.0
    except Exception as e:
        print(f"Error getting balance: {e}")
        return 0.0

def get_order_status(order_id):
    """Check order status"""
    try:
        timeStamp = int(round(time.time() * 1000))
        body = {
            "id": order_id,
            "timestamp": timeStamp
        }
        json_body = json.dumps(body, separators=(',', ':'))
        signature = get_signature(secret_bytes, json_body)
        
        url = f"{COINDCX_API}/exchange/v1/orders/status"
        headers = {
            'Content-Type': 'application/json',
            'X-AUTH-APIKEY': api_key,
            'X-AUTH-SIGNATURE': signature
        }
        
        response = requests.post(url, data=json_body, headers=headers, timeout=10)
        return response.json()
    except Exception as e:
        print(f"Error getting order status: {e}")
        return None

def wait_for_order_completion(order_id, max_wait=ORDER_TIMEOUT):
    """Wait for order to complete"""
    start_time = time.time()
    while time.time() - start_time < max_wait:
        status = get_order_status(order_id)
        if status and 'status' in status:
            if status['status'] == 'filled':
                return True, status
            elif status['status'] == 'cancelled' or status['status'] == 'rejected':
                return False, status
        time.sleep(1)
    return False, None

def execute_trade(side, market, quantity, price=None):
    """
    Execute a trade on CoinDCX
    side: 'buy' or 'sell'
    market: trading pair (e.g., 'BTCUSDT')
    quantity: amount to trade
    price: limit price (None for market order)
    """
    try:
        timeStamp = int(round(time.time() * 1000))
        
        order_type = "market_order" if price is None else "limit_order"
        
        body = {
            "side": side,
            "order_type": order_type,
            "market": market,
            "total_quantity": quantity,
            "timestamp": timeStamp
        }
        
        if price is not None:
            body["price_per_unit"] = price
        
        json_body = json.dumps(body, separators=(',', ':'))
        signature = get_signature(secret_bytes, json_body)
        
        url = f"{COINDCX_API}/exchange/v1/orders/create"
        headers = {
            'Content-Type': 'application/json',
            'X-AUTH-APIKEY': api_key,
            'X-AUTH-SIGNATURE': signature
        }
        
        response = requests.post(url, data=json_body, headers=headers, timeout=10)
        result = response.json()
        
        if 'id' in result:
            print(f"  ✓ {side.upper()} order placed: {market} - Qty: {quantity}")
            return result
        else:
            print(f"  ✗ Order failed: {result}")
            return None
            
    except Exception as e:
        print(f"  ✗ Error executing trade: {e}")
        return None

def execute_arbitrage(triangle, ticker_data):
    """
    Execute the complete triangular arbitrage sequence
    Returns: (success, profit_amount)
    """
    global trades_executed, total_profit
    
    print("\n" + "="*60)
    print("EXECUTING ARBITRAGE")
    print("="*60)
    
    pair_a = triangle['pair_a']
    pair_b = triangle['pair_b']
    pair_c = triangle['pair_c']
    direction = triangle['direction']
    
    # Extract base currencies
    base1 = pair_a.replace('USDT', '')
    base2 = pair_b.replace('USDT', '')
    
    print(f"Path: {pair_a} -> {pair_c} -> {pair_b}")
    print(f"Direction: {direction}")
    
    initial_balance = get_balance()
    print(f"Starting USDT: {initial_balance:.2f}")
    
    # STEP 1: Buy Base1 with USDT
    print(f"\nStep 1: Buy {base1} with USDT")
    price_a = ticker_data[pair_a]['ask']
    quantity_base1 = TRADE_AMOUNT_USDT / price_a
    
    order1 = execute_trade('buy', pair_a, quantity_base1)
    if not order1 or 'id' not in order1:
        print("✗ Step 1 failed - Aborting")
        return False, 0
    
    # Wait for order completion
    success1, status1 = wait_for_order_completion(order1['id'])
    if not success1:
        print("✗ Step 1 order not filled - Aborting")
        return False, 0
    
    actual_base1 = quantity_base1 * (1 - FEE_PERCENT/100)
    print(f"  Acquired: {actual_base1:.8f} {base1}")
    
    time.sleep(1)  # Brief pause between trades
    
    # STEP 2: Trade Base1 for Base2
    print(f"\nStep 2: Trade {base1} for {base2}")
    
    if direction == 'forward':
        # Selling base1 to get base2
        quantity_base2_expected = actual_base1 / ticker_data[pair_c]['ask']
        order2 = execute_trade('buy', pair_c, actual_base1)
    else:
        # Buying base2 with base1
        quantity_base2_expected = actual_base1 * ticker_data[pair_c]['bid']
        order2 = execute_trade('sell', pair_c, actual_base1)
    
    if not order2 or 'id' not in order2:
        print("✗ Step 2 failed - YOU NOW HOLD BASE1!")
        print(f"  Manual action needed: Sell {actual_base1:.8f} {base1}")
        return False, 0
    
    success2, status2 = wait_for_order_completion(order2['id'])
    if not success2:
        print("✗ Step 2 order not filled - YOU NOW HOLD BASE1!")
        return False, 0
    
    actual_base2 = quantity_base2_expected * (1 - FEE_PERCENT/100)
    print(f"  Acquired: {actual_base2:.8f} {base2}")
    
    time.sleep(1)
    
    # STEP 3: Sell Base2 for USDT
    print(f"\nStep 3: Sell {base2} for USDT")
    
    order3 = execute_trade('sell', pair_b, actual_base2)
    if not order3 or 'id' not in order3:
        print("✗ Step 3 failed - YOU NOW HOLD BASE2!")
        print(f"  Manual action needed: Sell {actual_base2:.8f} {base2}")
        return False, 0
    
    success3, status3 = wait_for_order_completion(order3['id'])
    if not success3:
        print("✗ Step 3 order not filled - YOU NOW HOLD BASE2!")
        return False, 0
    
    # Calculate final results
    time.sleep(2)
    final_balance = get_balance()
    actual_profit = final_balance - initial_balance
    
    print("\n" + "="*60)
    print("ARBITRAGE COMPLETE")
    print("="*60)
    print(f"Initial USDT: {initial_balance:.4f}")
    print(f"Final USDT:   {final_balance:.4f}")
    print(f"Profit:       {actual_profit:.4f} USDT ({(actual_profit/TRADE_AMOUNT_USDT)*100:.2f}%)")
    print("="*60 + "\n")
    
    trades_executed += 1
    total_profit += actual_profit
    
    return True, actual_profit

def main():
    """Main arbitrage loop"""
    global trades_executed, total_profit
    
    print("\n" + "="*60)
    print("CoinDCX Triangular Arbitrage Bot - LIVE TRADING MODE")
    print("="*60)
    print(f"⚠ WARNING: LIVE TRADING ENABLED!")
    print(f"Minimum Profit Target: {MIN_PROFIT_PERCENT}%")
    print(f"Trading Amount: {TRADE_AMOUNT_USDT} USDT")
    print(f"Fee per trade: {FEE_PERCENT}%")
    print(f"Max Slippage: {MAX_SLIPPAGE}%")
    print(f"Max Trades Per Session: {MAX_TRADES_PER_SESSION}")
    print("="*60 + "\n")
    
    # Get initial balance
    balance = get_balance()
    print(f"Current USDT Balance: {balance:.2f}")
    
    if balance < TRADE_AMOUNT_USDT:
        print(f"\n⚠ Insufficient balance! Need at least {TRADE_AMOUNT_USDT} USDT")
        return
    
    if not ENABLE_LIVE_TRADING:
        print("\n⚠ Live trading is DISABLED. Set ENABLE_LIVE_TRADING = True to enable.")
        print("Running in monitoring mode only...\n")
    else:
        print("\n🔴 LIVE TRADING ACTIVE - Real money will be used!")
        print("Press Ctrl+C to stop\n")
        time.sleep(3)
    
    # Get markets
    markets = get_markets()
    if not markets:
        print("Failed to fetch markets")
        return
    
    # Find triangular pairs
    triangular_pairs = find_triangular_pairs(markets)
    
    print(f"\nMonitoring {len(triangular_pairs)} triangular opportunities...")
    print("Press Ctrl+C to stop\n")
    
    iteration = 0
    opportunities_found = 0
    
    try:
        while True:
            # Check if max trades reached
            if trades_executed >= MAX_TRADES_PER_SESSION:
                print(f"\n✓ Max trades ({MAX_TRADES_PER_SESSION}) reached. Stopping for safety.")
                break
            
            iteration += 1
            
            # Get current ticker data
            ticker_data = get_ticker_data()
            
            if not ticker_data:
                print("Failed to fetch ticker data, retrying...")
                time.sleep(5)
                continue
            
            best_profit = 0
            best_opportunity = None
            
            # Scan all triangular pairs
            for triangle in triangular_pairs:
                profit_pct, profit_amt, path = calculate_arbitrage_profit(
                    triangle, 
                    ticker_data, 
                    TRADE_AMOUNT_USDT
                )
                
                if profit_pct > best_profit:
                    best_profit = profit_pct
                    best_opportunity = {
                        'triangle': triangle,
                        'profit_pct': profit_pct,
                        'profit_amt': profit_amt,
                        'path': path
                    }
            
            # Display best opportunity
            timestamp = datetime.now().strftime("%H:%M:%S")
            
            if best_opportunity and best_profit > 0:
                # Show any positive profit, not just above threshold
                status = "✓ PROFITABLE!" if best_profit >= MIN_PROFIT_PERCENT else ""
                print(f"[{timestamp}] Iter {iteration} | Best: {best_profit:.4f}% | Trades: {trades_executed}/{MAX_TRADES_PER_SESSION} {status}")
                
                if best_profit >= MIN_PROFIT_PERCENT:
                    print(f"   Path: {best_opportunity['path']}")
                    print(f"   Expected Profit: {best_opportunity['profit_amt']:.4f} USDT ({best_profit:.4f}%)")
                    
                    if ENABLE_LIVE_TRADING:
                        # Execute the arbitrage
                        success, actual_profit = execute_arbitrage(
                            best_opportunity['triangle'], 
                            ticker_data
                        )
                        
                        if success:
                            print(f"✓ Trade successful! Actual profit: {actual_profit:.4f} USDT")
                        else:
                            print("✗ Trade failed or incomplete")
                        
                        # Pause after execution
                        time.sleep(5)
                    else:
                        print("   [SIMULATION MODE - No trade executed]")
                elif best_profit > 0:
                    # Show promising opportunities even if below threshold
                    print(f"   Path: {best_opportunity['path']} (below {MIN_PROFIT_PERCENT}% threshold)")
            else:
                print(f"[{timestamp}] Iter {iteration} | Best: {best_profit:.4f}% | Trades: {trades_executed}/{MAX_TRADES_PER_SESSION}")
            
            # Sleep between iterations
            time.sleep(2)
            
    except KeyboardInterrupt:
        print("\n\n" + "="*60)
        print("Bot stopped by user")
        print("="*60)
        print(f"Total iterations: {iteration}")
        print(f"Profitable opportunities found: {opportunities_found}")
        print(f"Trades executed: {trades_executed}")
        print(f"Total profit: {total_profit:.4f} USDT")
        print("="*60)
    
    except Exception as e:
        print(f"\n✗ Fatal error: {e}")
        print("Bot stopped")

if __name__ == "__main__":
    # Final safety check
    print("\n⚠️  WARNING: This bot will trade with REAL MONEY")
    print("Make sure you understand the risks before proceeding.")
    print("\nStarting in 5 seconds...")
    time.sleep(5)
    main()