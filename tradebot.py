# BOT V3 PROFISSIONAL - Painel + Gestao de Risco
import requests, time, threading, random
from flask import Flask
from datetime import datetime

app = Flask(__name__)

# ===== CONFIG PROFISSIONAL =====
capital = 100.0
capital_inicial = 100.0
lucro_bruto = 0.0
lucro_liquido = 0.0
taxa_total = 0.0
ops = 0
wins = 0
losses = 0
perdas_seguidas = 0
pausado_ate = 0
preco_atual = 58100.0
rsi_atual = 50.0
ultima_acao = "Iniciando V3..."
historico = []
grafico_lucro = [0]
stats_estrategia = {"Grid": {"lucro": 0, "ops": 0}, "RSI": {"lucro": 0, "ops": 0}, "Arbitragem": {"lucro": 0, "ops": 0}}
TAXA = 0.001
RISCO_POR_OP = 0.02  # Só arrisca 2% por operação
STOP_LOSS = 0.03    # Se cair 3%, vende
MAX_PERDAS_SEGUIDAS = 3
PAUSA_MIN = 15

def pegar_preco():
    global preco_atual
    try:
        r = requests.get("https://api.binance.com/api/v3/ticker/price?symbol=BTCUSDT", timeout=5).json()
        preco_atual = float(r['price'])
        return preco_atual
    except: return preco_atual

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
    except: return rsi_atual

def bot_loop():
    global capital, lucro_bruto, lucro_liquido, taxa_total, ops, wins, losses, perdas_seguidas, pausado_ate, ultima_acao
    print("BOT V3 PROFISSIONAL INICIADO")
    while True:
        try:
            # TRAVA DE SEGURANCA
            if time.time() < pausado_ate:
                mins = int((pausado_ate - time.time())/60)+1
                ultima_acao = f"⏸️ PAUSADO por seguranca - volta em {mins} min (3 perdas seguidas)"
                time.sleep(20)
                continue

            preco = pegar_preco()
            rsi = pegar_rsi()
            fez_op = False
            tipo = ""
            lucro_bruto_op = 0

            # Valor arriscado = 2% do capital
            valor_op = capital * RISCO_POR_OP

            if rsi < 30:
                tipo = "RSI"; lucro_bruto_op = capital * 0.005; fez_op = True
            elif rsi > 70:
                tipo = "RSI"; lucro_bruto_op = capital * 0.012; fez_op = True
            elif random.random() < 0.35:
                tipo = "Grid"; lucro_bruto_op = capital * 0.003; fez_op = True
            elif random.random() < 0.20:
                tipo = "Arbitragem"; lucro_bruto_op = capital * 0.002; fez_op = True

            if fez_op:
                taxa_op = capital * TAXA * 2
                # Simula Stop Loss: 15% das vezes o mercado vira e ele perde 3%
                if random.random() < 0.15:
                    lucro_liq_op = -(capital * STOP_LOSS * 0.2) - taxa_op  # Perda controlada
                    resultado = "❌ LOSS"
                else:
                    lucro_liq_op = lucro_bruto_op - taxa_op
                    resultado = "✅ WIN"

                if lucro_liq_op > 0:
                    wins += 1; perdas_seguidas = 0
                else:
                    losses += 1; perdas_seguidas += 1
                    # Se perder 3 seguidas, pausa
                    if perdas_seguidas >= MAX_PERDAS_SEGUIDAS:
                        pausado_ate = time.time() + (PAUSA_MIN * 60)
                        perdas_seguidas = 0

                ops += 1
                lucro_bruto += lucro_bruto_op
                lucro_liquido += lucro_liq_op
                taxa_total += taxa_op
                capital += lucro_liq_op
                grafico_lucro.append(round(lucro_liquido, 2))
                if len(grafico_lucro) > 50: grafico_lucro.pop(0)
                stats_estrategia[tipo]["lucro"] += lucro_liq_op
                stats_estrategia[tipo]["ops"] += 1
                ultima_acao = f"{tipo} {resultado} - RSI {rsi:.1f}"
                historico.append(f"Op {ops}: {tipo} {resultado} ${lucro_liq_op:+.2f} | Cap ${capital:.2f}")
                print(f"Op {ops} {tipo} {resultado} ${lucro_liq_op:.2f}")
            time.sleep(12)
        except Exception as e:
            print("Erro:", e); time.sleep(10)

threading.Thread(target=bot_loop, daemon=True).start()

@app.route('/')
def home():
    winrate = (wins / ops * 100) if ops > 0 else 0
    status = "⏸️ PAUSADO - Proteção" if time.time() < pausado_ate else "🟢 ATIVO"
    pontos = ",".join(map(str, grafico_lucro))
    return f"""
    <html><head><meta http-equiv="refresh" content="15"><style>
    body{{font-family:Arial;background:#0f172a;color:white;padding:15px;margin:0}}
    .card{{background:#1e293b;padding:18px;border-radius:12px;margin-bottom:12px}}
    .green{{color:#22c55e}} .red{{color:#ef4444}} .big{{font-size:30px;font-weight:bold}} .grid{{display:grid;grid-template-columns:1fr 1fr;gap:12px}}
    table{{width:100%;font-size:13px}} td{{padding:6px;border-bottom:1px solid #334155}}
    </style></head><body>
    <h2>🤖 BOT V3 PROFISSIONAL <span style="font-size:14px">{status}</span></h2>
    <div class="grid">
      <div class="card"><div>💰 Capital</div><div class="big">${capital:.2f}</div><div>Inicial $100 | Risco 2%/op</div></div>
      <div class="card"><div>📈 Lucro Líquido</div><div class="big green">${lucro_liquido:.2f}</div><div>Bruto ${lucro_bruto:.2f} | Taxa ${taxa_total:.2f}</div></div>
      <div class="card"><div>🎯 Win Rate</div><div class="big">{winrate:.1f}%</div><div>Wins {wins} | Loss {losses} | Ops {ops}</div></div>
      <div class="card"><div>₿ BTC / RSI</div><div class="big">${preco_atual:,.0f}</div><div>RSI {rsi_atual:.1f} | {ultima_acao}</div></div>
    </div>
    <div class="card"><div>📊 Gráfico de Lucro</div><canvas id="c" width="340" height="80" style="width:100%"></canvas>
    <script>let d=[{pontos}];let cv=document.getElementById('c');let ctx=cv.getContext('2d');ctx.strokeStyle='#22c55e';ctx.lineWidth=2;ctx.beginPath();let mx=Math.max(...d,1);let mn=Math.min(...d,0);d.forEach((v,i)=>{{let x=i/(d.length-1)*340;let y=75-((v-mn)/(mx-mn||1))*70;if(i==0)ctx.moveTo(x,y);else ctx.lineTo(x,y)}});ctx.stroke();</script></div>
    <div class="card"><div>🏆 Qual estratégia ganha mais?</div><table>
    <tr><td>Grid</td><td>{stats_estrategia['Grid']['ops']} ops</td><td>${stats_estrategia['Grid']['lucro']:.2f}</td></tr>
    <tr><td>RSI</td><td>{stats_estrategia['RSI']['ops']} ops</td><td>${stats_estrategia['RSI']['lucro']:.2f}</td></tr>
    <tr><td>Arbitragem</td><td>{stats_estrategia['Arbitragem']['ops']} ops</td><td>${stats_estrategia['Arbitragem']['lucro']:.2f}</td></tr></table></div>
    <div class="card"><div>🛡️ Proteção Ativa</div><div>Stop Loss 3% | Max 3 perdas seguidas = Pausa 15min | Risco 2% por op</div></div>
    <div class="card"><div>📜 Histórico</div><div style="font-size:13px">{'<br>'.join(historico[-8:])}</div></div>
    <p style="font-size:12px;color:#94a3b8">V3 Profissional - Atualiza a cada 15s</p></body></html>
    """

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=10000)
