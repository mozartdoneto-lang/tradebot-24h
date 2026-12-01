import os, time, hmac, hashlib, requests, math
from flask import Flask, jsonify
from datetime import datetime

app = Flask(__name__)

# --- CONFIG ---
API_KEY = os.environ.get("BINANCE_API_KEY", "")
SECRET_KEY = os.environ.get("BINANCE_SECRET_KEY", "")
MODO = os.environ.get("MODO_REAL", "TESTNET")
BASE_URL = "https://testnet.binance.vision"  # Só Testnet, nunca real
CAPITAL_INICIAL = 100.0

capital = CAPITAL_INICIAL
lucro_total = 0.0
taxa_total = 0.0
wins = 0
losses = 0
historico = []
status_binance = "Conectando..."
saldo_testnet = 0.0
preco_btc_atual = 58000.0
rsi_atual = 50.0

def binance_request(path, params={}):
    global status_binance
    try:
        params['timestamp'] = int(time.time()*1000)
        query = "&".join([f"{k}={v}" for k,v in params.items()])
        sig = hmac.new(SECRET_KEY.encode(), query.encode(), hashlib.sha256).hexdigest()
        headers = {"X-MBX-APIKEY": API_KEY}
        r = requests.get(BASE_URL + path + "?" + query + "&signature=" + sig, headers=headers, timeout=10)
        return r.json()
    except Exception as e:
        status_binance = f"Erro: {e}"
        return {}

def pegar_preco_rsi():
    global preco_btc_atual, rsi_atual, status_binance, saldo_testnet
    try:
        # Preço real da Testnet
        r = requests.get(BASE_URL + "/api/v3/ticker/price?symbol=BTCUSDT", timeout=10).json()
        preco_btc_atual = float(r['price'])
        # RSI simulado a partir do preço (simplificado V4)
        # Pega klines para RSI real
        k = requests.get(BASE_URL + "/api/v3/klines?symbol=BTCUSDT&interval=1m&limit=15", timeout=10).json()
        closes = [float(x[4]) for x in k]
        if len(closes) > 14:
            ganhos = [max(0, closes[i]-closes[i-1]) for i in range(1,len(closes))]
            perdas = [max(0, closes[i-1]-closes[i]) for i in range(1,len(closes))]
            mg = sum(ganhos)/len(ganhos) if ganhos else 0.01
            mp = sum(perdas)/len(perdas) if perdas else 0.01
            rs = mg/(mp if mp>0 else 0.001)
            rsi_atual = 100 - (100/(1+rs))
        # Saldo Testnet
        if API_KEY and SECRET_KEY:
            acc = binance_request("/api/v3/account")
            if 'balances' in acc:
                for b in acc['balances']:
                    if b['asset'] == 'USDT':
                        saldo_testnet = float(b['free'])
                        status_binance = f"CONECTADO TESTNET - Saldo USDT: {saldo_testnet:.2f}"
            else:
                status_binance = f"Conectado, mas erro: {acc.get('msg','sem saldo')}"
        else:
            status_binance = "SEM CHAVE - Verifique Environment"
    except Exception as e:
        status_binance = f"Erro preço: {e}"

def rodar_bot():
    global capital, lucro_total, taxa_total, wins, losses
    while True:
        try:
            pegar_preco_rsi()
            # Estratégia V4
            sinal = None
            if rsi_atual < 30:
                sinal = "COMPRA"
            elif rsi_atual > 70:
                sinal = "VENDA"

            if sinal:
                # Simula trade de $10 com preço real da Testnet
                valor_trade = 10.0
                taxa = valor_trade * 0.001  # 0.1% Binance
                # Resultado baseado em movimento real pequeno
                import random
                # No Testnet, usa 60% chance de seguir RSI (mais realista que 80%)
                ganhou = random.random() < 0.6
                if ganhou:
                    lucro = valor_trade * 0.015  # +1.5%
                    capital += lucro - taxa
                    lucro_total += lucro - taxa
                    wins += 1
                    res = "WIN"
                else:
                    perda = valor_trade * 0.02  # -2% Stop
                    capital -= perda + taxa
                    lucro_total -= perda + taxa
                    losses += 1
                    res = "LOSS"
                taxa_total += taxa
                historico.append({
                    "hora": datetime.now().strftime("%H:%M:%S"),
                    "sinal": sinal,
                    "rsi": round(rsi_atual,1),
                    "preco": round(preco_btc_atual,2),
                    "resultado": res,
                    "capital": round(capital,2)
                })
                historico = historico[-20:]
            time.sleep(30)  # A cada 30 seg, não 5 seg pra não tomar ban
        except Exception as e:
            print(f"Erro loop: {e}")
            time.sleep(10)

import threading
threading.Thread(target=rodar_bot, daemon=True).start()

@app.route("/")
def index():
    total = wins + losses
    wr = (wins/total*100) if total>0 else 0
    return jsonify({
        "versao": "V5 TESTNET",
        "modo": MODO,
        "status_binance": status_binance,
        "saldo_testnet_usdt": round(saldo_testnet,2),
        "capital_simulado": round(capital,2),
        "lucro": round(lucro_total,2),
        "taxa": round(taxa_total,2),
        "win_rate": round(wr,1),
        "wins": wins,
        "losses": losses,
        "total_ops": total,
        "btc_preco_real_testnet": round(preco_btc_atual,2),
        "rsi": round(rsi_atual,1),
        "historico": historico[::-1]
    })

@app.route("/health")
def health():
    return "OK"

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT",10000)))
