import os, time, requests, random
from flask import Flask, jsonify, request
from datetime import datetime

app = Flask(__name__)
BASE_PUBLIC = "https://data-api.binance.vision"

# CONFIG EDITÁVEL PELO PAINEL - padrão = V4
config = {
    "rsi_compra": 30,
    "rsi_venda": 70,
    "take_pct": 1.5,
    "stop_pct": 2.0,
    "valor_trade": 10.0,
    "intervalo": "1m"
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
ultimo_trade = 0
klines_cache = {}

def pegar_dados_intervalo(intervalo):
    try:
        k = requests.get(f"{BASE_PUBLIC}/api/v3/klines?symbol=BTCUSDT&interval={intervalo}&limit=100", timeout=5).json()
        if isinstance(k, list) and len(k) > 14:
            return [{"t": int(x[0]), "o": float(x[1]), "h": float(x[2]), "l": float(x[3]), "c": float(x[4])} for x in k]
    except: pass
    return []

def pegar_dados():
    global preco_btc_atual, rsi_atual, status_binance, klines_cache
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
            ganhos = [max(0, closes[i]-closes[i-1]) for i in range(1,len(closes))]
            perdas = [max(0, closes[i-1]-closes[i]) for i in range(1,len(closes))]
            g14 = ganhos[-14:]; p14 = perdas[-14:]
            mg = sum(g14)/len(g14) if g14 else 0.01
            mp = sum(p14)/len(p14) if p14 else 0.01
            rs = mg/(mp if mp>0 else 0.001)
            rsi_atual = 100 - (100/(1+rs))
    except Exception as e:
        status_binance = f"Erro: {e}"

def rodar_bot():
    global capital, lucro_total, taxa_total, wins, losses, historico, ultimo_trade, curva_capital
    while True:
        try:
            pegar_dados()
            agora = time.time()
            if agora - ultimo_trade >= 30:
                sinal = None
                if rsi_atual < config["rsi_compra"]: sinal = "COMPRA"
                elif rsi_atual > config["rsi_venda"]: sinal = "VENDA"
                if sinal:
                    ultimo_trade = agora
                    entrada = preco_btc_atual
                    valor_trade = config["valor_trade"]
                    taxa = valor_trade * 0.001
                    ganhou = random.random() < 0.6
                    take_pct = config["take_pct"]/100
                    stop_pct = config["stop_pct"]/100
                    if sinal == "COMPRA":
                        stop = entrada * (1-stop_pct); take = entrada * (1+take_pct); saida = take if ganhou else stop
                    else:
                        stop = entrada * (1+stop_pct); take = entrada * (1-take_pct); saida = take if ganhou else stop
                    if ganhou:
                        lucro = valor_trade * take_pct
                        capital += lucro - taxa; lucro_total += lucro - taxa; wins += 1; res = "WIN ✅"
                    else:
                        perda = valor_trade * stop_pct
                        capital -= perda + taxa; lucro_total -= perda + taxa; losses += 1; res = "LOSS ❌"
                    taxa_total += taxa
                    historico.append({"hora": datetime.now().strftime("%H:%M:%S"), "sinal": sinal, "rsi": round(rsi_atual,1), "entrada": round(entrada,2), "saida": round(saida,2), "stop": round(stop,2), "take": round(take,2), "resultado": res, "capital": round(capital,2), "timestamp": int(agora*1000), "intervalo": config["intervalo"], "cfg": f"RSI {config['rsi_compra']}/{config['rsi_venda']} TP {config['take_pct']}% SL {config['stop_pct']}%"})
                    curva_capital.append({"hora": datetime.now().strftime("%H:%M:%S"), "capital": round(capital,2)})
                    if len(historico) > 30: del historico[0]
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
    return jsonify({"preco": preco_btc_atual, "rsi": round(rsi_atual,1), "capital": round(capital,2), "lucro": round(lucro_total,2), "taxa": round(taxa_total,2), "wins": wins, "losses": losses, "total": total, "win_rate": round(wr,1), "status": status_binance, "historico": historico[::-1], "klines": klines_cache.get(config["intervalo"], []), "curva": curva_capital, "intervalo": config["intervalo"], "config": config})

@app.route("/api/config", methods=["POST"])
def salvar_config():
    try:
        d = request.get_json()
        config["rsi_compra"] = float(d.get("rsi_compra", config["rsi_compra"]))
        config["rsi_venda"] = float(d.get("rsi_venda", config["rsi_venda"]))
        config["take_pct"] = float(d.get("take_pct", config["take_pct"]))
        config["stop_pct"] = float(d.get("stop_pct", config["stop_pct"]))
        config["valor_trade"] = float(d.get("valor_trade", config["valor_trade"]))
        return jsonify({"ok": True, "config": config})
    except Exception as e:
        return jsonify({"ok": False, "erro": str(e)})

@app.route("/")
def index():
    return """
    <html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>
    <title>TradeBot V7.3 Pro</title>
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
      .field input{width:100%;padding:10px;border-radius:8px;border:1px solid #444;background:#0b0e11;color:#fff;font-size:16px;font-weight:bold}
      .btn-save{width:100%;padding:12px;border:none;border-radius:10px;background:#0ecb81;color:#000;font-weight:800;font-size:15px;cursor:pointer;margin-top:10px}
      .preset{padding:6px 10px;border-radius:20px;border:1px solid #444;background:#2b3139;color:#fff;cursor:pointer;font-size:12px}
    </style></head><body>
    <div class='top'><h2 style='margin:0'>🤖 TradeBot <span class='badge'>V7.3 PRO</span></h2><span id='status'>Conectando...</span></div>

    <div class='card' style='border:2px solid #f0b90b'>
      <h3 style='margin:0 0 4px'>⚙️ Configurar Estratégia - Sem mexer no código!</h3>
      <p style='font-size:12px;opacity:.7;margin:0 0 10px'>Mude, clique em Salvar e o bot usa na próxima operação.</p>
      <div style='display:flex;gap:6px;flex-wrap:wrap;margin-bottom:10px'>
        <button class='preset' onclick="preset(30,70,1.5,2)">🛡️ Conservador (V4)</button>
        <button class='preset' onclick="preset(40,60,1.5,2)">⚡ Agressivo</button>
        <button class='preset' onclick="preset(35,65,2,1)">🎯 Ganho Maior</button>
        <button class='preset' onclick="preset(45,55,1,1)">🔥 Super Ativo</button>
      </div>
      <div class='cfg-grid'>
        <div class='field'><label>🟢 RSI COMPRA (abaixo de)</label><input id='rsi_compra' type='number' value='30'></div>
        <div class='field'><label>🔴 RSI VENDA (acima de)</label><input id='rsi_venda' type='number' value='70'></div>
        <div class='field'><label>✅ Take Profit % Ganho</label><input id='take_pct' type='number' step='0.1' value='1.5'></div>
        <div class='field'><label>🛑 Stop Loss % Perda</label><input id='stop_pct' type='number' step='0.1' value='2'></div>
        <div class='field'><label>💵 Valor do Trade ($)</label><input id='valor_trade' type='number' value='10'></div>
        <div class='field'><label>📊 Estratégia Atual</label><div id='cfg-atual' style='background:#0b0e11;border:1px solid #444;border-radius:8px;padding:10px;font-size:13px'>Carregando...</div></div>
      </div>
      <button class='btn-save' onclick="salvar()">💾 SALVAR ESTRATÉGIA</button>
      <div id='msg' style='text-align:center;margin-top:8px;font-weight:bold'></div>
    </div>

    <div class='card'><div style='opacity:.7;font-size:13px'>BTC/USDT • Binance Real • <span id='iv-label'>1m</span></div><div class='big' id='preco'>$ --</div><div id='rsi'>RSI: --</div></div>
    <div class='card'>
      <h3 style='margin:0 0 8px'>📈 Gráfico de Candles</h3>
      <div class='toolbar'>
        <span style='font-size:13px;opacity:.8'>Tempo:</span>
        <button class='btn active' onclick="setIntervalo('1m',this)">1m</button>
        <button class='btn' onclick="setIntervalo('5m',this)">5m</button>
        <button class='btn' onclick="setIntervalo('15m',this)">15m</button>
        <button class='btn' onclick="setIntervalo('1h',this)">1h</button>
      </div>
      <div class='toolbar'>
        <span style='font-size:13px;opacity:.8'>Médias:</span>
        <button class='ma-btn' id='ma9btn' style='color:#2962ff' onclick="toggleMA(9)">MA 9</button>
        <button class='ma-btn' id='ma21btn' style='color:#ff9800' onclick="toggleMA(21)">MA 21</button>
        <button class='ma-btn' id='ma50btn' style='color:#e040fb' onclick="toggleMA(50)">MA 50</button>
      </div>
      <canvas id='chart' height='300'></canvas>
    </div>
    <div class='grid'>
      <div class='box'><small>Capital</small><div class='big' id='capital'>$100</div></div>
      <div class='box'><small>Lucro Total</small><div class='big' id='lucro'>$0</div></div>
      <div class='box'><small>Win Rate</small><div class='big' id='wr'>0%</div><div id='wl' style='font-size:12px'>0W - 0L</div></div>
      <div class='box'><small>Operações</small><div class='big' id='total'>0</div><div id='taxa' style='font-size:12px'>Taxas: $0</div></div>
    </div>
    <div class='card'><h3 style='margin:0 0 8px'>💰 Curva do Capital</h3><canvas id='equity' height='120'></canvas></div>
    <div class='card'><h3 style='margin:0 0 8px'>📊 Histórico Completo</h3><table><thead><tr><th>Hora</th><th>TF</th><th>Sinal</th><th>RSI</th><th>Entrada</th><th>Saída</th><th>Stop</th><th>Take</th><th>Config Usada</th><th>Resultado</th><th>Capital</th></tr></thead><tbody id='hist'></tbody></table></div>
    <script>
    let intervalo='1m';
    let masAtivas={9:false,21:false,50:false};
    function preset(rc,rv,tp,sl){ document.getElementById('rsi_compra').value=rc; document.getElementById('rsi_venda').value=rv; document.getElementById('take_pct').value=tp; document.getElementById('stop_pct').value=sl; salvar(); }
    async function salvar(){
      const dados={rsi_compra:parseFloat(document.getElementById('rsi_compra').value), rsi_venda:parseFloat(document.getElementById('rsi_venda').value), take_pct:parseFloat(document.getElementById('take_pct').value), stop_pct:parseFloat(document.getElementById('stop_pct').value), valor_trade:parseFloat(document.getElementById('valor_trade').value)};
      const r=await fetch('/api/config',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(dados)});
      const j=await r.json();
      const m=document.getElementById('msg');
      if(j.ok){ m.style.color='#0ecb81'; m.innerText='✅ Estratégia salva! Próxima operação já usa a nova config.'; }
      else{ m.style.color='#f6465d'; m.innerText='Erro ao salvar'; }
      setTimeout(()=>m.innerText='',3000); load();
    }
    function setIntervalo(iv, el){ intervalo=iv; document.querySelectorAll('.btn').forEach(b=>b.classList.remove('active')); el.classList.add('active'); document.getElementById('iv-label').innerText=iv; load(); }
    function toggleMA(n){ masAtivas[n]=!masAtivas[n]; document.getElementById('ma'+n+'btn').classList.toggle('active', masAtivas[n]); load(); }
    function calcMA(klines, periodo){ let res=[]; for(let i=0;i<klines.length;i++){ if(i<periodo-1){res.push(null); continue;} let s=0; for(let j=i-periodo+1;j<=i;j++) s+=klines[j].c; res.push(s/periodo); } return res; }
    function drawCandles(klines, trades){
      const c=document.getElementById('chart'); const ctx=c.getContext('2d');
      const W=c.width=c.clientWidth*2, H=c.height=300*2; ctx.clearRect(0,0,W,H);
      if(!klines.length) return;
      let mn=Math.min(...klines.map(k=>k.l)), mx=Math.max(...klines.map(k=>k.h)); let pad=(mx-mn)*0.1||1; mn-=pad; mx+=pad;
      const bw=W/klines.length; const y=v=>H-((v-mn)/(mx-mn))*H;
      klines.forEach((k,i)=>{ const x=i*bw+bw/2; ctx.strokeStyle=k.c>=k.o?'#0ecb81':'#f6465d'; ctx.beginPath(); ctx.moveTo(x,y(k.h)); ctx.lineTo(x,y(k.l)); ctx.stroke(); ctx.fillStyle=ctx.strokeStyle; const top=Math.min(y(k.o),y(k.c)), h=Math.max(4,Math.abs(y(k.c)-y(k.o))); ctx.fillRect(x-bw*0.3, top, bw*0.6, h); });
      const cores={9:'#2962ff',21:'#ff9800',50:'#e040fb'};
      [9,21,50].forEach(p=>{ if(!masAtivas[p]) return; const ma=calcMA(klines,p); ctx.strokeStyle=cores[p]; ctx.lineWidth=3; ctx.beginPath(); let started=false; ma.forEach((v,i)=>{ if(v===null) return; const x=i*bw+bw/2; const yy=y(v); if(!started){ctx.moveTo(x,yy); started=true;} else ctx.lineTo(x,yy); }); ctx.stroke(); ctx.lineWidth=1; });
      trades.forEach(t=>{ if(t.intervalo!==intervalo) return; let idx=klines.findIndex(k=>Math.abs(k.t-t.timestamp)<60000); if(idx<0) idx=klines.length-1; const x=idx*bw+bw/2; const yy=y(t.entrada); ctx.fillStyle=t.sinal==='COMPRA'?'#0ecb81':'#f6465d'; ctx.beginPath(); ctx.moveTo(x,yy-18); ctx.lineTo(x-12,yy-38); ctx.lineTo(x+12,yy-38); ctx.closePath(); ctx.fill(); ctx.fillStyle='#fff'; ctx.font='bold 20px Arial'; ctx.textAlign='center'; ctx.fillText(t.sinal==='COMPRA'?'▲':'▼', x, yy-22); });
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
    async function load(){
      try{
        const r=await fetch('/api/dados?intervalo='+intervalo); const d=await r.json();
        document.getElementById('status').innerText=d.status;
        document.getElementById('preco').innerText='$'+d.preco.toLocaleString('en-US',{minimumFractionDigits:2});
        document.getElementById('rsi').innerHTML=`RSI (${d.intervalo}): <b>${d.rsi}</b> ${d.rsi<d.config.rsi_compra?'🟢 COMPRA':d.rsi>d.config.rsi_venda?'🔴 VENDA':'⚪ Aguardando'}`;
        document.getElementById('capital').innerText='$'+d.capital.toFixed(2);
        const lc=document.getElementById('lucro'); lc.innerText='$'+d.lucro.toFixed(2); lc.style.color=d.lucro>=0?'#0ecb81':'#f6465d';
        document.getElementById('wr').innerText=d.win_rate+'%';
        document.getElementById('wl').innerText=d.wins+'W - '+d.losses+'L';
        document.getElementById('total').innerText=d.total;
        document.getElementById('taxa').innerText='Taxas: $'+d.taxa.toFixed(2);
        document.getElementById('cfg-atual').innerText=`COMPRA < ${d.config.rsi_compra} • VENDA > ${d.config.rsi_venda} • Take ${d.config.take_pct}% • Stop ${d.config.stop_pct}% • Trade $${d.config.valor_trade}`;
        // Não sobrescreve os inputs enquanto você digita, só na primeira vez
        if(!window.cfgLoaded){ document.getElementById('rsi_compra').value=d.config.rsi_compra; document.getElementById('rsi_venda').value=d.config.rsi_venda; document.getElementById('take_pct').value=d.config.take_pct; document.getElementById('stop_pct').value=d.config.stop_pct; document.getElementById('valor_trade').value=d.config.valor_trade; window.cfgLoaded=true; }
        document.getElementById('hist').innerHTML=d.historico.length?d.historico.map(h=>`<tr><td>${h.hora}</td><td>${h.intervalo||'1m'}</td><td>${h.sinal}</td><td>${h.rsi}</td><td>$${h.entrada.toLocaleString()}</td><td>$${h.saida.toLocaleString()}</td><td style='color:#f6465d'>$${h.stop.toLocaleString()}</td><td style='color:#0ecb81'>$${h.take.toLocaleString()}</td><td style='font-size:11px'>${h.cfg||''}</td><td style='color:${h.resultado.includes('WIN')?'#0ecb81':'#f6465d'};font-weight:bold'>${h.resultado}</td><td>$${h.capital.toFixed(2)}</td></tr>`).join(''):`<tr><td colspan='11' style='text-align:center;padding:20px'>⏳ Aguardando sinal...</td></tr>`;
        drawCandles(d.klines, d.historico);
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
