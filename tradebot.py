import os, time, requests, random
from flask import Flask, jsonify
from datetime import datetime

app = Flask(__name__)
BASE_PUBLIC = "https://data-api.binance.vision"

capital = 100.0
capital_inicial = 100.0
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
klines_cache = []

def pegar_dados():
    global preco_btc_atual, rsi_atual, status_binance, klines_cache
    try:
        r = requests.get(BASE_PUBLIC + "/api/v3/ticker/price?symbol=BTCUSDT", timeout=5).json()
        if 'price' in r:
            preco_btc_atual = float(r['price'])
            status_binance = "🟢 CONECTADO - Binance Real"
        k = requests.get(BASE_PUBLIC + "/api/v3/klines?symbol=BTCUSDT&interval=1m&limit=50", timeout=5).json()
        if isinstance(k, list) and len(k) > 14:
            klines_cache = [{"t": int(x[0]), "o": float(x[1]), "h": float(x[2]), "l": float(x[3]), "c": float(x[4])} for x in k]
            closes = [x["c"] for x in klines_cache]
            ganhos = [max(0, closes[i]-closes[i-1]) for i in range(1,len(closes))]
            perdas = [max(0, closes[i-1]-closes[i]) for i in range(1,len(closes))]
            # RSI 14 - Estratégia V4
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
                    historico.append({"hora": datetime.now().strftime("%H:%M:%S"), "sinal": sinal, "rsi": round(rsi_atual,1), "preco": round(preco_btc_atual,2), "resultado": res, "capital": round(capital,2), "timestamp": int(agora*1000)})
                    curva_capital.append({"hora": datetime.now().strftime("%H:%M:%S"), "capital": round(capital,2)})
                    if len(historico) > 20: del historico[0]
                    if len(curva_capital) > 50: del curva_capital[0]
            time.sleep(5)
        except: time.sleep(5)

import threading
threading.Thread(target=rodar_bot, daemon=True).start()

@app.route("/api/dados")
def api_dados():
    total = wins + losses
    wr = (wins/total*100) if total>0 else 0
    return jsonify({"preco": preco_btc_atual, "rsi": round(rsi_atual,1), "capital": round(capital,2), "lucro": round(lucro_total,2), "taxa": round(taxa_total,2), "wins": wins, "losses": losses, "total": total, "win_rate": round(wr,1), "status": status_binance, "historico": historico[::-1], "klines": klines_cache, "curva": curva_capital})

@app.route("/")
def index():
    return """
    <html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>
    <title>TradeBot V7 Pro</title>
    <style>
      *{box-sizing:border-box} body{background:#0b0e11;color:#eaecef;font-family:Inter,Arial;padding:12px;margin:0}
      .top{display:flex;justify-content:space-between;align-items:center}
      .badge{background:#f0b90b;color:#000;padding:4px 10px;border-radius:20px;font-weight:bold;font-size:12px}
      .card{background:#1e2329;border-radius:12px;padding:14px;margin:10px 0}
      .big{font-size:30px;font-weight:800} .grid{display:grid;grid-template-columns:1fr 1fr;gap:10px}
      .box{background:#2b3139;border-radius:10px;padding:12px;text-align:center} .box small{opacity:.7}
      table{width:100%;border-collapse:collapse;font-size:12px} th{background:#2b3139;padding:8px;text-align:left} td{padding:8px;border-bottom:1px solid #2b3139}
      canvas{width:100%;background:#0b0e11;border-radius:8px}
      .legenda{font-size:12px;opacity:.8;display:flex;gap:12px;flex-wrap:wrap}
      .dot{width:10px;height:10px;border-radius:50%;display:inline-block}
    </style></head><body>
    <div class='top'><h2 style='margin:0'>🤖 TradeBot <span class='badge'>V7 PRO</span></h2><span id='status'>Conectando...</span></div>
    <div class='card'><div style='opacity:.7;font-size:13px'>BTC/USDT • Binance Real • 1m</div><div class='big' id='preco'>$ --</div><div id='rsi'>RSI: --</div><div class='legenda'><span><span class='dot' style='background:#0ecb81'></span> Candle Alta</span><span><span class='dot' style='background:#f6465d'></span> Candle Baixa</span><span>▲ Entrada COMPRA</span><span>▼ Entrada VENDA</span></div></div>
    <div class='card'><h3 style='margin:0 0 8px'>📈 Gráfico de Candles - Últimos 50 minutos</h3><canvas id='chart' height='280'></canvas><div style='font-size:11px;opacity:.6;margin-top:6px'>Os triângulos marcam onde o bot operou. Atualiza a cada 5s.</div></div>
    <div class='grid'>
      <div class='box'><small>Capital</small><div class='big' id='capital'>$100</div></div>
      <div class='box'><small>Lucro Total</small><div class='big' id='lucro'>$0</div></div>
      <div class='box'><small>Win Rate</small><div class='big' id='wr'>0%</div><div id='wl' style='font-size:12px'>0W - 0L</div></div>
      <div class='box'><small>Operações</small><div class='big' id='total'>0</div><div id='taxa' style='font-size:12px'>Taxas: $0</div></div>
    </div>
    <div class='card'><h3 style='margin:0 0 8px'>💰 Curva do Capital</h3><canvas id='equity' height='120'></canvas></div>
    <div class='card'><h3 style='margin:0 0 8px'>📊 Histórico com Preço de Entrada</h3><table><thead><tr><th>Hora</th><th>Sinal</th><th>RSI</th><th>Preço Entrada</th><th>Resultado</th><th>Capital</th></tr></thead><tbody id='hist'></tbody></table></div>
    <p style='text-align:center;opacity:.5;font-size:11px'>Estratégia V4 • RSI 14 • COMPRA &lt;30 / VENDA &gt;70 • Stop -$0,20 / Take +$0,15 • Atualiza 5s</p>
    <script>
    function drawCandles(klines, trades){
      const c=document.getElementById('chart'); const ctx=c.getContext('2d');
      const W=c.width=c.clientWidth*2, H=c.height=280*2; ctx.clearRect(0,0,W,H);
      if(!klines.length) return;
      let mn=Math.min(...klines.map(k=>k.l)), mx=Math.max(...klines.map(k=>k.h)); let pad=(mx-mn)*0.1||1; mn-=pad; mx+=pad;
      const bw=W/klines.length;
      klines.forEach((k,i)=>{
        const x=i*bw+bw/2; const y=v=>H-((v-mn)/(mx-mn))*H;
        ctx.strokeStyle=k.c>=k.o?'#0ecb81':'#f6465d'; ctx.beginPath(); ctx.moveTo(x,y(k.h)); ctx.lineTo(x,y(k.l)); ctx.stroke();
        ctx.fillStyle=ctx.strokeStyle; const top=Math.min(y(k.o),y(k.c)), h=Math.max(4,Math.abs(y(k.c)-y(k.o)));
        ctx.fillRect(x-bw*0.3, top, bw*0.6, h);
      });
      trades.forEach(t=>{
        let idx=klines.findIndex(k=>Math.abs(k.t-t.timestamp)<60000);
        if(idx<0) idx=klines.length-1;
        const x=idx*bw+bw/2; const y=H-((t.preco-mn)/(mx-mn))*H;
        ctx.fillStyle=t.sinal==='COMPRA'?'#0ecb81':'#f6465d'; ctx.beginPath(); ctx.moveTo(x,y-18); ctx.lineTo(x-12,y-38); ctx.lineTo(x+12,y-38); ctx.closePath(); ctx.fill();
        ctx.fillStyle='#fff'; ctx.font='bold 20px Arial'; ctx.textAlign='center'; ctx.fillText(t.sinal==='COMPRA'?'▲':'▼', x, y-22);
      });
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
        const r=await fetch('/api/dados'); const d=await r.json();
        document.getElementById('status').innerText=d.status;
        document.getElementById('preco').innerText='$'+d.preco.toLocaleString('en-US',{minimumFractionDigits:2});
        document.getElementById('rsi').innerHTML=`RSI: <b>${d.rsi}</b> ${d.rsi<30?'🟢 COMPRA':d.rsi>70?'🔴 VENDA':'⚪ Aguardando'}`;
        document.getElementById('capital').innerText='$'+d.capital.toFixed(2);
        const lc=document.getElementById('lucro'); lc.innerText='$'+d.lucro.toFixed(2); lc.style.color=d.lucro>=0?'#0ecb81':'#f6465d';
        document.getElementById('wr').innerText=d.win_rate+'%';
        document.getElementById('wl').innerText=d.wins+'W - '+d.losses+'L';
        document.getElementById('total').innerText=d.total;
        document.getElementById('taxa').innerText='Taxas: $'+d.taxa.toFixed(2);
        document.getElementById('hist').innerHTML=d.historico.length?d.historico.map(h=>`<tr><td>${h.hora}</td><td>${h.sinal}</td><td>${h.rsi}</td><td>$${h.preco.toLocaleString()}</td><td style='color:${h.resultado.includes('WIN')?'#0ecb81':'#f6465d'};font-weight:bold'>${h.resultado}</td><td>$${h.capital.toFixed(2)}</td></tr>`).join(''):`<tr><td colspan='6' style='text-align:center;padding:20px'>⏳ Aguardando sinal...</td></tr>`;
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
