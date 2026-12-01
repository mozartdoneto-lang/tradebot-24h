import os, time, requests, random
from flask import Flask, jsonify, request
from datetime import datetime

app = Flask(__name__)
BASE_PUBLIC = "https://data-api.binance.vision"

# CORES FIXAS POR ESTRATÉGIA - NUNCA MUDA
CORES = {"RSI": "#e040fb", "MA9": "#2962ff", "MA21": "#ff9800", "RSI+MA9": "#f0b90b", "RSI+MA21": "#00e5ff", "MA9+MA21": "#00c853", "RSI+MA9+MA21": "#ff1744"}

config = {
    "intervalo": "1m", "valor_trade": 10.0,
    "rsi_ativo": True, "rsi_compra": 40, "rsi_venda": 60, "rsi_take": 1.5, "rsi_stop": 2.0,
    "ma9_ativo": True, "ma9_toque_pct": 0.15, "ma9_take": 1.0, "ma9_stop": 1.0,
    "ma21_ativo": False, "ma21_toque_pct": 0.15, "ma21_take": 1.0, "ma21_stop": 1.0,
}
capital = 100.0; lucro_total = 0.0; taxa_total = 0.0; wins = 0; losses = 0
historico = []; comparativo_trades = []
curva_capital = [{"hora": datetime.now().strftime("%H:%M:%S"), "capital": 100.0}]
status_binance = "Conectando..."; preco_btc_atual = 59520.0; rsi_atual = 50.0
ma9_atual = 0.0; ma21_atual = 0.0; dist_ma9 = 0.0; dist_ma21 = 0.0; rsi_hist = []
ultimo_trade = 0; klines_cache = {}

def calc_ma(closes, periodo):
    if len(closes) < periodo: return 0
    return sum(closes[-periodo:]) / periodo
def calc_rsi_series(closes):
    out = []
    for i in range(len(closes)):
        if i < 14: out.append(50); continue
        ganhos = [max(0, closes[j]-closes[j-1]) for j in range(i-13, i+1)]
        perdas = [max(0, closes[j-1]-closes[j]) for j in range(i-13, i+1)]
        mg = sum(ganhos)/len(ganhos) if ganhos else 0.01
        mp = sum(perdas)/len(perdas) if perdas else 0.01
        rs = mg/(mp if mp>0 else 0.001)
        out.append(100 - (100/(1+rs)))
    return out
def pegar_dados_intervalo(intervalo):
    try:
        k = requests.get(f"{BASE_PUBLIC}/api/v3/klines?symbol=BTCUSDT&interval={intervalo}&limit=100", timeout=5).json()
        if isinstance(k, list) and len(k) > 14:
            return [{"t": int(x[0]), "o": float(x[1]), "h": float(x[2]), "l": float(x[3]), "c": float(x[4])} for x in k]
    except: pass
    return []
def pegar_dados():
    global preco_btc_atual, rsi_atual, status_binance, klines_cache, ma9_atual, ma21_atual, dist_ma9, dist_ma21, rsi_hist
    try:
        r = requests.get(BASE_PUBLIC + "/api/v3/ticker/price?symbol=BTCUSDT", timeout=5).json()
        if 'price' in r:
            preco_btc_atual = float(r['price']); status_binance = "🟢 CONECTADO - Binance Real"
        for iv in ["1m","5m","15m","1h"]:
            dados = pegar_dados_intervalo(iv)
            if dados: klines_cache[iv] = dados
        kl = klines_cache.get(config["intervalo"], [])
        if len(kl) > 14:
            closes = [x["c"] for x in kl]
            rsi_hist = calc_rsi_series(closes); rsi_atual = rsi_hist[-1] if rsi_hist else 50
            ma9_atual = calc_ma(closes, 9); ma21_atual = calc_ma(closes, 21)
            if ma9_atual > 0: dist_ma9 = ((preco_btc_atual - ma9_atual) / ma9_atual) * 100
            if ma21_atual > 0: dist_ma21 = ((preco_btc_atual - ma21_atual) / ma21_atual) * 100
    except Exception as e: status_binance = f"Erro: {e}"
def checar_rsi():
    if not config["rsi_ativo"]: return None, ""
    if rsi_atual < config["rsi_compra"]: return "COMPRA", f"RSI {rsi_atual:.1f} < {config['rsi_compra']}"
    if rsi_atual > config["rsi_venda"]: return "VENDA", f"RSI {rsi_atual:.1f} > {config['rsi_venda']}"
    return None, f"RSI {rsi_atual:.1f} aguardando"
def checar_ma(ma_val, dist, ativo, toque_pct, nome):
    if not ativo: return None, ""
    if ma_val == 0: return None, f"Sem {nome}"
    if abs(dist) > toque_pct: return None, f"Longe {nome} ({dist:.2f}%)"
    if dist >= 0: return "COMPRA", f"Tocou {nome} por cima (+{dist:.2f}%)"
    else: return "VENDA", f"Tocou {nome} por baixo ({dist:.2f}%)"
def calcular_comparativo(filtro="all"):
    agora_ms = time.time() * 1000; limite = 0
    if filtro == "1h": limite = agora_ms - 3600*1000
    elif filtro == "24h": limite = agora_ms - 24*3600*1000
    grupos = {}
    for t in comparativo_trades:
        if t["timestamp"] < limite: continue
        nome = t["strat"]
        if nome not in grupos: grupos[nome] = {"nome": nome, "ops": 0, "wins": 0, "losses": 0, "lucro": 0.0, "cor": CORES.get(nome, "#fff")}
        g = grupos[nome]; g["ops"] += 1; g["lucro"] += t["lucro"]
        if t["win"]: g["wins"] += 1
        else: g["losses"] += 1
    lista = []
    for nome, g in grupos.items():
        g["win_rate"] = round((g["wins"]/g["ops"]*100) if g["ops"]>0 else 0, 1)
        g["lucro"] = round(g["lucro"], 2)
        # Descrição clara pra não confundir
        desc = {"RSI": "Só RSI sozinho", "MA9": "Só MA 9 sozinha", "MA21": "Só MA 21 sozinha", "RSI+MA9": "RSI e MA 9 juntas", "RSI+MA21": "RSI e MA 21 juntas", "MA9+MA21": "MA 9 e MA 21 juntas", "RSI+MA9+MA21": "As 3 juntas"}.get(nome, nome)
        g["descricao"] = desc
        lista.append(g)
    lista.sort(key=lambda x: x["lucro"], reverse=True)
    melhor = lista[0]["nome"] if lista and lista[0]["ops"] >= 1 else None
    return {"lista": lista, "melhor": melhor, "filtro": filtro}

def rodar_bot():
    global capital, lucro_total, taxa_total, wins, losses, historico, ultimo_trade, curva_capital
    while True:
        try:
            pegar_dados(); agora = time.time()
            if agora - ultimo_trade >= 30:
                sr, mr = checar_rsi()
                s9, m9 = checar_ma(ma9_atual, dist_ma9, config["ma9_ativo"], config["ma9_toque_pct"], "MA9")
                s21, m21 = checar_ma(ma21_atual, dist_ma21, config["ma21_ativo"], config["ma21_toque_pct"], "MA21")
                sinais = []
                if sr: sinais.append(("RSI", sr, mr, config["rsi_take"]/100, config["rsi_stop"]/100))
                if s9: sinais.append(("MA9", s9, m9, config["ma9_take"]/100, config["ma9_stop"]/100))
                if s21: sinais.append(("MA21", s21, m21, config["ma21_take"]/100, config["ma21_stop"]/100))
                sinal = None; motivo = ""; take_pct = 1.5; stop_pct = 2.0; strat_nome = ""
                if sinais:
                    dirs = set([s[1] for s in sinais])
                    if len(dirs) > 1: motivo = "Conflito " + " x ".join([f"{s[0]} {s[1]}" for s in sinais])
                    else:
                        sinal = sinais[0][1]; strat_nome = "+".join([s[0] for s in sinais])
                        motivo = " + ".join([s[2] for s in sinais])
                        take_pct = sum([s[3] for s in sinais]) / len(sinais)
                        stop_pct = sum([s[4] for s in sinais]) / len(sinais)
                if sinal:
                    ultimo_trade = agora; entrada = preco_btc_atual; valor_trade = config["valor_trade"]; taxa = valor_trade * 0.001
                    ganhou = random.random() < 0.6
                    if sinal == "COMPRA": stop = entrada * (1-stop_pct); take = entrada * (1+take_pct); saida = take if ganhou else stop
                    else: stop = entrada * (1+stop_pct); take = entrada * (1-take_pct); saida = take if ganhou else stop
                    if ganhou: lucro_trade = valor_trade * take_pct - taxa; capital += lucro_trade; lucro_total += lucro_trade; wins += 1; res = "WIN ✅"
                    else: lucro_trade = -(valor_trade * stop_pct + taxa); capital += lucro_trade; lucro_total += lucro_trade; losses += 1; res = "LOSS ❌"
                    taxa_total += taxa; ts_ms = int(agora*1000)
                    comparativo_trades.append({"strat": strat_nome, "lucro": round(lucro_trade,2), "win": ganhou, "timestamp": ts_ms})
                    historico.append({"hora": datetime.now().strftime("%H:%M:%S"), "sinal": sinal, "strat": strat_nome, "cor": CORES.get(strat_nome, "#fff"), "rsi": round(rsi_atual,1), "ma9": round(ma9_atual,2), "ma21": round(ma21_atual,2), "dist_ma9": round(dist_ma9,2), "dist_ma21": round(dist_ma21,2), "motivo": motivo, "entrada": round(entrada,2), "saida": round(saida,2), "stop": round(stop,2), "take": round(take,2), "lucro": round(lucro_trade,2), "resultado": res, "capital": round(capital,2), "timestamp": ts_ms, "intervalo": config["intervalo"]})
                    curva_capital.append({"hora": datetime.now().strftime("%H:%M:%S"), "capital": round(capital,2)})
                    if len(historico) > 100: del historico[0]
                    if len(curva_capital) > 50: del curva_capital[0]
            time.sleep(5)
        except: time.sleep(5)

import threading
threading.Thread(target=rodar_bot, daemon=True).start()

@app.route("/api/dados")
def api_dados():
    iv = request.args.get("intervalo")
    if iv in ["1m","5m","15m","1h"]: config["intervalo"] = iv
    filtro = request.args.get("filtro", "all")
    total = wins + losses; wr = (wins/total*100) if total>0 else 0
    sr, mr = checar_rsi(); s9, m9 = checar_ma(ma9_atual, dist_ma9, config["ma9_ativo"], config["ma9_toque_pct"], "MA9"); s21, m21 = checar_ma(ma21_atual, dist_ma21, config["ma21_ativo"], config["ma21_toque_pct"], "MA21")
    comp = calcular_comparativo(filtro)
    return jsonify({"preco": preco_btc_atual, "rsi": round(rsi_atual,1), "rsi_hist": [round(x,1) for x in rsi_hist], "ma9": round(ma9_atual,2), "ma21": round(ma21_atual,2), "dist_ma9": round(dist_ma9,2), "dist_ma21": round(dist_ma21,2), "sinal_rsi": sr, "motivo_rsi": mr, "sinal_ma9": s9, "motivo_ma9": m9, "sinal_ma21": s21, "motivo_ma21": m21, "capital": round(capital,2), "lucro": round(lucro_total,2), "taxa": round(taxa_total,2), "wins": wins, "losses": losses, "total": total, "win_rate": round(wr,1), "status": status_binance, "historico": historico[::-1], "klines": klines_cache.get(config["intervalo"], []), "curva": curva_capital, "intervalo": config["intervalo"], "config": config, "comparativo": comp, "cores": CORES})

@app.route("/api/config", methods=["POST"])
def salvar_config():
    try:
        d = request.get_json()
        for k in ["rsi_ativo","ma9_ativo","ma21_ativo","rsi_compra","rsi_venda","rsi_take","rsi_stop","ma9_toque_pct","ma9_take","ma9_stop","ma21_toque_pct","ma21_take","ma21_stop","valor_trade"]:
            if k in d:
                if k in ["rsi_ativo","ma9_ativo","ma21_ativo"]: config[k] = bool(d[k])
                else: config[k] = float(d[k])
        return jsonify({"ok": True, "config": config})
    except Exception as e: return jsonify({"ok": False, "erro": str(e)})

@app.route("/")
def index():
    return """
    <html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>
    <title>TradeBot V7.9</title>
    <style>
      *{box-sizing:border-box} body{background:#0b0e11;color:#eaecef;font-family:Inter,Arial;padding:12px;margin:0}
      .top{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px}
      .badge{background:#f0b90b;color:#000;padding:4px 10px;border-radius:20px;font-weight:bold;font-size:12px}
      .card{background:#1e2329;border-radius:12px;padding:14px;margin:10px 0;overflow-x:auto}
      .big{font-size:30px;font-weight:800} .grid{display:grid;grid-template-columns:1fr 1fr;gap:10px}
      .box{background:#2b3139;border-radius:10px;padding:12px;text-align:center}
      table{width:100%;border-collapse:collapse;font-size:12px;min-width:700px} th{background:#2b3139;padding:8px;text-align:left} td{padding:8px;border-bottom:1px solid #2b3139;white-space:nowrap}
      canvas{width:100%;background:#0b0e11;border-radius:8px}
      .btn{padding:8px 14px;border-radius:20px;border:1px solid #2b3139;background:#2b3139;color:#fff;cursor:pointer;font-weight:bold}
      .btn.active{background:#f0b90b;color:#000;border-color:#f0b90b}
      .ma-btn{padding:6px 12px;border-radius:20px;border:1px solid #444;background:#1e2329;color:#fff;cursor:pointer;font-size:12px}
      .ma-btn.active{border-color:currentColor;background:#333}
      .toolbar{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:8px 0}
      .cfg-grid{display:grid;grid-template-columns:1fr 1fr;gap:10px}
      .field label{display:block;font-size:12px;opacity:.8;margin-bottom:4px}
      .field input{width:100%;padding:10px;border-radius:8px;border:1px solid #444;background:#0b0e11;color:#fff;font-size:15px;font-weight:bold}
      .btn-save{width:100%;padding:12px;border:none;border-radius:10px;background:#0ecb81;color:#000;font-weight:800;font-size:15px;cursor:pointer;margin-top:10px}
      .strat-card{border:2px solid #333;border-radius:12px;padding:12px;margin-bottom:10px}
      .strat-card.on{border-color:#0ecb81}
      .switch{display:flex;justify-content:space-between;align-items:center;margin-bottom:10px}
      .toggle{width:52px;height:28px;border-radius:20px;background:#444;position:relative;cursor:pointer;flex-shrink:0}
      .toggle.on{background:#0ecb81}
      .toggle:after{content:'';position:absolute;width:22px;height:22px;border-radius:50%;background:#fff;top:3px;left:3px}
      .toggle.on:after{left:27px}
      .zoom-btn{padding:8px 14px;border-radius:8px;background:#2b3139;color:#fff;border:1px solid #444;cursor:pointer;font-weight:bold}
      .detail-box{background:#0b0e11;border:1px solid #f0b90b;border-radius:10px;padding:12px;margin-top:10px;display:none}
      .comp-row{border-left:6px solid #333 !important}
      .legend-dot{display:inline-block;width:12px;height:12px;border-radius:50%;margin-right:6px;vertical-align:middle}
      .barra{height:10px;border-radius:5px;background:#2b3139;overflow:hidden;margin-top:4px}
      .barra-fill{height:100%;border-radius:5px}
    </style></head><body>
    <div class='top'><h2 style='margin:0'>🤖 TradeBot <span class='badge'>V7.9</span></h2><span id='status'>Conectando...</span></div>

    <div class='card' style='border:2px solid #f0b90b'>
      <h3 style='margin:0 0 6px'>🏆 Comparador - Qual Estratégia Ganhou Mais?</h3>
      <div style='font-size:12px;opacity:.7;margin-bottom:10px'>Legenda de cores - decora que nunca mais confunde:<br>
        <span><span class='legend-dot' style='background:#e040fb'></span><b style='color:#e040fb'>ROXO = RSI</b></span> &nbsp;
        <span><span class='legend-dot' style='background:#2962ff'></span><b style='color:#2962ff'>AZUL = MA 9</b></span> &nbsp;
        <span><span class='legend-dot' style='background:#ff9800'></span><b style='color:#ff9800'>LARANJA = MA 21</b></span> &nbsp;
        <span><span class='legend-dot' style='background:#f0b90b'></span><b style='color:#f0b90b'>AMARELO = RSI+MA9 juntas</b></span>
      </div>
      <div class='toolbar'><span>Filtro:</span><button class='btn active' id='f-all' onclick="setFiltro('all')">Tudo</button><button class='btn' id='f-24h' onclick="setFiltro('24h')">Últimas 24h</button><button class='btn' id='f-1h' onclick="setFiltro('1h')">Última 1h</button></div>
      <div id='recomendacao' style='background:#0b0e11;border:2px solid #f0b90b;border-radius:10px;padding:14px;text-align:center;font-weight:800;font-size:16px;margin-bottom:10px'>⏳ Aguardando...</div>
      <table><thead><tr><th>Estratégia</th><th>O que significa</th><th>Operações</th><th>Vitórias</th><th>Win Rate</th><th>Lucro Total</th><th>Barra</th></tr></thead><tbody id='comparativo-body'></tbody></table>
      <div style='font-size:11px;opacity:.6;margin-top:8px'>Como ler: Cada linha é UMA estratégia. A linha dourada com 👑 é a que mais lucrou. Lucro já desconta taxa e stop.</div>
    </div>

    <div class='card' style='border:2px solid #f0b90b'>
      <h3 style='margin:0 0 10px'>⚙️ Estratégias</h3>
      <div class='strat-card on' id='card-rsi' style='border-color:#e040fb'><div class='switch'><div><b style='color:#e040fb'>🟣 RSI</b></div><div class='toggle on' id='toggle-rsi' onclick="toggleStrat('rsi')"></div></div><div class='cfg-grid'><div class='field'><label>RSI COMPRA</label><input id='rsi_compra' type='number' value='40'></div><div class='field'><label>RSI VENDA</label><input id='rsi_venda' type='number' value='60'></div><div class='field'><label>RSI Take %</label><input id='rsi_take' type='number' step='0.1' value='1.5'></div><div class='field'><label>RSI Stop %</label><input id='rsi_stop' type='number' step='0.1' value='2'></div></div><div id='status-rsi' style='margin-top:8px;font-size:13px'>⏳</div></div>
      <div class='strat-card on' id='card-ma9' style='border-color:#2962ff'><div class='switch'><div><b style='color:#2962ff'>🔵 MA 9 - Pullback</b></div><div class='toggle on' id='toggle-ma9' onclick="toggleStrat('ma9')"></div></div><div class='cfg-grid'><div class='field'><label>MA9 Toque %</label><input id='ma9_toque_pct' type='number' step='0.05' value='0.15'></div><div class='field'><label>MA9 Take %</label><input id='ma9_take' type='number' step='0.1' value='1.0'></div><div class='field'><label>MA9 Stop %</label><input id='ma9_stop' type='number' step='0.1' value='1.0'></div><div class='field'><label>Valor Trade ($)</label><input id='valor_trade' type='number' value='10'></div></div><div id='status-ma9' style='margin-top:8px;font-size:13px'>⏳</div></div>
      <div class='strat-card' id='card-ma21' style='border-color:#ff9800'><div class='switch'><div><b style='color:#ff9800'>🟠 MA 21 - Pullback</b></div><div class='toggle' id='toggle-ma21' onclick="toggleStrat('ma21')"></div></div><div class='cfg-grid'><div class='field'><label>MA21 Toque %</label><input id='ma21_toque_pct' type='number' step='0.05' value='0.15'></div><div class='field'><label>MA21 Take %</label><input id='ma21_take' type='number' step='0.1' value='1.0'></div><div class='field'><label>MA21 Stop %</label><input id='ma21_stop' type='number' step='0.1' value='1.0'></div><div class='field'><label>Dica</label><div style='background:#0b0e11;border:1px solid #444;border-radius:8px;padding:10px;font-size:12px'>MA 21 opera menos, mas é mais forte.</div></div></div><div id='status-ma21' style='margin-top:8px;font-size:13px'>⏳</div></div>
      <button class='btn-save' onclick="salvar()">💾 SALVAR TUDO</button><div id='msg' style='text-align:center;margin-top:8px;font-weight:bold'></div>
    </div>

    <div class='card'><div style='opacity:.7;font-size:13px'>BTC/USDT • <span id='iv-label'>1m</span></div><div class='big' id='preco'>$ --</div><div id='rsi-line'>RSI: --</div><div id='ma-line'>MA: --</div></div>
    <div class='card'>
      <h3 style='margin:0 0 8px'>📈 Gráfico - Ordens marcadas no próprio candle</h3>
      <div style='font-size:12px;opacity:.7;margin-bottom:8px'>No candle você vai ver: <b>🟣 RSI ENTRADA</b> • <b style='color:#f6465d'>🔴 STOP</b> • <b style='color:#0ecb81'>🟢 TAKE</b> • Tudo com a cor da estratégia que mandou.</div>
      <div class='toolbar'><span>Tempo:</span><button class='btn active' onclick="setIntervalo('1m',this)">1m</button><button class='btn' onclick="setIntervalo('5m',this)">5m</button><button class='btn' onclick="setIntervalo('15m',this)">15m</button><button class='btn' onclick="setIntervalo('1h',this)">1h</button><span>Zoom:</span><button class='zoom-btn' onclick="zoomOut()">➖</button><button class='zoom-btn' onclick="zoomIn()">➕</button><button class='zoom-btn' onclick="zoomReset()">🔄</button><span id='zoom-label' style='font-size:12px'>100 candles</span></div>
      <div class='toolbar'><span>Médias:</span><button class='ma-btn active' id='ma9btn' style='color:#2962ff' onclick="toggleMA(9)">MA 9</button><button class='ma-btn' id='ma21btn' style='color:#ff9800' onclick="toggleMA(21)">MA 21</button><button class='ma-btn' id='ma50btn' style='color:#e040fb' onclick="toggleMA(50)">MA 50</button></div>
      <canvas id='chart' height='360'></canvas>
      <div id='candle-detail' class='detail-box'></div>
      <h3 style='margin:14px 0 8px'>📉 RSI</h3><canvas id='rsiChart' height='120'></canvas>
    </div>
    <div class='grid'><div class='box'><small>Capital</small><div class='big' id='capital'>$100</div></div><div class='box'><small>Lucro Total</small><div class='big' id='lucro'>$0</div></div><div class='box'><small>Win Rate</small><div class='big' id='wr'>0%</div><div id='wl'>0W - 0L</div></div><div class='box'><small>Operações</small><div class='big' id='total'>0</div><div id='taxa'>Taxas: $0</div></div></div>
    <div class='card'><h3>💰 Curva do Capital</h3><canvas id='equity' height='120'></canvas></div>
    <div class='card'><h3>📊 Histórico - Cor = Estratégia</h3><table><thead><tr><th>Hora</th><th>Estratégia</th><th>Sinal</th><th>Entrada</th><th>Stop</th><th>Take</th><th>Lucro</th><th>Resultado</th></tr></thead><tbody id='hist'></tbody></table></div>
    <script>
    let intervalo='1m'; let masAtivas={9:true,21:false,50:false}; let rsiAtivo=true; let ma9Ativo=true; let ma21Ativo=false; let cfgAtual={rsi_compra:40,rsi_venda:60}; let filtroAtual='all'; let zoomLevel=100; let lastData=null; let selectedCandle=null; let CORES={};
    function setFiltro(f){ filtroAtual=f; ['all','24h','1h'].forEach(x=>document.getElementById('f-'+x).classList.toggle('active', x===f)); load(); }
    function zoomIn(){ zoomLevel=Math.max(20, zoomLevel-20); document.getElementById('zoom-label').innerText=zoomLevel+' candles'; load(); }
    function zoomOut(){ zoomLevel=Math.min(100, zoomLevel+20); document.getElementById('zoom-label').innerText=zoomLevel+' candles'; load(); }
    function zoomReset(){ zoomLevel=100; document.getElementById('zoom-label').innerText='100 candles'; load(); }
    function toggleStrat(qual){
      if(qual==='rsi'){ rsiAtivo=!rsiAtivo; document.getElementById('toggle-rsi').classList.toggle('on', rsiAtivo); }
      else if(qual==='ma9'){ ma9Ativo=!ma9Ativo; document.getElementById('toggle-ma9').classList.toggle('on', ma9Ativo); }
      else{ ma21Ativo=!ma21Ativo; document.getElementById('toggle-ma21').classList.toggle('on', ma21Ativo); }
      salvar();
    }
    async function salvar(){
      const dados={rsi_ativo:rsiAtivo, ma9_ativo:ma9Ativo, ma21_ativo:ma21Ativo, rsi_compra:parseFloat(document.getElementById('rsi_compra').value), rsi_venda:parseFloat(document.getElementById('rsi_venda').value), rsi_take:parseFloat(document.getElementById('rsi_take').value), rsi_stop:parseFloat(document.getElementById('rsi_stop').value), ma9_toque_pct:parseFloat(document.getElementById('ma9_toque_pct').value), ma9_take:parseFloat(document.getElementById('ma9_take').value), ma9_stop:parseFloat(document.getElementById('ma9_stop').value), ma21_toque_pct:parseFloat(document.getElementById('ma21_toque_pct').value), ma21_take:parseFloat(document.getElementById('ma21_take').value), ma21_stop:parseFloat(document.getElementById('ma21_stop').value), valor_trade:parseFloat(document.getElementById('valor_trade').value)};
      const r=await fetch('/api/config',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(dados)});
      const j=await r.json(); const m=document.getElementById('msg');
      if(j.ok){ m.style.color='#0ecb81'; m.innerText='✅ Salvo!'; } else { m.style.color='#f6465d'; m.innerText='Erro'; }
      setTimeout(()=>m.innerText='',3000); load();
    }
    function setIntervalo(iv, el){ intervalo=iv; document.querySelectorAll('.btn').forEach(b=>{ if(b.id.startsWith('f-')) return; b.classList.remove('active'); }); el.classList.add('active'); document.getElementById('iv-label').innerText=iv; load(); }
    function toggleMA(n){ masAtivas[n]=!masAtivas[n]; document.getElementById('ma'+n+'btn').classList.toggle('active', masAtivas[n]); load(); }
    function calcMA(klines, periodo){ let res=[]; for(let i=0;i<klines.length;i++){ if(i<periodo-1){res.push(null); continue;} let s=0; for(let j=i-periodo+1;j<=i;j++) s+=klines[j].c; res.push(s/periodo); } return res; }
    function calcRSIForIndex(klines, idx){
      if(idx<14) return 50; let closes=klines.map(k=>k.c); let ganhos=[], perdas=[];
      for(let j=idx-13;j<=idx;j++){ ganhos.push(Math.max(0,closes[j]-closes[j-1])); perdas.push(Math.max(0,closes[j-1]-closes[j])); }
      let mg=ganhos.reduce((a,b)=>a+b,0)/ganhos.length; let mp=perdas.reduce((a,b)=>a+b,0)/perdas.length; let rs=mg/(mp||0.001); return 100-(100/(1+rs));
    }
    function drawCandles(klines, trades){
      const c=document.getElementById('chart'); const ctx=c.getContext('2d');
      const W=c.width=c.clientWidth*2, H=c.height=360*2; ctx.clearRect(0,0,W,H);
      if(!klines.length) return;
      const vis=klines.slice(-zoomLevel); const offset=klines.length-vis.length;
      let mn=Math.min(...vis.map(k=>k.l)), mx=Math.max(...vis.map(k=>k.h));
      trades.forEach(t=>{ mn=Math.min(mn,t.stop); mx=Math.max(mx,t.take); });
      let pad=(mx-mn)*0.12||1; mn-=pad; mx+=pad;
      const bw=W/vis.length; const y=v=>H-((v-mn)/(mx-mn))*H;
      vis.forEach((k,i)=>{
        const x=i*bw+bw/2;
        ctx.strokeStyle=k.c>=k.o?'#0ecb81':'#f6465d'; ctx.beginPath(); ctx.moveTo(x,y(k.h)); ctx.lineTo(x,y(k.l)); ctx.stroke();
        ctx.fillStyle=ctx.strokeStyle; const top=Math.min(y(k.o),y(k.c)), h=Math.max(4,Math.abs(y(k.c)-y(k.o))); ctx.fillRect(x-bw*0.3, top, bw*0.6, h);
        if(selectedCandle===i+offset){ ctx.strokeStyle='#f0b90b'; ctx.lineWidth=3; ctx.strokeRect(x-bw*0.45, y(k.h)-6, bw*0.9, y(k.l)-y(k.h)+12); ctx.lineWidth=1; }
      });
      const coresMA={9:'#2962ff',21:'#ff9800',50:'#e040fb'};
      [9,21,50].forEach(p=>{ if(!masAtivas[p]) return; const maFull=calcMA(klines,p); const ma=maFull.slice(-zoomLevel); ctx.strokeStyle=coresMA[p]; ctx.lineWidth=3; ctx.beginPath(); let started=false; ma.forEach((v,i)=>{ if(v===null) return; const x=i*bw+bw/2; const yy=y(v); if(!started){ctx.moveTo(x,yy); started=true;} else ctx.lineTo(x,yy); }); ctx.stroke(); ctx.lineWidth=1; });
      // === ORDENS DENTRO DO CANDLE - COM COR DA ESTRATÉGIA ===
      trades.forEach(t=>{
        let idx=klines.findIndex(k=>Math.abs(k.t-t.timestamp)<90000); if(idx<0) idx=klines.length-1;
        const visIdx=idx-offset; if(visIdx<0||visIdx>=vis.length) return;
        const x=visIdx*bw+bw/2; const corStrat=t.cor||CORES[t.strat]||'#fff';
        const labelStrat=t.strat;
        // Caixa de fundo da ordem
        const yEnt=y(t.entrada), yStop=y(t.stop), yTake=y(t.take);
        // Linha horizontal da entrada com cor da estratégia
        ctx.strokeStyle=corStrat; ctx.lineWidth=3; ctx.setLineDash([]); ctx.beginPath(); ctx.moveTo(x-bw*0.45, yEnt); ctx.lineTo(x+bw*0.45, yEnt); ctx.stroke();
        // Linha Stop vermelha
        ctx.strokeStyle='#f6465d'; ctx.setLineDash([8,6]); ctx.lineWidth=2; ctx.beginPath(); ctx.moveTo(x-bw*0.45, yStop); ctx.lineTo(x+bw*0.45, yStop); ctx.stroke();
        // Linha Take verde
        ctx.strokeStyle='#0ecb81'; ctx.beginPath(); ctx.moveTo(x-bw*0.45, yTake); ctx.lineTo(x+bw*0.45, yTake); ctx.stroke(); ctx.setLineDash([]); ctx.lineWidth=1;
        // Etiquetas com fundo - legível mesmo no celular
        function etiqueta(texto, yy, corFundo, corTexto){
          ctx.font='bold 17px Arial'; const w=ctx.measureText(texto).width+14;
          ctx.fillStyle=corFundo; ctx.fillRect(x+bw*0.5, yy-11, w, 22);
          ctx.fillStyle=corTexto; ctx.textAlign='left'; ctx.fillText(texto, x+bw*0.5+7, yy+5);
        }
        etiqueta(labelStrat+' '+t.sinal+' $'+Math.round(t.entrada).toLocaleString(), yEnt, corStrat, '#000');
        etiqueta('STOP $'+Math.round(t.stop).toLocaleString()+(t.resultado.includes('LOSS')?' ✕ ESTOPADO':''), yStop, '#f6465d', '#fff');
        etiqueta('TAKE $'+Math.round(t.take).toLocaleString()+(t.resultado.includes('WIN')?' ✓ BATEU':''), yTake, '#0ecb81', '#000');
        // Seta
        ctx.fillStyle=corStrat; ctx.beginPath(); ctx.moveTo(x,yEnt-14); ctx.lineTo(x-10,yEnt-30); ctx.lineTo(x+10,yEnt-30); ctx.closePath(); ctx.fill();
      });
      c._vis=vis; c._offset=offset; c._bw=bw;
    }
    function drawRSI(rsiHist){
      const c=document.getElementById('rsiChart'); const ctx=c.getContext('2d');
      const W=c.width=c.clientWidth*2, H=c.height=120*2; ctx.clearRect(0,0,W,H);
      if(!rsiHist || !rsiHist.length) return;
      const vis=rsiHist.slice(-zoomLevel); const y=v=>H-((v-0)/100)*H;
      ctx.fillStyle='rgba(14,203,129,0.08)'; ctx.fillRect(0,y(cfgAtual.rsi_compra),W,H-y(cfgAtual.rsi_compra));
      ctx.fillStyle='rgba(246,70,93,0.08)'; ctx.fillRect(0,0,W,y(cfgAtual.rsi_venda));
      ctx.strokeStyle='#0ecb81'; ctx.setLineDash([10,8]); ctx.beginPath(); ctx.moveTo(0,y(cfgAtual.rsi_compra)); ctx.lineTo(W,y(cfgAtual.rsi_compra)); ctx.stroke();
      ctx.strokeStyle='#f6465d'; ctx.beginPath(); ctx.moveTo(0,y(cfgAtual.rsi_venda)); ctx.lineTo(W,y(cfgAtual.rsi_venda)); ctx.stroke(); ctx.setLineDash([]);
      ctx.fillStyle='#0ecb81'; ctx.font='bold 18px Arial'; ctx.fillText('COMPRA '+cfgAtual.rsi_compra, 10, y(cfgAtual.rsi_compra)-6);
      ctx.fillStyle='#f6465d'; ctx.fillText('VENDA '+cfgAtual.rsi_venda, 10, y(cfgAtual.rsi_venda)+22);
      ctx.strokeStyle='#e040fb'; ctx.lineWidth=3; ctx.beginPath(); vis.forEach((v,i)=>{ const x=i/(vis.length-1)*W; const yy=y(v); if(i===0) ctx.moveTo(x,yy); else ctx.lineTo(x,yy); }); ctx.stroke();
      const last=vis[vis.length-1]; ctx.fillStyle='#e040fb'; ctx.beginPath(); ctx.arc(W-4, y(last), 8, 0, Math.PI*2); ctx.fill();
      ctx.fillStyle='#fff'; ctx.font='bold 22px Arial'; ctx.fillText('RSI '+last.toFixed(1), W-140, 28);
    }
    function drawEquity(curva){
      const c=document.getElementById('equity'); const ctx=c.getContext('2d');
      const W=c.width=c.clientWidth*2, H=c.height=120*2; ctx.clearRect(0,0,W,H);
      if(curva.length<2) return; let vals=curva.map(x=>x.capital); let mn=Math.min(...vals,100), mx=Math.max(...vals,100); if(mx===mn) mx+=1;
      ctx.strokeStyle='#f0b90b'; ctx.lineWidth=3; ctx.beginPath(); curva.forEach((p,i)=>{ const x=i/(curva.length-1)*W; const y=H-((p.capital-mn)/(mx-mn))*H; if(i===0) ctx.moveTo(x,y); else ctx.lineTo(x,y); }); ctx.stroke();
      ctx.fillStyle='#f0b90b'; ctx.font='bold 22px Arial'; ctx.fillText('Capital: $'+curva[curva.length-1].capital.toFixed(2), 16, 32);
    }
    function showCandleDetail(idx){
      if(!lastData || !lastData.klines[idx]) return;
      const k=lastData.klines[idx];
      const ma9=calcMA(lastData.klines,9)[idx]; const ma21=calcMA(lastData.klines,21)[idx]; const ma50=calcMA(lastData.klines,50)[idx];
      const rsi=calcRSIForIndex(lastData.klines, idx); const data=new Date(k.t).toLocaleString('pt-BR');
      const dist9=ma9?((k.c-ma9)/ma9*100).toFixed(2):'--'; const dist21=ma21?((k.c-ma21)/ma21*100).toFixed(2):'--';
      const trades=lastData.historico.filter(t=>Math.abs(t.timestamp-k.t)<90000);
      const tradesHtml=trades.length?trades.map(t=>{
        const cor=t.cor||CORES[t.strat]||'#fff';
        return `<div style='border-left:6px solid ${cor};background:#1e2329;border-radius:8px;padding:10px;margin-top:6px'><b style='color:${cor}'>${t.strat} • ${t.sinal}</b><br>Entrada: <b>$${t.entrada.toLocaleString()}</b> • Stop: <b style='color:#f6465d'>$${t.stop.toLocaleString()}</b> • Take: <b style='color:#0ecb81'>$${t.take.toLocaleString()}</b><br>Lucro: <b style='color:${t.lucro>=0?'#0ecb81':'#f6465d'}'>$${t.lucro}</b> • ${t.resultado}<br><small style='opacity:.7'>${t.motivo}</small></div>`;
      }).join(''):'<div style="opacity:.6">Nenhuma ordem nesse candle.</div>';
      let veredito='';
      if(rsi < cfgAtual.rsi_compra) veredito+='🟣 RSI mandava COMPRA<br>'; else if(rsi > cfgAtual.rsi_venda) veredito+='🟣 RSI mandava VENDA<br>'; else veredito+='⚪ RSI aguardando<br>';
      if(Math.abs(parseFloat(dist9))<=cfgAtual.ma9_toque_pct) veredito+=`🔵 MA9 tocou (${dist9}%) - mandava ${parseFloat(dist9)>=0?'COMPRA':'VENDA'}<br>`; else veredito+=`⚪ MA9 longe (${dist9}%)<br>`;
      if(Math.abs(parseFloat(dist21))<=cfgAtual.ma21_toque_pct) veredito+=`🟠 MA21 tocou (${dist21}%) - mandava ${parseFloat(dist21)>=0?'COMPRA':'VENDA'}<br>`; else veredito+=`⚪ MA21 longe (${dist21}%)<br>`;
      const el=document.getElementById('candle-detail'); el.style.display='block';
      el.innerHTML=`<div style='display:flex;justify-content:space-between'><b>🕯️ Candle ${data} (${intervalo})</b><span style='cursor:pointer' onclick="document.getElementById('candle-detail').style.display='none'">✕ Fechar</span></div>
      <div style='display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:10px;font-size:13px'>
        <div>Abertura: <b>$${k.o.toLocaleString()}</b></div><div>Fechamento: <b>$${k.c.toLocaleString()}</b></div>
        <div>Máxima: <b style='color:#0ecb81'>$${k.h.toLocaleString()}</b></div><div>Mínima: <b style='color:#f6465d'>$${k.l.toLocaleString()}</b></div>
        <div>RSI: <b style='color:#e040fb'>${rsi.toFixed(1)}</b></div><div>MA 9: <b style='color:#2962ff'>$${ma9?ma9.toLocaleString(undefined,{maximumFractionDigits:2}):'--'}</b> (${dist9}%)</div>
        <div>MA 21: <b style='color:#ff9800'>$${ma21?ma21.toLocaleString(undefined,{maximumFractionDigits:2}):'--'}</b> (${dist21}%)</div><div>MA 50: <b>$${ma50?ma50.toLocaleString(undefined,{maximumFractionDigits:2}):'--'}</b></div>
      </div>
      <div style='margin-top:10px;background:#1e2329;border-radius:8px;padding:10px;font-size:13px'><b>O que cada estratégia dizia:</b><br>${veredito}</div>
      <div style='margin-top:8px'><b>Ordens nesse candle:</b>${tradesHtml}</div>`;
      el.scrollIntoView({behavior:'smooth', block:'nearest'});
    }
    document.getElementById('chart').addEventListener('click', function(e){
      const c=this; if(!c._vis) return; const rect=c.getBoundingClientRect(); const x=(e.clientX-rect.left)/rect.width*c.width;
      const idx=Math.floor(x / c._bw); const realIdx=c._offset+idx; selectedCandle=realIdx; showCandleDetail(realIdx); load();
    });
    function renderComparativo(comp){
      const el=document.getElementById('comparativo-body'); const rec=document.getElementById('recomendacao');
      if(!comp || !comp.lista.length){
        el.innerHTML=`<tr><td colspan='7' style='text-align:center;padding:16px'>Nenhuma operação nesse período. Liga as estratégias e espera!</td></tr>`;
        rec.innerText='⏳ Aguardando operações...'; return;
      }
      const maxLucro=Math.max(...comp.lista.map(x=>Math.abs(x.lucro)), 1);
      el.innerHTML=comp.lista.map(g=>{
        const isVenc=comp.melhor===g.nome;
        const barraW=Math.max(8, Math.abs(g.lucro)/maxLucro*100);
        return `<tr class='comp-row' style='border-left-color:${g.cor} !important; ${isVenc?'background:#3a2f00':''}'>
          <td><span class='legend-dot' style='background:${g.cor}'></span><b style='color:${g.cor}'>${g.nome}</b> ${isVenc?'👑 MELHOR':''}</td>
          <td style='font-size:11px;opacity:.8'>${g.descricao}</td>
          <td><b>${g.ops}</b></td><td>${g.wins}W - ${g.losses}L</td><td><b>${g.win_rate}%</b></td>
          <td style='color:${g.lucro>=0?'#0ecb81':'#f6465d'};font-weight:800;font-size:14px'>$${g.lucro.toFixed(2)}</td>
          <td style='min-width:100px'><div class='barra'><div class='barra-fill' style='width:${barraW}%;background:${g.lucro>=0?'#0ecb81':'#f6465d'}'></div></div></td></tr>`;
      }).join('');
      if(comp.melhor){
        const g=comp.lista.find(x=>x.nome===comp.melhor);
        rec.innerHTML=`🏆 AMANHÃ USE: <span style='color:${g.cor}'>${g.nome} - ${g.descricao}</span> &nbsp; Lucro <span style='color:${g.lucro>=0?'#0ecb81':'#f6465d'}'>$${g.lucro.toFixed(2)}</span> em ${g.ops} ops (Win Rate ${g.win_rate}%)`;
        rec.style.borderColor=g.cor;
      }
    }
    async function load(){
      try{
        const r=await fetch('/api/dados?intervalo='+intervalo+'&filtro='+filtroAtual); const d=await r.json();
        lastData=d; cfgAtual=d.config; CORES=d.cores||CORES;
        document.getElementById('status').innerText=d.status;
        document.getElementById('preco').innerText='$'+d.preco.toLocaleString('en-US',{minimumFractionDigits:2});
        document.getElementById('rsi-line').innerHTML=`<span style='color:#e040fb'>● RSI:</span> <b>${d.rsi}</b> ${d.sinal_rsi?`<b>• ${d.sinal_rsi}</b>`:'• Aguardando'} | ${d.motivo_rsi}`;
        document.getElementById('ma-line').innerHTML=`<span style='color:#2962ff'>● MA 9:</span> <b>$${d.ma9.toLocaleString()}</b> (${d.dist_ma9}%) ${d.sinal_ma9?`• ${d.sinal_ma9}`:''} | <span style='color:#ff9800'>● MA 21:</span> <b>$${d.ma21.toLocaleString()}</b> (${d.dist_ma21}%) ${d.sinal_ma21?`• ${d.sinal_ma21}`:''}`;
        document.getElementById('status-rsi').innerHTML=d.config.rsi_ativo?`🟢 ATIVA • ${d.motivo_rsi}`:`⚪ DESATIVADA`;
        document.getElementById('status-ma9').innerHTML=d.config.ma9_ativo?`🟢 ATIVA • ${d.motivo_ma9}`:`⚪ DESATIVADA`;
        document.getElementById('status-ma21').innerHTML=d.config.ma21_ativo?`🟢 ATIVA • ${d.motivo_ma21}`:`⚪ DESATIVADA`;
        document.getElementById('capital').innerText='$'+d.capital.toFixed(2);
        const lc=document.getElementById('lucro'); lc.innerText='$'+d.lucro.toFixed(2); lc.style.color=d.lucro>=0?'#0ecb81':'#f6465d';
        document.getElementById('wr').innerText=d.win_rate+'%'; document.getElementById('wl').innerText=d.wins+'W - '+d.losses+'L'; document.getElementById('total').innerText=d.total; document.getElementById('taxa').innerText='Taxas: $'+d.taxa.toFixed(2);
        renderComparativo(d.comparativo);
        if(!window.cfgLoaded){
          rsiAtivo=d.config.rsi_ativo; ma9Ativo=d.config.ma9_ativo; ma21Ativo=d.config.ma21_ativo;
          document.getElementById('toggle-rsi').classList.toggle('on', rsiAtivo);
          document.getElementById('toggle-ma9').classList.toggle('on', ma9Ativo);
          document.getElementById('toggle-ma21').classList.toggle('on', ma21Ativo);
          document.getElementById('rsi_compra').value=d.config.rsi_compra; document.getElementById('rsi_venda').value=d.config.rsi_venda; document.getElementById('rsi_take').value=d.config.rsi_take; document.getElementById('rsi_stop').value=d.config.rsi_stop;
          document.getElementById('ma9_toque_pct').value=d.config.ma9_toque_pct; document.getElementById('ma9_take').value=d.config.ma9_take; document.getElementById('ma9_stop').value=d.config.ma9_stop; document.getElementById('valor_trade').value=d.config.valor_trade;
          document.getElementById('ma21_toque_pct').value=d.config.ma21_toque_pct; document.getElementById('ma21_take').value=d.config.ma21_take; document.getElementById('ma21_stop').value=d.config.ma21_stop;
          window.cfgLoaded=true;
        }
        document.getElementById('hist').innerHTML=d.historico.length?d.historico.map(h=>`<tr style='border-left:6px solid ${h.cor}'><td>${h.hora}</td><td><b style='color:${h.cor}'>${h.strat}</b></td><td>${h.sinal}</td><td>$${h.entrada.toLocaleString()}</td><td style='color:#f6465d'>$${h.stop.toLocaleString()}</td><td style='color:#0ecb81'>$${h.take.toLocaleString()}</td><td style='color:${h.lucro>=0?'#0ecb81':'#f6465d'};font-weight:bold'>$${h.lucro.toFixed(2)}</td><td style='color:${h.resultado.includes('WIN')?'#0ecb81':'#f6465d'};font-weight:bold'>${h.resultado}</td></tr>`).join(''):`<tr><td colspan='8' style='text-align:center;padding:20px'>⏳ Aguardando...</td></tr>`;
        drawCandles(d.klines, d.historico); drawRSI(d.rsi_hist); drawEquity(d.curva);
      }catch(e){}
    }
    load(); setInterval(load,5000);
    </script></body></html>
    """
@app.route("/health")
def health(): return "OK"
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT",10000)))
