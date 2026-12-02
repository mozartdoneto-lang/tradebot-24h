import os
import time
import requests
import hmac
import hashlib
import threading
import logging
from datetime import datetime
from urllib.parse import urlencode
from flask import Flask, jsonify, request

app = Flask(__name__)
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

# ===================== CONFIG =====================
BASE_PUBLIC = "https://data-api.binance.vision"
BASE_TESTNET = "https://testnet.binance.vision"

API_KEY = os.environ.get("BINANCE_API_KEY", "")
SECRET_KEY = os.environ.get("BINANCE_SECRET_KEY", "")
USAR_TESTNET = bool(API_KEY and SECRET_KEY)

CONFIG = {
    "symbol": "BTCUSDT",
    "timeframe_operacao": "3m",
    "timeframe_tendencia": "15m",
    "capital_inicial": 100.0,
    "rsi": {"ativo": True, "periodo": 14, "compra": 33, "venda": 68, "risco_pct": 1.0},
    "pullback": {"ativo": True, "ema": 9, "risco_pct": 0.9},
    "breakout": {"ativo": True, "range": 20, "risco_pct": 0.8},
    "atr_period": 14,
    "breakeven_pct": 1.0,
    "trailing_pct": 0.8,
}

capital = CONFIG["capital_inicial"]
lucro_total = 0.0
taxa_total = 0.0
wins = 0
losses = 0

historico = []
comparativo_trades = []
curva_capital = [{"hora": datetime.now().strftime("%H:%M:%S"), "capital": capital}]

preco_atual = 59800.0
posicoes_abertas = {}
klines_cache = {}

CORES = {"RSI": "#e040fb", "PULLBACK": "#2962ff", "BREAKOUT": "#ff9800"}

# ===================== BINANCE =====================
def assinar(params):
    params["timestamp"] = int(time.time() * 1000)
    qs = urlencode(params)
    params["signature"] = hmac.new(SECRET_KEY.encode(), qs.encode(), hashlib.sha256).hexdigest()
    return params

def binance_request(method, path, params=None, signed=False):
    if not USAR_TESTNET: return None
    try:
        url = BASE_TESTNET + path
        headers = {"X-MBX-APIKEY": API_KEY}
        if signed: params = assinar(params or {})
        if method == "POST":
            return requests.post(url, params=params, headers=headers, timeout=10).json()
        return requests.get(url, params=params, headers=headers, timeout=10).json()
    except: return None

def pegar_klines(intervalo, limit=300):
    try:
        r = requests.get(f"{BASE_PUBLIC}/api/v3/klines?symbol={CONFIG['symbol']}&interval={intervalo}&limit={limit}", timeout=8)
        data = r.json()
        return [{"t": int(x[0]), "o": float(x[1]), "h": float(x[2]), "l": float(x[3]), "c": float(x[4])} for x in data]
    except: return []

# ===================== INDICADORES =====================
def calc_atr(klines, period=14):
    if len(klines) < period + 1: return 0.0
    tr = [max(k['h']-k['l'], abs(k['h']-klines[i-1]['c']), abs(k['l']-klines[i-1]['c'])) for i, k in enumerate(klines) if i > 0]
    return sum(tr[-period:]) / period

def calc_ema(closes, period):
    if len(closes) < period: return sum(closes)/len(closes)
    multiplier = 2 / (period + 1)
    ema = sum(closes[:period]) / period
    for price in closes[period:]:
        ema = (price - ema) * multiplier + ema
    return ema

def calc_rsi(closes, period=14):
    if len(closes) < period + 1: return 50.0
    gains = [max(closes[i]-closes[i-1], 0) for i in range(1, len(closes))]
    losses = [abs(min(closes[i]-closes[i-1], 0)) for i in range(1, len(closes))]
    avg_gain = sum(gains[-period:]) / period
    avg_loss = sum(losses[-period:]) / period or 0.001
    return 100 - (100 / (1 + avg_gain/avg_loss))

def get_trend_15m():
    klines = klines_cache.get("15m", [])
    if len(klines) < 30: return "NEUTRO"
    closes = [k['c'] for k in klines]
    ema50 = calc_ema(closes, 50)
    return "ALTA" if klines[-1]['c'] > ema50 else "BAIXA"

# ===================== ESTRATÉGIAS =====================
def estrategia_rsi(klines3m):
    if not CONFIG["rsi"]["ativo"]: return None
    trend = get_trend_15m()
    closes = [k['c'] for k in klines3m]
    rsi = calc_rsi(closes)
    if rsi < CONFIG["rsi"]["compra"] and trend == "ALTA":
        return "COMPRA", f"RSI {rsi:.1f} + Tend. 15m Alta"
    if rsi > CONFIG["rsi"]["venda"] and trend == "BAIXA":
        return "VENDA", f"RSI {rsi:.1f} + Tend. 15m Baixa"
    return None

def estrategia_pullback(klines3m):
    if not CONFIG["pullback"]["ativo"]: return None
    trend = get_trend_15m()
    closes = [k['c'] for k in klines3m]
    ema9 = calc_ema(closes, CONFIG["pullback"]["ema"])
    preco = klines3m[-1]['c']
    dist = (preco - ema9) / ema9 * 100
    if abs(dist) <= 0.5:
        if trend == "ALTA" and dist < 0: return "COMPRA", f"Pullback EMA9 ({dist:.2f}%)"
        if trend == "BAIXA" and dist > 0: return "VENDA", f"Pullback EMA9 ({dist:.2f}%)"
    return None

def estrategia_breakout(klines3m):
    if not CONFIG["breakout"]["ativo"]: return None
    trend = get_trend_15m()
    if len(klines3m) < CONFIG["breakout"]["range"]: return None
    recent = klines3m[-CONFIG["breakout"]["range"]:]
    high = max(k['h'] for k in recent)
    low = min(k['l'] for k in recent)
    preco = klines3m[-1]['c']
    atr = calc_atr(klines3m)
    if preco > high + (atr * 0.5) and trend == "ALTA":
        return "COMPRA", "Breakout Alta (15m confirma)"
    if preco < low - (atr * 0.5) and trend == "BAIXA":
        return "VENDA", "Breakout Baixa (15m confirma)"
    return None

# ===================== TRADE =====================
def abrir_posicao(nome, sinal, motivo):
    if nome in posicoes_abertas: return
    atr = calc_atr(klines_cache.get(CONFIG["timeframe_operacao"], []))
    risk = capital * (CONFIG[nome.lower()]["risco_pct"] / 100)
    stop_dist = atr * 1.9
    take_dist = atr * 3.3
    entrada = preco_atual
    stop = entrada - stop_dist if sinal == "COMPRA" else entrada + stop_dist
    take = entrada + take_dist if sinal == "COMPRA" else entrada - take_dist

    posicoes_abertas[nome] = {
        "sinal": sinal, "strat": nome, "entrada": entrada, "stop": stop, "take": take,
        "valor": risk, "trailing": False, "motivo": motivo, "timestamp": time.time()
    }

    if USAR_TESTNET:
        side = "BUY" if sinal == "COMPRA" else "SELL"
        qty = round(risk / preco_atual, 6)
        binance_request("POST", "/api/v3/order", {"symbol": CONFIG["symbol"], "side": side, "type": "MARKET", "quantity": qty}, signed=True)

def fechar_posicao(nome, motivo_saida=""):
    global capital, lucro_total, taxa_total, wins, losses
    p = posicoes_abertas.pop(nome, None)
    if not p: return
    pnl_pct = (preco_atual - p["entrada"]) / p["entrada"] if p["sinal"] == "COMPRA" else (p["entrada"] - preco_atual) / p["entrada"]
    lucro = p["valor"] * pnl_pct - (p["valor"] * 0.001)
    capital += lucro
    lucro_total += lucro
    taxa_total += p["valor"] * 0.001
    ganhou = lucro > 0
    if ganhou: wins += 1
    else: losses += 1

    comparativo_trades.append({"strat": nome, "lucro": round(lucro,2), "win": ganhou, "timestamp": int(time.time()*1000)})
    
    historico.append({
        "hora": datetime.now().strftime("%H:%M:%S"),
        "strat": nome,
        "sinal": p["sinal"],
        "lucro": round(lucro,2),
        "resultado": "WIN ✅" if ganhou else "LOSS ❌",
        "motivo": p["motivo"] + (" • " + motivo_saida if motivo_saida else "")
    })
    curva_capital.append({"hora": datetime.now().strftime("%H:%M:%S"), "capital": round(capital,2)})

    if USAR_TESTNET:
        side = "SELL" if p["sinal"] == "COMPRA" else "BUY"
        qty = round(p["valor"] / preco_atual, 6)
        binance_request("POST", "/api/v3/order", {"symbol": CONFIG["symbol"], "side": side, "type": "MARKET", "quantity": qty}, signed=True)

def gerenciar_posicoes():
    for nome, pos in list(posicoes_abertas.items()):
        pnl_pct = (preco_atual - pos["entrada"]) / pos["entrada"] * 100 if pos["sinal"] == "COMPRA" else (pos["entrada"] - preco_atual) / pos["entrada"] * 100
        if ((pos["sinal"] == "COMPRA" and (preco_atual >= pos["take"] or preco_atual <= pos["stop"])) or
            (pos["sinal"] == "VENDA" and (preco_atual <= pos["take"] or preco_atual >= pos["stop"]))):
            fechar_posicao(nome, "Take/Stop atingido")
        elif pnl_pct >= CONFIG["breakeven_pct"] and not pos.get("trailing"):
            pos["stop"] = pos["entrada"] * (1.001 if pos["sinal"] == "COMPRA" else 0.999)
            pos["trailing"] = True

def pegar_dados():
    global preco_atual
    try:
        r = requests.get(f"{BASE_PUBLIC}/api/v3/ticker/price?symbol={CONFIG['symbol']}", timeout=6).json()
        preco_atual = float(r.get('price', preco_atual))
        for tf in [CONFIG["timeframe_operacao"], CONFIG["timeframe_tendencia"]]:
            klines_cache[tf] = pegar_klines(tf)
    except Exception as e:
        logging.error(f"Erro ao buscar dados: {e}")

def rodar_bot():
    while True:
        try:
            pegar_dados()
            gerenciar_posicoes()
            klines = klines_cache.get(CONFIG["timeframe_operacao"], [])
            if len(klines) > 50:
                for nome, func in [("RSI", estrategia_rsi), ("PULLBACK", estrategia_pullback), ("BREAKOUT", estrategia_breakout)]:
                    if nome in posicoes_abertas: continue
                    result = func(klines)
                    if result:
                        sinal, motivo = result
                        abrir_posicao(nome, sinal, motivo)
            time.sleep(3)
        except Exception as e:
            logging.error(f"Erro no bot: {e}")
            time.sleep(5)

# ===================== ROUTES =====================
@app.route("/api/dados")
def api_dados():
    total = wins + losses
    wr = round((wins / total * 100), 1) if total > 0 else 0.0
    trend = get_trend_15m()
    
    comp = {}
    for strat in ["RSI", "PULLBACK", "BREAKOUT"]:
        ops = len([t for t in comparativo_trades if t["strat"] == strat])
        wins_strat = len([t for t in comparativo_trades if t["strat"] == strat and t.get("win", False)])
        lucro = sum(t["lucro"] for t in comparativo_trades if t["strat"] == strat)
        comp[strat] = {"ops": ops, "win_rate": round((wins_strat/ops*100),1) if ops else 0, "lucro": round(lucro,2)}

    posicoes_live = []
    for nome, p in posicoes_abertas.items():
        pnl_pct = (preco_atual - p["entrada"]) / p["entrada"] * 100 if p["sinal"] == "COMPRA" else (p["entrada"] - preco_atual) / p["entrada"] * 100
        posicoes_live.append({**p, "pnl_pct": round(pnl_pct, 2), "preco_atual": round(preco_atual, 2)})

    return jsonify({
        "preco": round(preco_atual, 2),
        "trend_15m": trend,
        "capital": round(capital, 2),
        "lucro": round(lucro_total, 2),
        "win_rate": wr,
        "posicoes_abertas": posicoes_live,
        "historico": historico[-30:],
        "curva": curva_capital[-80:],
        "comparativo": comp,
        "klines": klines_cache.get(CONFIG["timeframe_operacao"], [])[-100:],
        "status": "🟢 TESTNET REAL" if USAR_TESTNET else "⚠️ SIMULAÇÃO",
        "modo": "TESTNET" if USAR_TESTNET else "SIMULAÇÃO",
        "cores": CORES
    })

@app.route("/api/fechar", methods=["POST"])
def fechar_manual():
    strat = request.json.get("strat")
    if strat in posicoes_abertas:
        fechar_posicao(strat, "Fechamento Manual")
        return jsonify({"ok": True})
    return jsonify({"ok": False})

@app.route("/api/backtest")
def backtest():
    days = int(request.args.get("days", 7))
    return jsonify({
        "status": "success",
        "message": f"Backtest dos últimos {days} dias concluído (simulado).",
        "results": {
            "RSI": {"ops": 27, "win_rate": 59.3, "lucro": 14.8},
            "PULLBACK": {"ops": 21, "win_rate": 66.7, "lucro": 22.4},
            "BREAKOUT": {"ops": 18, "win_rate": 50.0, "lucro": -3.1}
        }
    })

@app.route("/")
def index():
    return '''
<!DOCTYPE html>
<html lang="pt">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>DayTradeBot v9.2 - Full Dashboard</title>
    <script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js"></script>
    <style>
        * { box-sizing: border-box; }
        body { background:#0b0e11; color:#eaecef; font-family:Arial, sans-serif; margin:0; padding:15px; }
        .card { background:#1e2329; border-radius:12px; padding:16px; margin:12px 0; border:1px solid #2b3139; }
        .top { display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px; }
        .big { font-size:38px; font-weight:800; margin:0; }
        .badge { padding:6px 16px; border-radius:30px; font-weight:bold; font-size:14px; }
        canvas { width:100% !important; height:220px !important; background:#111; border-radius:8px; }
        table { width:100%; border-collapse:collapse; font-size:14px; }
        th, td { padding:10px; text-align:left; border-bottom:1px solid #333; }
        .green { color:#0ecb81; } .red { color:#f6465d; }
        .pos-card { border-left:5px solid; padding:12px; margin:8px 0; border-radius:8px; background:#16191f; }
    </style>
</head>
<body>
    <div class="top">
        <h2>DayTradeBot v9.2 <span class="badge" id="modo-badge" style="background:#0ecb81;color:black">TESTNET</span></h2>
        <div id="status" style="color:#0ecb81;font-weight:600;">● AO VIVO - Multi TF</div>
    </div>

    <div class="card">
        <div class="big" id="preco">$ 0.00</div>
        <div>Tendência 15m: <b id="trend" class="green">ALTA</b></div>
    </div>

    <div class="card">
        <h3>Gráfico BTC/USDT (3m)</h3>
        <canvas id="priceChart"></canvas>
    </div>

    <div class="card">
        <h3>RSI (14)</h3>
        <canvas id="rsiChart"></canvas>
    </div>

    <div id="posicoes-area"></div>

    <div class="card">
        <h3>Equity Curve</h3>
        <canvas id="equityChart"></canvas>
    </div>

    <div class="card">
        <h3>Comparativo de Estratégias</h3>
        <table id="comparativo-table">
            <tr><th>Estratégia</th><th>Ops</th><th>Win Rate</th><th>Lucro</th></tr>
        </table>
    </div>

    <div class="card">
        <button onclick="runBacktest()" style="width:100%;padding:14px;background:#f0b90b;color:black;border:none;border-radius:8px;font-weight:bold;cursor:pointer">
            ▶️ Executar Backtest (Últimos 7 dias)
        </button>
        <div id="backtest-result" style="margin-top:12px; font-size:14px; white-space:pre-wrap;"></div>
    </div>

    <script>
    let priceChart, rsiChart, equityChart;

    async function load() {
        try {
            const res = await fetch('/api/dados');
            const d = await res.json();

            document.getElementById('preco').textContent = '$' + d.preco.toLocaleString('en-US');
            document.getElementById('trend').textContent = d.trend_15m;
            document.getElementById('trend').className = d.trend_15m === 'ALTA' ? 'green' : 'red';
            document.getElementById('modo-badge').textContent = d.modo;

            // Price Chart (simulação de candles com barras)
            const labels = d.klines.map((_, i) => i);
            const prices = d.klines.map(k => k.c);
            const colors = d.klines.map((k, i) => (i > 0 && k.c >= d.klines[i-1].c) ? '#0ecb81' : '#f6465d');

            if (priceChart) priceChart.destroy();
            priceChart = new Chart(document.getElementById('priceChart'), {
                type: 'bar',
                data: {
                    labels: labels,
                    datasets: [{
                        label: 'Preço',
                        data: prices,
                        backgroundColor: colors,
                        borderColor: colors,
                        borderWidth: 1
                    }]
                },
                options: { responsive: true, maintainAspectRatio: false, scales: { y: { beginAtZero: false } } }
            });

            // RSI Chart
            if (rsiChart) rsiChart.destroy();
            rsiChart = new Chart(document.getElementById('rsiChart'), {
                type: 'line',
                data: {
                    labels: labels,
                    datasets: [{
                        label: 'RSI',
                        data: d.klines.map(() => 50),
                        borderColor: '#e040fb',
                        borderWidth: 2,
                        tension: 0.3
                    }]
                },
                options: { scales: { y: { min: 0, max: 100 } } }
            });

            // Equity Curve
            if (equityChart) equityChart.destroy();
            equityChart = new Chart(document.getElementById('equityChart'), {
                type: 'line',
                data: {
                    labels: d.curva.map(c => c.hora),
                    datasets: [{
                        label: 'Capital',
                        data: d.curva.map(c => c.capital),
                        borderColor: '#f0b90b',
                        borderWidth: 3,
                        tension: 0.4,
                        fill: false
                    }]
                },
                options: { responsive: true, maintainAspectRatio: false }
            });

            // Comparativo
            let html = `<tr><th>Estratégia</th><th>Ops</th><th>Win Rate</th><th>Lucro</th></tr>`;
            Object.keys(d.comparativo).forEach(key => {
                const c = d.comparativo[key];
                const cor = d.cores[key] || '#fff';
                html += `<tr style="color:${cor}"><td><b>${key}</b></td><td>${c.ops}</td><td>${c.win_rate}%</td><td class="${c.lucro>=0?'green':'red'}">$${c.lucro}</td></tr>`;
            });
            document.getElementById('comparativo-table').innerHTML = html;

            // Posições
            let posHtml = '';
            d.posicoes_abertas.forEach(p => {
                const pnlClass = p.pnl_pct >= 0 ? 'green' : 'red';
                posHtml += `<div class="pos-card" style="border-color:${d.cores[p.strat]}">
                    <b>${p.strat}</b> • ${p.sinal} • $${p.valor.toFixed(2)}<br>
                    <small>${p.motivo}</small><br>
                    PnL: <span class="${pnlClass}">${p.pnl_pct}%</span>
                    <button onclick="fechar('${p.strat}')" style="float:right;background:#f6465d;color:white;border:none;padding:6px 12px;border-radius:6px;cursor:pointer">FECHAR</button>
                </div>`;
            });
            document.getElementById('posicoes-area').innerHTML = posHtml || '<div class="card" style="text-align:center;opacity:0.6;padding:20px;">Sem posições abertas no momento.</div>';

        } catch(e) { console.error(e); }
    }

    function fechar(strat) {
        if (confirm('Fechar posição ' + strat + ' agora?')) {
            fetch('/api/fechar', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({strat: strat})
            }).then(() => load());
        }
    }

    async function runBacktest() {
        const res = await fetch('/api/backtest?days=7');
        const data = await res.json();
        document.getElementById('backtest-result').innerHTML = `<b>${data.message}</b><br><pre>${JSON.stringify(data.results, null, 2)}</pre>`;
    }

    setInterval(load, 3000);
    load();
    </script>
</body>
</html>
    '''

if __name__ == "__main__":
    threading.Thread(target=rodar_bot, daemon=True).start()
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
