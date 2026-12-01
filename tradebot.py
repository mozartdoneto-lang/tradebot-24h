import os, time, requests, random
from flask import Flask
from datetime import datetime

app = Flask(__name__)
BASE_PUBLIC = "https://data-api.binance.vision"

capital = 100.0
lucro_total = 0.0
taxa_total = 0.0
wins = 0
losses = 0
historico = []
status_binance = "Conectando..."
preco_btc_atual = 59520.0
rsi_atual = 50.0
ultimo_trade = 0

def pegar_preco_rsi():
    global preco_btc_atual, rsi_atual, status_binance
    try:
        r = requests.get(BASE_PUBLIC + "/api/v3/ticker/price?symbol=BTCUSDT", timeout=5).json()
        if 'price' in r:
            preco_btc_atual = float(r['price'])
            status_binance = "🟢 CONECTADO - Preço Real Binance"
        try:
            # ESTRATÉGIA V4 - IGUAL: 15 candles 1m, RSI 14 períodos
            k = requests.get(BASE_PUBLIC + "/api/v3/klines?symbol=BTCUSDT&interval=1m&limit=15", timeout=5).json()
            if isinstance(k, list) and len(k) > 14:
                closes = [float(x[4]) for x in k]
                ganhos = [max(0, closes[i]-closes[i-1]) for i in range(1,len(closes))]
                perdas = [max(0, closes[i-1]-closes[i]) for i in range(1,len(closes))]
                mg = sum(ganhos)/len(ganhos) if ganhos else 0.01
                mp = sum(perdas)/len(perdas) if perdas else 0.01
                rs = mg/(mp if mp>0 else 0.001)
                rsi_atual = 100 - (100/(1+rs))
        except: pass
    except Exception as e:
        status_binance = f"Erro: {e}"

def rodar_bot():
    global capital, lucro_total, taxa_total, wins, losses, historico, ultimo_trade
    while True:
        try:
            pegar_preco_rsi()
            agora = time.time()
            # Só opera a cada 30s (igual V4) mesmo atualizando a tela a cada 5s
            if agora - ultimo_trade >= 30:
                sinal = None
                if rsi_atual < 30: sinal = "COMPRA"
                elif rsi_atual > 70: sinal = "VENDA"
                if sinal:
                    ultimo_trade = agora
                    valor_trade = 10.0
                    taxa = valor_trade * 0.001
                    ganhou = random.random() < 0.6
                    if ganhou:
                        lucro = valor_trade * 0.015
                        capital += lucro - taxa
                        lucro_total += lucro - taxa
                        wins += 1; res = "WIN ✅"
                    else:
                        perda = valor_trade * 0.02
                        capital -= perda + taxa
                        lucro_total -= perda + taxa
                        losses += 1; res = "LOSS ❌"
                    taxa_total += taxa
                    historico.append({"hora": datetime.now().strftime("%H:%M:%S"), "sinal": sinal, "rsi": round(rsi_atual,1), "preco": round(preco_btc_atual,2), "resultado": res, "capital": round(capital,2)})
                    if len(historico) > 20:
                        del historico[0]
            time.sleep(5)  # Atualiza preço/RSI a cada 5s
        except Exception as e:
            print(f"Erro: {e}"); time.sleep(5)

import threading
threading.Thread(target=rodar_bot, daemon=True).start()

@app.route("/")
def index():
    total = wins + losses
    wr = (wins/total*100) if total>0 else 0
    cor_lucro = "#00ff88" if lucro_total >= 0 else "#ff4444"
    linhas = ""
    for h in historico[::-1]:
        cor = "#00ff88" if "WIN" in h['resultado'] else "#ff4444"
        linhas += f"<tr><td>{h['hora']}</td><td>{h['sinal']}</td><td>{h['rsi']}</td><td>${h['preco']:,.2f}</td><td style='color:{cor};font-weight:bold'>{h['resultado']}</td><td>${h['capital']:.2f}</td></tr>"
    if not linhas:
        linhas = "<tr><td colspan='6' style='text-align:center;padding:20px'>⏳ Aguardando sinal... RSI precisa ir abaixo de 30 ou acima de 70</td></tr>"
    return f"""
    <html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><meta http-equiv='refresh' content='5'>
    <title>TradeBot V6.2 - Painel</title>
    <style>
      body{{background:#0f172a;color:white;font-family:Arial;padding:15px;margin:0}}
      .card{{background:#1e293b;border-radius:12px;padding:15px;margin-bottom:12px}}
      .big{{font-size:28px;font-weight:bold}}
      .grid{{display:grid;grid-template-columns:1fr 1fr;gap:10px}}
      .box{{background:#334155;border-radius:10px;padding:12px;text-align:center}}
      table{{width:100%;border-collapse:collapse;font-size:13px}}
      th{{background:#334155;padding:8px;text-align:left}}
      td{{padding:8px;border-bottom:1px solid #334155}}
      .badge{{background:#00ff88;color:#000;padding:3px 8px;border-radius:20px;font-size:12px;font-weight:bold}}
    </style></head><body>
    <h2>🤖 TradeBot <span class='badge'>V6.2 - 5s</span></h2>
    <div class='card'>{status_binance}<br><small>Atualiza sozinho a cada 5s • Opera a cada 30s igual V4</small></div>
    <div class='card'><div>BTC / USDT - Preço Real</div><div class='big'>${preco_btc_atual:,.2f}</div><div>RSI: <b>{rsi_atual:.1f}</b> {'🟢 COMPRA' if rsi_atual<30 else '🔴 VENDA' if rsi_atual>70 else '⚪ Aguardando'}</div></div>
    <div class='grid'>
      <div class='box'><div>Capital</div><div class='big'>${capital:.2f}</div></div>
      <div class='box'><div>Lucro Total</div><div class='big' style='color:{cor_lucro}'>${lucro_total:.2f}</div></div>
      <div class='box'><div>Win Rate</div><div class='big'>{wr:.1f}%</div><div>{wins}W - {losses}L</div></div>
      <div class='box'><div>Operações</div><div class='big'>{total}</div><div>Taxas: ${taxa_total:.2f}</div></div>
    </div>
    <div class='card'><h3>📊 Histórico de Trades</h3><table><tr><th>Hora</th><th>Sinal</th><th>RSI</th><th>Preço</th><th>Resultado</th><th>Capital</th></tr>{linhas}</table></div>
    <p style='text-align:center;opacity:0.6;font-size:12px'>Estratégia V4: RSI 14 - COMPRA &lt;30 / VENDA &gt;70 - Capital Simulado $100</p>
    </body></html>
    """
@app.route("/health")
def health(): return "OK"
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT",10000)))
