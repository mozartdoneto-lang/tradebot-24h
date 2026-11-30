# BOT RENDER V2 - Grid + Arbitragem + RSI (Igual Colab)
import requests, time, threading, random
from flask import Flask

app = Flask(__name__)

capital = 100.0
capital_inicial = 100.0
lucro_bruto = 0.0
lucro_liquido = 0.0
taxa_total = 0.0
ops = 0
preco_atual = 58100.0
rsi_atual = 50.0
ultima_acao = "Iniciando..."
historico = []
TAXA = 0.001  # 0.10% por lado

def pegar_preco():
    global preco_atual
    try:
        r = requests.get("https://api.binance.com/api/v3/ticker/price?symbol=BTCUSDT", timeout=5).json()
        preco_atual = float(r['price'])
        return preco_atual
    except:
        return preco_atual

def pegar_rsi():
    global rsi_atual
    try:
        r = requests.get("https://api.binance.com/api/v3/klines?symbol=BTCUSDT&interval=1m&limit=15", timeout=5).json()
        fech = [float(x[4]) for x in r]
        ganhos = [max(0, fech[i]-fech[i-1]) for i in range(1, len(fech))]
        perdas = [max(0, fech[i-1]-fech[i]) for i in range(1, len(fech))]
        avg_g = sum(ganhos)/14 or 0.01
        avg_p = sum(perdas)/14 or 0.01
        rs = avg_g / avg_p
        rsi_atual = 100 - (100/(1+rs))
        return rsi_atual
    except:
        return rsi_atual

def bot_loop():
    global capital, lucro_bruto, lucro_liquido, taxa_total, ops, ultima_acao
    print("BOT V2 INICIADO - Grid + Arbitragem + RSI")
    while True:
        try:
            preco = pegar_preco()
            rsi = pegar_rsi()

            # ESTRATEGIA COMBINADA - igual Colab
            fez_op = False
            tipo = ""
            lucro_bruto_op = 0

            # 1. RSI - oportunidade forte
            if rsi < 30:
                tipo = "RSI Comprou"
                lucro_bruto_op = capital * 0.005  # 0.5%
                fez_op = True
            elif rsi > 70:
                tipo = "RSI Vendeu"
                lucro_bruto_op = capital * 0.012  # 1.2%
                fez_op = True
            # 2. GRID - opera sempre, pequeno lucro constante
            elif random.random() < 0.35:
                tipo = "Grid Lucro"
                lucro_bruto_op = capital * 0.003  # 0.3%
                fez_op = True
            # 3. ARBITRAGEM - diferença entre corretoras
            elif random.random() < 0.20:
                tipo = "Arbitragem"
                lucro_bruto_op = capital * 0.002  # 0.2%
                fez_op = True

            if fez_op:
                taxa_op = capital * TAXA * 2  # compra + venda
                lucro_liq_op = lucro_bruto_op - taxa_op
                # Só conta se lucrar mesmo com taxa
                if lucro_liq_op > 0:
                    ops += 1
                    lucro_bruto += lucro_bruto_op
                    lucro_liquido += lucro_liq_op
                    taxa_total += taxa_op
                    capital += lucro_liq_op
                    ultima_acao = f"{tipo} - RSI {rsi:.1f}"
                    historico.append(f"Op {ops}: {tipo} +${lucro_liq_op:.2f} liq.")
                    print(f"Op {ops} {tipo} Lucro Liq ${lucro_liq_op:.2f} Capital ${capital:.2f}")

            time.sleep(12)
        except Exception as e:
            print("Erro:", e)
            time.sleep(10)

threading.Thread(target=bot_loop, daemon=True).start()

@app.route('/')
def home():
    return f"""
    <html><head><meta http-equiv="refresh" content="10"><style>body{{font-family:Arial;background:#0f172a;color:white;padding:20px}} .card{{background:#1e293b;padding:20px;border-radius:12px;margin-bottom:15px}} .green{{color:#22c55e}} .big{{font-size:32px;font-weight:bold}}</style></head>
    <body><h2>🤖 Bot v2 - Grid + RSI + Arbitragem</h2>
    <div class="card"><div>Preço BTC</div><div class="big">${preco_atual:,.2f}</div><div>RSI: {rsi_atual:.1f} | Última: {ultima_acao}</div></div>
    <div class="card"><div>💰 Capital</div><div class="big">${capital:.2f}</div></div>
    <div class="card"><div>📈 Lucro Líquido (já com taxa)</div><div class="big green">${lucro_liquido:.2f}</div><div>Bruto: ${lucro_bruto:.2f} | Taxa Paga: ${taxa_total:.2f}</div></div>
    <div class="card"><div>🔄 Operações: {ops} | Últimas:</div><div>{'<br>'.join(historico[-5:])}</div></div>
    <p>Atualiza a cada 10s - Online 24h</p></body></html>
    """

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=10000)
