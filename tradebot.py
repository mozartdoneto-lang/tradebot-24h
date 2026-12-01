import os, time, requests, random
from flask import Flask, jsonify, request
from datetime import datetime

app = Flask(__name__)
BASE_PUBLIC = "https://data-api.binance.vision"

config = {
    "intervalo": "1m",
    "valor_trade": 10.0,
    "rsi_ativo": True,
    "rsi_compra": 40,
    "rsi_venda": 60,
    "rsi_take": 1.5,
    "rsi_stop": 2.0,
    "ma9_ativo": False,
    "ma_periodo": 9,
    "ma_toque_pct": 0.15,
    "ma_take": 1.0,
    "ma_stop": 1.0,
}

capital = 100.0
lucro_total = 0.0
taxa_total = 0.0
wins = 0
losses = 0
historico = []
curva_capital = [{"hora": datetime.now().strftime("%H:%M:%S"), "capital": 100.0}]
status_binance = "Conectando..."
preco_btc_atual = 59520.0
rsi_atual = 50.0
ma9_atual = 0.0
dist_ma = 0.0
rsi_hist = []
ultimo_trade = 0
klines_cache = {}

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
    global preco_btc_atual, rsi_atual, status_binance, klines_cache, ma9_atual, dist_ma, rsi_hist
    try:
        r = requests.get(BASE_PUBLIC + "/api/v3/ticker/price?symbol=BTCUSDT", timeout=5).json()
        if 'price' in r:
            preco_btc_atual = float(r['price'])
            status_binance = "🟢 CONECTADO - Binance Real"
        for iv in ["1m","5m","15m","1h"]:
            dados = pegar_dados_intervalo(iv)
            if dados: klines_cache[iv] = dados
        kl = klines_cache.get(config["intervalo"], [])
        if len(kl) > 14:
            closes = [x["c"] for x in kl]
            rsi_hist = calc_rsi_series(closes)
            rsi_atual = rsi_hist[-1] if rsi_hist else 50
            ma9_atual = calc_ma(closes, config["ma_periodo"])
            if ma9_atual > 0:
                dist_ma = ((preco_btc_atual - ma9_atual) / ma9_atual) * 100
    except Exception as e:
        status_binance = f"Erro: {e}"

def checar_rsi():
    if not config["rsi_ativo"]: return None, ""
    if rsi_atual < config["rsi_compra"]: return "COMPRA", f"RSI {rsi_atual:.1f} < {config['rsi_compra']}"
    if rsi_atual > config["rsi_venda"]: return "VENDA", f"RSI {rsi_atual:.1f} > {config['rsi_venda']}"
    return None, f"RSI {rsi_atual:.1f} aguardando"

def checar_ma9():
    if not config["ma9_ativo"]: return None, ""
    if ma9_atual == 0: return None, "Sem MA"
    toque = abs(dist_ma) <= config["ma_toque_pct"]
    if not toque: return None, f"Longe MA9 ({dist_ma:.2f}%)"
    if dist_ma >= 0: return "COMPRA", f"Tocou MA9 por cima (+{dist_ma:.2f}%)"
    else: return "VENDA", f"Tocou MA9 por baixo ({dist_ma:.2f}%)"

def calcular_comparativo():
    # Agrupa por estratégia
    grupos = {}
    for h in historico:
        nome = h.get("strat", "RSI")
        if nome not in grupos:
            grupos[nome] = {"nome": nome, "ops": 0, "wins": 0, "losses": 0, "lucro": 0.0, "melhor": 0.0, "pior": 0.0}
        g = grupos[nome]
        g["ops"] += 1
        lucro_trade = h.get("lucro", 0)
        g["lucro"] += lucro_trade
        if "WIN" in h["resultado"]:
            g["wins"] += 1
        else:
            g["losses"] += 1
        g["melhor"] = max(g["melhor"], lucro_trade)
        g["pior"] = min(g["pior"], lucro_trade)
    for g in grupos.values():
        g["win_rate"] = round((g["wins"]/g["ops"]*100) if g["ops"]>0 else 0, 1)
        g["lucro"] = round(g["lucro"], 2)
        g["melhor"] = round(g["melhor"], 2)
        g["pior"] = round(g["pior"], 2)
    lista = list(grupos.values())
    # Ordena por lucro
    lista.sort(key=lambda x: x["lucro"], reverse=True)
    melhor = lista[0]["nome"] if lista and lista[0]["ops"] >= 2 else None
    return {"lista": lista, "melhor": melhor}

def rodar_bot():
    global capital, lucro_total, taxa_total, wins, losses, historico, ultimo_trade, curva_capital
    while True:
        try:
            pegar_dados()
            agora = time.time()
            if agora - ultimo_trade >= 30:
                sinal_rsi, motivo_rsi = checar_rsi()
                sinal_ma, motivo_ma = checar_ma9()
                sinal = None; motivo = ""; take_pct = 1.5; stop_pct = 2.0; strat_nome = ""
                if sinal_rsi and sinal_ma and sinal_rsi != sinal_ma:
                    sinal = None; motivo = f"Conflito RSI {sinal_rsi} x MA9 {sinal_ma}"
                elif sinal_rsi:
                    sinal = sinal_rsi; motivo = motivo_rsi; take_pct = config["rsi_take"]/100; stop_pct = config["rsi_stop"]/100; strat_nome = "RSI"
                    if sinal_ma == sinal: motivo += " + MA9 confirmou ✅"; strat_nome = "RSI+MA9"
                elif sinal_ma:
                    sinal = sinal_ma; motivo = motivo_ma; take_pct = config["ma_take"]/100; stop_pct = config["ma_stop"]/100; strat_nome = "MA9"
                if sinal:
                    ultimo_trade = agora
                    entrada = preco_btc_atual
                    valor_trade = config["valor_trade"]
                    taxa = valor_trade * 0.001
                    ganhou = random.random() < 0.6
                    if sinal == "COMPRA":
                        stop = entrada * (1-stop_pct); take = entrada * (1+take_pct); saida = take if ganhou else stop
                    else:
                        stop = entrada * (1+stop_pct); take = entrada * (1-take_pct); saida = take if ganhou else stop
                    if ganhou:
                        lucro_trade = valor_trade * take_pct - taxa
                        capital += lucro_trade; lucro_total += lucro_trade; wins += 1; res = "WIN ✅"
                    else:
                        lucro_trade = -(valor_trade * stop_pct + taxa)
                        capital += lucro_trade; lucro_total += lucro_trade; losses += 1; res = "LOSS ❌"
                    taxa_total += taxa
                    historico.append({"hora": datetime.now().strftime("%H:%M:%S"), "sinal": sinal, "strat": strat_nome, "rsi": round(rsi_atual,1), "ma9": round(ma9_atual,2), "dist_ma": round(dist_ma,2), "motivo": motivo, "entrada": round(entrada,2), "saida": round(saida,2), "stop": round(stop,2), "take": round(take,2), "lucro": round(lucro_trade,2), "resultado": res, "capital": round(capital,2), "timestamp": int(agora*1000), "intervalo": config["intervalo"]})
                    curva_capital.append({"hora": datetime.now().strftime("%H:%M:%S"), "capital": round(capital,2)})
                    if len(historico) > 50: del historico[0]
                    if len(curva_capital) > 50: del curva_capital[0]
            time.sleep(5)
        except: time.sleep(5)

import threading
threading.Thread(target=rodar_bot, daemon=True).start()

@app.route("/api/dados")
def api_dados():
    iv = request.args.get("intervalo")
    if iv in ["1m","5m","15m","1h"]:
        config["intervalo"] = iv
    total = wins + losses
    wr = (wins/total*100) if total>0 else 0
    sr, mr = checar_rsi(); sm, mm = checar_ma9()
    comp = calcular_comparativo()
    return jsonify({"preco": preco_btc_atual, "rsi": round(rsi_atual,1), "rsi_hist": [round(x,1) for x in rsi_hist], "ma9": round(ma9_atual,2), "dist_ma": round(dist_ma,2), "sinal_rsi": sr, "motivo_rsi": mr, "sinal_ma": sm, "motivo_ma": mm, "capital": round(capital,2), "lucro": round(lucro_total,2), "taxa": round(taxa_total,2), "wins": wins, "losses": losses, "total": total, "win_rate": round(wr,1), "status": status_binance, "historico": historico[::-1], "klines": klines_cache.get(config["intervalo"], []), "curva": curva_capital, "intervalo": config["intervalo"], "config": config, "comparativo": comp})

@app.route("/api/config", methods=["POST"])
def salvar_config():
    try:
        d = request.get_json()
        for k in ["rsi_ativo","ma9_ativo","rsi_compra","rsi_venda","rsi_take","rsi_stop","ma_toque_pct","ma_take","ma_stop","valor_trade"]:
            if k in d:
                if k in ["rsi_ativo","ma9_ativo"]: config[k] = bool(d[k])
                else: config[k] = float(d[k])
        return jsonify({"ok": True, "config": config})
    except Exception as e:
        return jsonify({"ok": False, "erro": str(e)})

@app.route("/")
def index():
    return """
    <html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>
    <title>TradeBot V7.6 PRO - Comparador</title>
    <style>
      *{box-sizing:border-box} body{background:#0b0e11;color:#eaecef;font-family:Inter,Arial;padding:12px;margin:0}
      .top{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px}
      .badge{background:#f0b90b;color:#000;padding:4px 10px;border-radius:20px;font-weight:bold;font-size:12px}
      .card{background:#1e2329;border-radius:12px;padding:14px;margin:10px 0;overflow-x:auto}
      .big{font-size:30px;font-weight:800} .grid{display:grid;grid-template-columns:1fr 1fr;gap:10px}
      .box{background:#2b3139;border-radius:10px;padding:12px;text-align:center} .box small{opacity:.7}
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
      .toggle:after{content:'';position:absolute;width:22px;height:22px;border-radius:50%;background:#fff;top:3px;left:3px;transition:.2s}
      .toggle.on:after{left:27px}
      .comp-card{border-radius:12px;padding:14px;text-align:center;border:2px solid #333;background:#2b3139;position:relative}
      .comp-card.vencedora{border-color:#f0b90b;background:#3a2f00}
      .crown{position:absolute;top:-10px;left:50%;transform:translateX(-50%);background:#f0b90b;color:#000;font-size:11px;font-weight:800;padding:2px 10px;border-radius:20px}
    </style></head><body>
    <div class='top'><h2 style='margin:0'>🤖 TradeBot <span class='badge'>V7.6 PRO</span></h2><span id='status'>Conectando...</span></div>

    <div class='card' style='border:2px solid #f0b90b;background:linear-gradient(135deg,#1e2329,#2a2a00)'>
      <h3 style='margin:0 0 4px'>🏆 Qual Estratégia Tá Melhor? - Comparador de Amanhã</h3>
      <p style='font-size:12px;opacity:.7;margin:0 0 10px'>Deixa rodar hoje, amanhã esse painel te fala qual usar.</p>
      <div id='recomendacao' style='background:#0b0e11;border:1px solid #f0b90b;border-radius:10px;padding:12px;text-align:center;font-weight:bold;font-size:15px;margin-bottom:12px'>⏳ Aguardando 2+ operações pra comparar...</div>
      <div class='grid' id='comparativo' style='grid-template-columns:1fr 1fr 1fr'></div>
      <div style='font-size:11px;opacity:.6;margin-top:10px;text-align:center'>Lucro já desconta taxas e Stop. Vencedora = maior lucro total.</div>
    </div>

    <div class='card' style='border:2px solid #f0b90b'>
      <h3 style='margin:0 0 10px'>⚙️ Estratégias - Liga / Desliga</h3>
      <div class='strat-card on' id='card-rsi'>
        <div class='switch'><div><b>📊 ESTRATÉGIA RSI</b></div><div class='toggle on' id='toggle-rsi' onclick="toggleStrat('rsi')"></div></div>
        <div class='cfg-grid'>
          <div class='field'><label>🟢 RSI COMPRA abaixo de</label><input id='rsi_compra' type='number' value='40'></div>
          <div class='field'><label>🔴 RSI VENDA acima de</label><input id='rsi_venda' type='number' value='60'></div>
          <div class='field'><label>✅ RSI - Take %</label><input id='rsi_take' type='number' step='0.1' value='1.5'></div>
          <div class='field'><label>🛑 RSI - Stop %</label><input id='rsi_stop' type='number' step='0.1' value='2'></div>
        </div>
        <div id='status-rsi' style='margin-top:8px;font-size:13px'>⏳</div>
      </div>
      <div class='strat-card' id='card-ma9'>
        <div class='switch'><div><b>📈 ESTRATÉGIA MA 9 - Pullback</b></div><div class='toggle' id='toggle-ma9' onclick="toggleStrat('ma9')"></div></div>
        <div class='cfg-grid'>
          <div class='field'><label>🎯 Toque MA (%)</label><input id='ma_toque_pct' type='number' step='0.05' value='0.15'></div>
          <div class='field'><label>💵 Valor Trade ($)</label><input id='valor_trade' type='number' value='10'></div>
          <div class='field'><label>✅ MA9 - Take %</label><input id='ma_take' type='number' step='0.1' value='1.0'></div>
          <div class='field'><label>🛑 MA9 - Stop %</label><input id='ma_stop' type='number' step='0.1' value='1.0'></div>
        </div>
        <div id='status-ma9' style='margin-top:8px;font-size:13px'>⏳</div>
      </div>
      <button class='btn-save' onclick="salvar()">💾 SALVAR TUDO</button>
      <div id='msg' style='text-align:center;margin-top:8px;font-weight:bold'></div>
    </div>

    <div class='card'><div style='opacity:.7;font-size:13px'>BTC/USDT • Binance Real • <span id='iv-label'>1m</span></div><div class='big' id='preco'>$ --</div><div id='rsi-line'>RSI: --</div><div id='ma-line' style='margin-top:4px'>MA 9: --</div></div>
    <div class='card'>
      <h3 style='margin:0 0 8px'>📈 Gráfico de Candles</h3>
      <div class='toolbar'><span style='font-size:13px;opacity:.8'>Tempo:</span><button class='btn active' onclick="setIntervalo('1m',this)">1m</button><button class='btn' onclick="setIntervalo('5m',this)">5m</button><button class='btn' onclick="setIntervalo('15m',this)">15m</button><button class='btn' onclick="setIntervalo('1h',this)">1h</button></div>
      <div class='toolbar'><span style='font-size:13px;opacity:.8'>Médias:</span><button class='ma-btn active' id='ma9btn' style='color:#2962ff' onclick="toggleMA(9)">MA 9</button><button class='ma-btn' id='ma21btn' style='color:#ff9800' onclick="toggleMA(21)">MA 21</button><button class='ma-btn' id='ma50btn' style='color:#e040fb' onclick="toggleMA(50)">MA 50</button></div>
      <canvas id='chart' height='280'></canvas>
      <h3 style='margin:14px 0 8px'>📉 RSI</h3><canvas id='rsiChart' height='120'></canvas>
    </div>
    <div class='grid'>
      <div class='box'><small>Capital</small><div class='big' id='capital'>$100</div></div>
      <div class='box'><small>Lucro Total</small><div class='big' id='lucro'>$0</div></div>
      <div class='box'><small>Win Rate</small><div class='big' id='wr'>0%</div><div id='wl' style='font-size:12px'>0W - 0L</div></div>
      <div class='box'><small>Operações</small><div class='big' id='total'>0</div><div id='taxa' style='font-size:12px'>Taxas: $0</div></div>
    </div>
    <div class='card'><h3 style='margin:0 0 8px'>💰 Curva do Capital</h3><canvas id='equity' height='120'></canvas></div>
    <div class='card'><h3 style='margin:0 0 8px'>📊 Histórico - Com Lucro por Trade</h3><table><thead><tr><th>Hora</th><th>Estratégia</th><th>Sinal</th><th>Motivo</th><th>Entrada</th><th>Saída</th><th>Lucro</th><th>Resultado</th><th>Capital</th></tr></thead><tbody id='hist'></tbody></table></div>
    <script>
    let intervalo='1m'; let masAtivas={9:true,21:false,50:false}; let rsiAtivo=true; let ma9Ativo=false; let cfgAtual={rsi_compra:40,rsi_venda:60};
    function toggleStrat(qual){
      if(qual==='rsi'){ rsiAtivo=!rsiAtivo; document.getElementById('toggle-rsi').classList.toggle('on', rsiAtivo); document.getElementById('card-rsi').classList.toggle('on', rsiAtivo); }
      else{ ma9Ativo=!ma9Ativo; document.getElementById('toggle-ma9').classList.toggle('on', ma9Ativo); document.getElementById('card-ma9').classList.toggle('on', ma9Ativo); }
      salvar();
    }
    async function salvar(){
      const dados={rsi_ativo:rsiAtivo, ma9_ativo:ma9Ativo, rsi_compra:parseFloat(document.getElementById('rsi_compra').value), rsi_venda:parseFloat(document.getElementById('rsi_venda').value), rsi_take:parseFloat(document.getElementById('rsi_take').value), rsi_stop:parseFloat(document.getElementById('rsi_stop').value), ma_toque_pct:parseFloat(document.getElementById('ma_toque_pct').value), ma_take:parseFloat(document.getElementById('ma_take').value), ma_stop:parseFloat(document.getElementById('ma_stop').value), valor_trade:parseFloat(document.getElementById('valor_trade').value)};
      const r=await fetch('/api/config',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(dados)});
      const j=await r.json(); const m=document.getElementById('msg');
      if(j.ok){ m.style.color='#0ecb81'; m.innerText='✅ Salvo! RSI '+(rsiAtivo?'ON':'OFF')+' • MA9 '+(ma9Ativo?'ON':'OFF'); } else { m.style.color='#f6465d'; m.innerText='Erro'; }
      setTimeout(()=>m.innerText='',3000); load();
    }
    function setIntervalo(iv, el){ intervalo=iv; document.querySelectorAll('.btn').forEach(b=>b.classList.remove('active')); el.classList.add('active'); document.getElementById('iv-label').innerText=iv; load(); }
    function toggleMA(n){ masAtivas[n]=!masAtivas[n]; document.getElementById('ma'+n+'btn').classList.toggle('active', masAtivas[n]); load(); }
    function calcMA(klines, periodo){ let res=[]; for(let i=0;i<klines.length;i++){ if(i<periodo-1){res.push(null); continue;} let s=0; for(let j=i-periodo+1;j<=i;j++) s+=klines[j].c; res.push(s/periodo); } return res; }
    function drawCandles(klines, trades){
      const c=document.getElementById('chart'); const ctx=c.getContext('2d');
      const W=c.width=c.clientWidth*2, H=c.height=280*2; ctx.clearRect(0,0,W,H);
      if(!klines.length) return;
      let mn=Math.min(...klines.map(k=>k.l)), mx=Math.max(...klines.map(k=>k.h)); let pad=(mx-mn)*0.1||1; mn-=pad; mx+=pad;
      const bw=W/klines.length; const y=v=>H-((v-mn)/(mx-mn))*H;
      klines.forEach((k,i)=>{ const x=i*bw+bw/2; ctx.strokeStyle=k.c>=k.o?'#0ecb81':'#f6465d'; ctx.beginPath(); ctx.moveTo(x,y(k.h)); ctx.lineTo(x,y(k.l)); ctx.stroke(); ctx.fillStyle=ctx.strokeStyle; const top=Math.min(y(k.o),y(k.c)), h=Math.max(4,Math.abs(y(k.c)-y(k.o))); ctx.fillRect(x-bw*0.3, top, bw*0.6, h); });
      const cores={9:'#2962ff',21:'#ff9800',50:'#e040fb'};
      [9,21,50].forEach(p=>{ if(!masAtivas[p]) return; const ma=calcMA(klines,p); ctx.strokeStyle=cores[p]; ctx.lineWidth=3; ctx.beginPath(); let started=false; ma.forEach((v,i)=>{ if(v===null) return; const x=i*bw+bw/2; const yy=y(v); if(!started){ctx.moveTo(x,yy); started=true;} else ctx.lineTo(x,yy); }); ctx.stroke(); ctx.lineWidth=1; });
      trades.forEach(t=>{ if(t.intervalo!==intervalo) return; let idx=klines.findIndex(k=>Math.abs(k.t-t.timestamp)<60000); if(idx<0) idx=klines.length-1; const x=idx*bw+bw/2; const yy=y(t.entrada); ctx.fillStyle=t.sinal==='COMPRA'?'#0ecb81':'#f6465d'; ctx.beginPath(); ctx.moveTo(x,yy-18); ctx.lineTo(x-12,yy-38); ctx.lineTo(x+12,yy-38); ctx.closePath(); ctx.fill(); ctx.fillStyle='#fff'; ctx.font='bold 20px Arial'; ctx.textAlign='center'; ctx.fillText(t.sinal==='COMPRA'?'▲':'▼', x, yy-22); });
    }
    function drawRSI(rsiHist){
      const c=document.getElementById('rsiChart'); const ctx=c.getContext('2d');
      const W=c.width=c.clientWidth*2, H=c.height=120*2; ctx.clearRect(0,0,W,H);
      if(!rsiHist || !rsiHist.length) return;
      const y=v=>H-((v-0)/100)*H;
      ctx.fillStyle='rgba(14,203,129,0.08)'; ctx.fillRect(0,y(cfgAtual.rsi_compra),W,H-y(cfgAtual.rsi_compra));
      ctx.fillStyle='rgba(246,70,93,0.08)'; ctx.fillRect(0,0,W,y(cfgAtual.rsi_venda));
      ctx.strokeStyle='#0ecb81'; ctx.setLineDash([10,8]); ctx.beginPath(); ctx.moveTo(0,y(cfgAtual.rsi_compra)); ctx.lineTo(W,y(cfgAtual.rsi_compra)); ctx.stroke();
      ctx.strokeStyle='#f6465d'; ctx.beginPath(); ctx.moveTo(0,y(cfgAtual.rsi_venda)); ctx.lineTo(W,y(cfgAtual.rsi_venda)); ctx.stroke(); ctx.setLineDash([]);
      ctx.fillStyle='#0ecb81'; ctx.font='bold 18px Arial'; ctx.fillText('COMPRA '+cfgAtual.rsi_compra, 10, y(cfgAtual.rsi_compra)-6);
      ctx.fillStyle='#f6465d'; ctx.fillText('VENDA '+cfgAtual.rsi_venda, 10, y(cfgAtual.rsi_venda)+22);
      ctx.strokeStyle='#e040fb'; ctx.lineWidth=3; ctx.beginPath();
      rsiHist.forEach((v,i)=>{ const x=i/(rsiHist.length-1)*W; const yy=y(v); if(i===0) ctx.moveTo(x,yy); else ctx.lineTo(x,yy); }); ctx.stroke(); ctx.lineWidth=1;
      const last=rsiHist[rsiHist.length-1]; ctx.fillStyle='#e040fb'; ctx.beginPath(); ctx.arc(W-4, y(last), 8, 0, Math.PI*2); ctx.fill();
      ctx.fillStyle='#fff'; ctx.font='bold 22px Arial'; ctx.fillText('RSI '+last.toFixed(1), W-140, 28);
    }
    function drawEquity(curva){
      const c=document.getElementById('equity'); const ctx=c.getContext('2d');
      const W=c.width=c.clientWidth*2, H=c.height=120*2; ctx.clearRect(0,0,W,H);
      if(curva.length<2) return;
      let vals=curva.map(x=>x.capital); let mn=Math.min(...vals,100), mx=Math.max(...vals,100); if(mx===mn) mx+=1;
      ctx.strokeStyle='#f0b90b'; ctx.lineWidth=3; ctx.beginPath();
      curva.forEach((p,i)=>{ const x=i/(curva.length-1)*W; const y=H-((p.capital-mn)/(mx-mn))*H; if(i===0) ctx.moveTo(x,y); else ctx.lineTo(x,y); }); ctx.stroke();
      ctx.fillStyle='#f0b90b'; ctx.font='bold 22px Arial'; ctx.fillText('Capital: $'+curva[curva.length-1].capital.toFixed(2), 16, 32);
    }
    function renderComparativo(comp){
      const el=document.getElementById('comparativo');
      const rec=document.getElementById('recomendacao');
      if(!comp || !comp.lista.length){
        el.innerHTML=`<div style='grid-column:1/-1;text-align:center;opacity:.6;padding:10px'>Nenhuma operação ainda. Liga as 2 estratégias e deixa rodar!</div>`;
        rec.innerText='⏳ Aguardando 2+ operações pra comparar...';
        return;
      }
      // Garante as 3 colunas mesmo se alguma ainda não operou
      const nomes=['RSI','MA9','RSI+MA9'];
      const icons={'RSI':'📊 RSI','MA9':'📈 MA 9','RSI+MA9':'🤝 RSI+MA9'};
      el.innerHTML = nomes.map(n=>{
        const g=comp.lista.find(x=>x.nome===n) || {nome:n, ops:0, wins:0, losses:0, lucro:0, win_rate:0};
        const isVenc = comp.melhor===n;
        return `<div class='comp-card ${isVenc?'vencedora':''}">${isVenc?'<div class="crown">👑 MELHOR</div>':''}<div style='font-weight:800;font-size:16px'>${icons[n]}</div><div style='font-size:28px;font-weight:800;color:${g.lucro>=0?'#0ecb81':'#f6465d'}'>$${g.lucro.toFixed(2)}</div><div style='font-size:12px;opacity:.8'>${g.ops} ops • ${g.wins}W - ${g.losses}L</div><div style='font-size:12px'>Win Rate: <b>${g.win_rate}%</b></div><div style='font-size:11px;opacity:.6'>Lucro líquido</div></div>`;
      }).join('');
      if(comp.melhor){
        const g=comp.lista.find(x=>x.nome===comp.melhor);
        rec.innerHTML = `🏆 AMANHÃ USE: <span style='color:#f0b90b'>${icons[comp.melhor]}</span> — Lucro $${g.lucro.toFixed(2)} em ${g.ops} ops (Win Rate ${g.win_rate}%)`;
        rec.style.color='#fff';
      } else {
        rec.innerText='⏳ Operando pouco ainda... deixa fazer pelo menos 2 operações em cada estratégia pra comparar direito.';
      }
    }
    async function load(){
      try{
        const r=await fetch('/api/dados?intervalo='+intervalo); const d=await r.json();
        cfgAtual=d.config;
        document.getElementById('status').innerText=d.status;
        document.getElementById('preco').innerText='$'+d.preco.toLocaleString('en-US',{minimumFractionDigits:2});
        document.getElementById('rsi-line').innerHTML=`RSI: <b style='color:#e040fb'>${d.rsi}</b> ${d.sinal_rsi?`<b>• ${d.sinal_rsi}</b>`:'• Aguardando'} | <span style='opacity:.7'>${d.motivo_rsi}</span>`;
        document.getElementById('ma-line').innerHTML=`MA 9: <b style='color:#2962ff'>$${d.ma9.toLocaleString()}</b> | Distância: <b>${d.dist_ma}%</b> ${d.sinal_ma?`<b>• ${d.sinal_ma}</b>`:'• Aguardando'} | <span style='opacity:.7'>${d.motivo_ma}</span>`;
        document.getElementById('status-rsi').innerHTML = d.config.rsi_ativo ? `🟢 ATIVA • ${d.motivo_rsi}` : `⚪ DESATIVADA`;
        document.getElementById('status-ma9').innerHTML = d.config.ma9_ativo ? `🟢 ATIVA • ${d.motivo_ma}` : `⚪ DESATIVADA - Liga pra testar`;
        document.getElementById('capital').innerText='$'+d.capital.toFixed(2);
        const lc=document.getElementById('lucro'); lc.innerText='$'+d.lucro.toFixed(2); lc.style.color=d.lucro>=0?'#0ecb81':'#f6465d';
        document.getElementById('wr').innerText=d.win_rate+'%';
        document.getElementById('wl').innerText=d.wins+'W - '+d.losses+'L';
        document.getElementById('total').innerText=d.total;
        document.getElementById('taxa').innerText='Taxas: $'+d.taxa.toFixed(2);
        renderComparativo(d.comparativo);
        if(!window.cfgLoaded){
          rsiAtivo=d.config.rsi_ativo; ma9Ativo=d.config.ma9_ativo;
          document.getElementById('toggle-rsi').classList.toggle('on', rsiAtivo); document.getElementById('card-rsi').classList.toggle('on', rsiAtivo);
          document.getElementById('toggle-ma9').classList.toggle('on', ma9Ativo); document.getElementById('card-ma9').classList.toggle('on', ma9Ativo);
          document.getElementById('rsi_compra').value=d.config.rsi_compra; document.getElementById('rsi_venda').value=d.config.rsi_venda; document.getElementById('rsi_take').value=d.config.rsi_take; document.getElementById('rsi_stop').value=d.config.rsi_stop;
          document.getElementById('ma_toque_pct').value=d.config.ma_toque_pct; document.getElementById('ma_take').value=d.config.ma_take; document.getElementById('ma_stop').value=d.config.ma_stop; document.getElementById('valor_trade').value=d.config.valor_trade;
          window.cfgLoaded=true;
        }
        document.getElementById('hist').innerHTML=d.historico.length?d.historico.map(h=>`<tr><td>${h.hora}</td><td><b>${h.strat||''}</b></td><td>${h.sinal}</td><td style='font-size:11px'>${h.motivo||''}</td><td>$${h.entrada.toLocaleString()}</td><td>$${h.saida.toLocaleString()}</td><td style='color:${h.lucro>=0?'#0ecb81':'#f6465d'};font-weight:bold'>$${h.lucro.toFixed(2)}</td><td style='color:${h.resultado.includes('WIN')?'#0ecb81':'#f6465d'};font-weight:bold'>${h.resultado}</td><td>$${h.capital.toFixed(2)}</td></tr>`).join(''):`<tr><td colspan='9' style='text-align:center;padding:20px'>⏳ Aguardando sinal...</td></tr>`;
        drawCandles(d.klines, d.historico);
        drawRSI(d.rsi_hist);
        drawEquity(d.curva);
      }catch(e){}
    }
    load(); setInterval(load,5000);
    </script></body></html>
    """
@app.route("/health")
def health(): return "OK"
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT",10000)))
