# tradebot.py - VERSAO 24H RENDER WEB SERVICE (GRATIS)
import asyncio
import ccxt.async_support as ccxt
import os
import threading
from flask import Flask

# Flask pra manter o Render acordado
app = Flask(__name__)

EXCHANGES_CONFIG = {
    "binanceus": {"apiKey": os.getenv("BINANCEUS_KEY", ""), "secret": os.getenv("BINANCEUS_SECRET", "")},
    "gate": {"apiKey": os.getenv("GATE_KEY", ""), "secret": os.getenv("GATE_SECRET", "")},
    "coinbase": {"apiKey": os.getenv("COINBASE_KEY", ""), "secret": os.getenv("COINBASE_SECRET", "")},
    "kraken": {"apiKey": os.getenv("KRAKEN_KEY", ""), "secret": os.getenv("KRAKEN_SECRET", "")},
}

SYMBOLS = {
    "binanceus": "BTC/USDT",
    "gate": "BTC/USDT",
    "coinbase": "BTC/USD",
    "kraken": "BTC/USD",
}

LUCRO = 0.0
OPERACOES = 0
ULTIMO_PRECO = 0.0

@app.route('/')
def home():
    return f"""
    <h1>Bot Rodando 24h ✅</h1>
    <p><b>BTC:</b> ${ULTIMO_PRECO:.2f}</p>
    <p><b>Lucro:</b> ${LUCRO:.2f}</p>
    <p><b>Operacoes:</b> {OPERACOES}</p>
    <p>Atualize a pagina para ver o lucro ao vivo</p>
    """

def run_web():
    port = int(os.environ.get("PORT", 10000))
    app.run(host='0.0.0.0', port=port)

class GridStrategy:
    def __init__(self):
        self.orders = []
        self.lower = None
        self.upper = None
    def check(self, price):
        global LUCRO, OPERACOES
        if self.lower is None:
            self.lower = price * 0.98
            self.upper = price * 1.02
            print(f"GRID criado {self.lower:.2f} ate {self.upper:.2f}", flush=True)
        step = (self.upper - self.lower) / 10
        for i in range(10):
            lp = self.lower + (i * step)
            if abs(price - lp) < step * 0.1:
                if lp not in [o['price'] for o in self.orders]:
                    self.orders.append({'price': lp, 'target': lp * 1.005})
                    print(f"GRID COMPROU em {lp:.2f}", flush=True)
                    OPERACOES += 1
                    return
        for o in self.orders[:]:
            if price >= o['target']:
                lucro = (o['target'] - o['price']) / o['price'] * 10
                LUCRO += lucro
                print(f"GRID VENDEU em {price:.2f} | Lucro +${lucro:.2f} | Total ${LUCRO:.2f}", flush=True)
                OPERACOES += 1
                self.orders.remove(o)
                return

async def main():
    global ULTIMO_PRECO
    print("Bot 24h iniciado!", flush=True)
    exchanges = {}
    for name in EXCHANGES_CONFIG:
        try:
            cls = getattr(ccxt, name)
            exchanges[name] = cls({'enableRateLimit': True})
            print(f"[OK] {name}", flush=True)
        except Exception as e:
            print(f"[ERRO] {name}: {e}", flush=True)

    grid = GridStrategy()
    while True:
        prices = {}
        for name, ex in exchanges.items():
            try:
                t = await ex.fetch_ticker(SYMBOLS.get(name, "BTC/USDT"))
                prices[name] = t['last']
            except Exception as e:
                print(f"Erro {name}: {e}", flush=True)
        if prices:
            main_price = prices.get("binanceus", list(prices.values())[0])
            ULTIMO_PRECO = main_price
            print(f"BTC: {main_price:.2f} | {prices} | Lucro: ${LUCRO:.2f} | Ops: {OPERACOES}", flush=True)
            if len(prices) >= 2:
                cheap = min(prices, key=prices.get)
                exp = max(prices, key=prices.get)
                spread = (prices[exp] - prices[cheap]) / prices[cheap]
                if spread >= 0.008:
                    print(f"ARBITRAGEM {cheap} -> {exp} Spread {spread*100:.2f}%", flush=True)
            grid.check(main_price)
        await asyncio.sleep(10)

if __name__ == "__main__":
    threading.Thread(target=run_web, daemon=True).start()
    asyncio.run(main())
