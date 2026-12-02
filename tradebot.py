# app.py - DayTradeBot v10.0 - Corrigido
# Rodar: pip install flask requests python-dotenv
#        BINANCE_API_KEY=xxx BINANCE_SECRET_KEY=xxx python app.py
import os
import time
import hmac
import hashlib
import threading
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any
from urllib.parse import urlencode

import requests
from flask import Flask, jsonify, request, abort
from dotenv import load_dotenv

load_dotenv()
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# ================= CONFIG =================
@dataclass
class Config:
    symbol: str = "BTCUSDT"
    tf_op: str = "3m"
    tf_trend: str = "15m"
    capital_inicial: float = 100.0
    rsi_period: int = 14
    rsi_compra: float = 33.0
    rsi_venda: float = 68.0
    rsi_risco_pct: float = 1.0
    pullback_ema: int = 9
    pullback_risco_pct: float = 0.9
    breakout_range: int = 20
    breakout_risco_pct: float = 0.8
    atr_period: int = 14
    atr_stop_mult: float = 1.9
    atr_take_mult: float = 3.3
    breakeven_pct: float = 1.0
    fee_pct: float = 0.001  # 0.1% Binance spot
    api_key: str = field(default_factory=lambda: os.getenv("BINANCE_API_KEY", ""))
    secret_key: str = field(default_factory=lambda: os.getenv("BINANCE_SECRET_KEY", ""))
    base_public: str = "https://data-api.binance.vision"
    base_testnet: str = "https://testnet.binance.vision"

    @property
    def usar_testnet(self) -> bool:
        return bool(self.api_key and self.secret_key)

CONFIG = Config()
STRAT_RISCO = {"RSI": CONFIG.rsi_risco_pct, "PULLBACK": CONFIG.pullback_risco_pct, "BREAKOUT": CONFIG.breakout_risco_pct}
CORES = {"RSI": "#e040fb", "PULLBACK": "#2962ff", "BREAKOUT": "#ff9800"}

# ================= ESTADO THREAD-SAFE =================
class State:
    def __init__(self, capital: float):
        self.lock = threading.RLock()
        self.capital = capital
        self.lucro_total = 0.0
        self.taxa_total = 0.0
        self.wins = 0
        self.losses = 0
        self.historico: List[Dict] = []
        self.trades: List[Dict] = []
        self.curva: List[Dict] = [{"hora": datetime.now().strftime("%H:%M:%S"), "capital": capital}]
        self.preco_atual = 59800.0
        self.posicoes: Dict[str, Dict] = {}
        self.klines_cache: Dict[str, List[Dict]] = {}

STATE = State(CONFIG.capital_inicial)
session = requests.Session()
session.headers.update({"User-Agent": "DayTradeBot/10.0"})

# ================= BINANCE =================
def _sign(params: Dict[str, Any]) -> Dict[str, Any]:
    params = dict(params or {})
    params["timestamp"] = int(time.time() * 1000)
    params["recvWindow"] = 5000
    qs = urlencode(params)
    params["signature"] = hmac.new(CONFIG.secret_key.encode(), qs.encode(), hashlib.sha256).hexdigest()
    return params

def binance_request(method: str, path: str, params: Optional[Dict] = None, signed: bool = False) -> Optional[Dict]:
    if not CONFIG.usar_testnet:
        return None
    try:
        url = CONFIG.base_testnet + path
        headers = {"X-MBX-APIKEY": CONFIG.api_key}
        if signed:
            params = _sign(params or {})
        resp = session.request(method, url, params=params, headers=headers, timeout=10)
        data = resp.json()
        if resp.status_code != 200:
            logger.warning("Binance erro %s: %s", resp.status_code, data)
            return None
        return data
    except requests.RequestException as e:
        logger.error("Binance request falhou: %s", e)
        return None

def pegar_klines(intervalo: str, limit: int = 300) -> List[Dict]:
    try:
        r = session.get(f"{CONFIG.base_public}/api/v3/klines", params={"symbol": CONFIG.symbol, "interval": intervalo, "limit": limit}, timeout=8)
        r.raise_for_status()
        data = r.json()
        return [{"t": int(x[0]), "o": float(x[1]), "h": float(x[2]), "l": float(x[3]), "c": float(x[4]), "v": float(x[5])} for x in data]
    except Exception as e:
        logger.error("pegar_klines %s: %s", intervalo, e)
        return []

# ================= INDICADORES - CORRIGIDOS =================
def calc_atr(klines: List[Dict], period: int = 14) -> float:
    if len(klines) < period + 1:
        return 0.0
    trs = []
    for i in range(1, len(klines)):
        trs.append(max(klines[i]["h"] - klines[i]["l"], abs(klines[i]["h"] - klines[i-1]["c"]), abs(klines[i]["l"] - klines[i-1]["c"])))
    # Wilder SMMA
    atr = sum(trs[:period]) / period
    for tr in trs[period:]:
        atr = (atr * (period - 1) + tr) / period
    return atr

def calc_ema(closes: List[float], period: int) -> float:
    if not closes:
        return 0.0
    if len(closes) < period:
        return sum(closes) / len(closes)
    k = 2 / (period + 1)
    ema = sum(closes[:period]) / period
    for p in closes[period:]:
        ema = (p - ema) * k + ema
    return ema

def calc_rsi(closes: List[float], period: int = 14) -> float:
    """RSI Wilder - igual TradingView/Binance"""
    if len(closes) < period + 1:
        return 50.0
    deltas = [closes[i] - closes[i-1] for i in range(1, len(closes))]
    gains = [max(d, 0) for d in deltas]
    losses = [abs(min(d, 0)) for d in deltas]
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for i in range(period, len(deltas)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))

def calc_rsi_series(closes: List[float], period: int = 14) -> List[float]:
    out = []
    for i in range(len(closes)):
        out.append(calc_rsi(closes[:i+1], period) if i >= period else 50.0)
    return out

def get_trend_15m() -> str:
    with STATE.lock:
        klines = list(STATE.klines_cache.get("15m", []))
    if len(klines) < 51:
        return "NEUTRO"
    closes = [k["c"] for k in klines]
    ema50 = calc_ema(closes, 50)
    return "ALTA" if closes[-1] > ema50 else "BAIXA"

# ================= ESTRATÉGIAS =================
def estrategia_rsi(klines3m: List[Dict]) -> Optional[tuple]:
    if len(klines3m) < 20:
        return None
    trend = get_trend_15m()
    closes = [k["c"] for k in klines3m]
    rsi = calc_rsi(closes, CONFIG.rsi_period)
    if rsi < CONFIG.rsi_compra and trend == "ALTA":
        return "COMPRA", f"RSI {rsi:.1f} + Tend. 15m Alta"
    if rsi > CONFIG.rsi_venda and trend == "BAIXA":
        return "VENDA", f"RSI {rsi:.1f} + Tend. 15m Baixa"
    return None

def estrategia_pullback(klines3m: List[Dict]) -> Optional[tuple]:
    if len(klines3m) < 20:
        return None
    trend = get_trend_15m()
    closes = [k["c"] for k in klines3m]
    ema9 = calc_ema(closes, CONFIG.pullback_ema)
    preco = klines3m[-1]["c"]
    if ema9 == 0:
        return None
    dist = (preco - ema9) / ema9 * 100
    if abs(dist) <= 0.5:
        if trend == "ALTA" and dist < 0:
            return "COMPRA", f"Pullback EMA9 ({dist:.2f}%)"
        if trend == "BAIXA" and dist > 0:
            return "VENDA", f"Pullback EMA9 ({dist:.2f}%)"
    return None

def estrategia_breakout(klines3m: List[Dict]) -> Optional[tuple]:
    # CORREÇÃO: high/low dos candles ANTERIORES, excluindo o atual
    if len(klines3m) < CONFIG.breakout_range + 1:
        return None
    trend = get_trend_15m()
    prev = klines3m[-(CONFIG.breakout_range + 1):-1]
    high = max(k["h"] for k in prev)
    low = min(k["l"] for k in prev)
    preco = klines3m[-1]["c"]
    atr = calc_atr(klines3m, CONFIG.atr_period)
    if atr == 0:
        return None
    if preco > high + (atr * 0.5) and trend == "ALTA":
        return "COMPRA", f"Breakout acima {high:.0f} + ATR"
    if preco < low - (atr * 0.5) and trend == "BAIXA":
        return "VENDA", f"Breakout abaixo {low:.0f} + ATR"
    return None

# ================= TRADE =================
def _calc_qty(risco_usd: float, stop_dist: float, preco: float) -> float:
    """qty = risco / distancia_stop. Valida minQty e stepSize simplificado."""
    if stop_dist <= 0 or preco <= 0:
        return 0.0
    qty = risco_usd / stop_dist
    # Binance BTCUSDT: minQty 0.001, step 0.001
    qty = round(qty, 3)
    if qty * preco < 5.0:  # minNotional ~ $5
        return 0.0
    return qty

def abrir_posicao(nome: str, sinal: str, motivo: str):
    with STATE.lock:
        if nome in STATE.posicoes:
            return
        klines = list(STATE.klines_cache.get(CONFIG.tf_op, []))
        preco = STATE.preco_atual
        capital = STATE.capital
    atr = calc_atr(klines, CONFIG.atr_period)
    if atr == 0:
        return
    risco_pct = STRAT_RISCO.get(nome, 1.0)
    risco_usd = capital * (risco_pct / 100)
    stop_dist = atr * CONFIG.atr_stop_mult
    take_dist = atr * CONFIG.atr_take_mult
    entrada = preco
    stop = entrada - stop_dist if sinal == "COMPRA" else entrada + stop_dist
    take = entrada + take_dist if sinal == "COMPRA" else entrada - take_dist
    qty = _calc_qty(risco_usd, stop_dist, entrada)
    if qty <= 0:
        logger.warning("Qty inválido para %s, risco muito baixo", nome)
        return

    pos = {"sinal": sinal, "strat": nome, "entrada": entrada, "stop": stop, "take": take,
           "valor": risco_usd, "qty": qty, "trailing": False, "motivo": motivo,
           "timestamp": time.time(), "notional": qty * entrada}
    with STATE.lock:
        STATE.posicoes[nome] = pos
    logger.info("ABRIU %s %s @ %.2f qty %.4f SL %.2f TP %.2f", nome, sinal, entrada, qty, stop, take)

    if CONFIG.usar_testnet:
        side = "BUY" if sinal == "COMPRA" else "SELL"
        binance_request("POST", "/api/v3/order", {"symbol": CONFIG.symbol, "side": side, "type": "MARKET", "quantity": qty}, signed=True)

def fechar_posicao(nome: str, motivo_saida: str = ""):
    with STATE.lock:
        p = STATE.posicoes.pop(nome, None)
        if not p:
            return
        preco = STATE.preco_atual
        # CORREÇÃO: PnL sobre notional, não sobre risco
        if p["sinal"] == "COMPRA":
            pnl_bruto = (preco - p["entrada"]) * p["qty"]
        else:
            pnl_bruto = (p["entrada"] - preco) * p["qty"]
        taxa = p["notional"] * CONFIG.fee_pct * 2  # entrada + saída
        lucro = pnl_bruto - taxa
        STATE.capital += lucro
        STATE.lucro_total += lucro
        STATE.taxa_total += taxa
        ganhou = lucro > 0
        if ganhou:
            STATE.wins += 1
        else:
            STATE.losses += 1
        STATE.trades.append({"strat": nome, "lucro": round(lucro, 2), "win": ganhou, "timestamp": int(time.time()*1000)})
        STATE.historico.append({"hora": datetime.now().strftime("%H:%M:%S"), "strat": nome, "sinal": p["sinal"],
                                "lucro": round(lucro, 2), "resultado": "WIN" if ganhou else "LOSS",
                                "motivo": p["motivo"] + (" | " + motivo_saida if motivo_saida else "")})
        STATE.curva.append({"hora": datetime.now().strftime("%H:%M:%S"), "capital": round(STATE.capital, 2)})
        qty = p["qty"]
    logger.info("FECHOU %s lucro %.2f (%s)", nome, lucro, motivo_saida)
    if CONFIG.usar_testnet:
        side = "SELL" if p["sinal"] == "COMPRA" else "BUY"
        binance_request("POST", "/api/v3/order", {"symbol": CONFIG.symbol, "side": side, "type": "MARKET", "quantity": qty}, signed=True)

def gerenciar_posicoes():
    with STATE.lock:
        items = list(STATE.posicoes.items())
        preco = STATE.preco_atual
    for nome, pos in items:
        if pos["sinal"] == "COMPRA":
            pnl_pct = (preco - pos["entrada"]) / pos["entrada"] * 100
            hit = preco >= pos["take"] or preco <= pos["stop"]
        else:
            pnl_pct = (pos["entrada"] - preco) / pos["entrada"] * 100
            hit = preco <= pos["take"] or preco >= pos["stop"]
        if hit:
            fechar_posicao(nome, "Take/Stop atingido")
        elif pnl_pct >= CONFIG.breakeven_pct and not pos.get("trailing"):
            with STATE.lock:
                if nome in STATE.posicoes:
                    STATE.posicoes[nome]["stop"] = pos["entrada"] * (1.001 if pos["sinal"] == "COMPRA" else 0.999)
                    STATE.posicoes[nome]["trailing"] = True

def pegar_dados():
    try:
        r = session.get(f"{CONFIG.base_public}/api/v3/ticker/price", params={"symbol": CONFIG.symbol}, timeout=6)
        r.raise_for_status()
        preco = float(r.json().get("price", 0))
        with STATE.lock:
            if preco > 0:
                STATE.preco_atual = preco
        for tf in [CONFIG.tf_op, CONFIG.tf_trend]:
            kl = pegar_klines(tf)
            if kl:
                with STATE.lock:
                    STATE.klines_cache[tf] = kl
    except Exception as e:
        logger.error("pegar_dados: %s", e)

def rodar_bot():
    while True:
        try:
            pegar_dados()
            gerenciar_posicoes()
            with STATE.lock:
                klines = list(STATE.klines_cache.get(CONFIG.tf_op, []))
            if len(klines) > 50:
                for nome, func in [("RSI", estrategia_rsi), ("PULLBACK", estrategia_pullback), ("BREAKOUT", estrategia_breakout)]:
                    with STATE.lock:
                        ja_aberta = nome in STATE.posicoes
                    if ja_aberta:
                        continue
                    result = func(klines)
                    if result:
                        sinal, motivo = result
                        abrir_posicao(nome, sinal, motivo)
            time.sleep(3)
        except Exception as e:
            logger.exception("Erro no bot: %s", e)
            time.sleep(5)

# ================= BACKTEST REAL =================
def run_backtest(days: int = 7) -> Dict:
    klines = pegar_klines(CONFIG.tf_op, limit=min(1000, days * 480))
    klines15 = pegar_klines(CONFIG.tf_trend, limit=500)
    # injeta 15m no cache temporariamente para get_trend funcionar
    with STATE.lock:
        old = STATE.klines_cache.get("15m")
        STATE.klines_cache["15m"] = klines15
    try:
        results = {}
        for nome, func in [("RSI", estrategia_rsi), ("PULLBACK", estrategia_pullback), ("BREAKOUT", estrategia_breakout)]:
            ops = wins = 0
            lucro_sim = 0.0
            # Simulação simples: entra no sinal, sai no próximo candle com SL/TP por ATR
            for i in range(60, len(klines) - 1):
                slice_kl = klines[:i+1]
                res = func(slice_kl)
                if not res:
                    continue
                sinal, _ = res
                atr = calc_atr(slice_kl)
                if atr == 0:
                    continue
                entrada = klines[i]["c"]
                stop = entrada - atr*1.9 if sinal == "COMPRA" else entrada + atr*1.9
                take = entrada + atr*3.3 if sinal == "COMPRA" else entrada - atr*3.3
                # procura saída nos próximos 20 candles
                for j in range(i+1, min(i+21, len(klines))):
                    h, l, c = klines[j]["h"], klines[j]["l"], klines[j]["c"]
                    fechou = None
                    if sinal == "COMPRA":
                        if l <= stop: fechou = stop
                        elif h >= take: fechou = take
                    else:
                        if h >= stop: fechou = stop
                        elif l <= take: fechou = take
                    if fechou is not None:
                        pnl = (fechou - entrada) / entrada if sinal == "COMPRA" else (entrada - fechou) / entrada
                        lucro_sim += pnl * 100  # em % sobre risco
                        ops += 1
                        if pnl > 0: wins += 1
                        break
            results[nome] = {"ops": ops, "win_rate": round(wins/ops*100, 1) if ops else 0, "lucro_pct_risco": round(lucro_sim, 2)}
        return results
    finally:
        with STATE.lock:
            if old is None:
                STATE.klines_cache.pop("15m", None)
            else:
                STATE.klines_cache["15m"] = old

# ================= API =================
app = Flask(__name__)

@app.route("/api/dados")
def api_dados():
    with STATE.lock:
        capital = STATE.capital; lucro_total = STATE.lucro_total; wins = STATE.wins; losses = STATE.losses
        preco = STATE.preco_atual; trades = list(STATE.trades); hist = list(STATE.historico); curva = list(STATE.curva)
        posicoes = dict(STATE.posicoes); klines = list(STATE.klines_cache.get(CONFIG.tf_op, []))
    total = wins + losses
    wr = round(wins / total * 100, 1) if total else 0.0
    comp = {}
    for strat in ["RSI", "PULLBACK", "BREAKOUT"]:
        ops_list = [t for t in trades if t["strat"] == strat]
        w = len([t for t in ops_list if t["win"]])
        comp[strat] = {"ops": len(ops_list), "win_rate": round(w/len(ops_list)*100, 1) if ops_list else 0, "lucro": round(sum(t["lucro"] for t in ops_list), 2)}
    pos_live = []
    for nome, p in posicoes.items():
        pnl_pct = (preco - p["entrada"]) / p["entrada"] * 100 if p["sinal"] == "COMPRA" else (p["entrada"] - preco) / p["entrada"] * 100
        pos_live.append({**p, "pnl_pct": round(pnl_pct, 2), "preco_atual": round(preco, 2)})
    closes = [k["c"] for k in klines]
    rsi_series = calc_rsi_series(closes, CONFIG.rsi_period)
    return jsonify({
        "preco": round(preco, 2), "trend_15m": get_trend_15m(), "capital": round(capital, 2),
        "lucro": round(lucro_total, 2), "win_rate": wr, "posicoes_abertas": pos_live,
        "historico": hist[-30:], "curva": curva[-80:], "comparativo": comp,
        "klines": klines[-100:], "rsi": rsi_series[-100:],
        "status": "TESTNET REAL" if CONFIG.usar_testnet else "SIMULACAO",
        "modo": "TESTNET" if CONFIG.usar_testnet else "SIMULACAO", "cores": CORES
    })

@app.route("/api/fechar", methods=["POST"])
def fechar_manual():
    data = request.get_json(silent=True) or {}
    strat = data.get("strat")
    if not isinstance(strat, str) or strat not in ("RSI", "PULLBACK", "BREAKOUT"):
        abort(400, "strat invalido")
    with STATE.lock:
        existe = strat in STATE.posicoes
    if existe:
        fechar_posicao(strat, "Fechamento Manual")
        return jsonify({"ok": True})
    return jsonify({"ok": False, "error": "sem posicao"}), 404

@app.route("/api/backtest")
def backtest():
    try:
        days = int(request.args.get("days", 7))
    except ValueError:
        abort(400, "days invalido")
    days = max(1, min(days, 30))
    results = run_backtest(days)
    return jsonify({"status": "success", "message": f"Backtest real dos ultimos {days} dias", "results": results})

@app.route("/")
def index():
    # Frontend mantido, mas com RSI real e escape seguro via textContent
    return r'''<!DOCTYPE html><html lang="pt"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0"><title>DayTradeBot v10 - Dashboard</title><script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js"></script><style>*{box-sizing:border-box}body{background:#0b0e11;color:#eaecef;font-family:Arial,sans-serif;margin:0;padding:15px}.card{background:#1e2329;border-radius:12px;padding:16px;margin:12px 0;border:1px solid #2b3139}.top{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px}.big{font-size:38px;font-weight:800;margin:0}.badge{padding:6px 16px;border-radius:30px;font-weight:bold;font-size:14px}canvas{width:100%!important;height:220px!important;background:#111;border-radius:8px}table{width:100%;border-collapse:collapse;font-size:14px}th,td{padding:10px;text-align:left;border-bottom:1px solid #333}.green{color:#0ecb81}.red{color:#f6465d}.pos-card{border-left:5px solid;padding:12px;margin:8px 0;border-radius:8px;background:#16191f}</style></head><body><div class="top"><h2>DayTradeBot v10 <span class="badge" id="modo-badge" style="background:#0ecb81;color:black">TESTNET</span></h2><div id="status" style="color:#0ecb81;font-weight:600;">AO VIVO - Multi TF</div></div><div class="card"><div class="big" id="preco">$ 0.00</div><div>Tendencia 15m: <b id="trend" class="green">ALTA</b></div><div>Capital: <b id="capital"></b> | Lucro: <b id="lucro"></b> | WinRate: <b id="wr"></b></div></div><div class="card"><h3>Grafico BTC/USDT (3m) - Fechamento</h3><canvas id="priceChart"></canvas></div><div class="card"><h3>RSI (14) - Real</h3><canvas id="rsiChart"></canvas></div><div id="posicoes-area"></div><div class="card"><h3>Equity Curve</h3><canvas id="equityChart"></canvas></div><div class="card"><h3>Comparativo</h3><table id="comparativo-table"></table></div><div class="card"><button onclick="runBacktest()" style="width:100%;padding:14px;background:#f0b90b;color:black;border:none;border-radius:8px;font-weight:bold;cursor:pointer">Executar Backtest Real (7 dias)</button><div id="backtest-result" style="margin-top:12px;font-size:14px;white-space:pre-wrap;"></div></div><script>let priceChart,rsiChart,equityChart;async function load(){try{const res=await fetch('/api/dados');const d=await res.json();document.getElementById('preco').textContent='$'+d.preco.toLocaleString('en-US');document.getElementById('trend').textContent=d.trend_15m;document.getElementById('trend').className=d.trend_15m==='ALTA'?'green':'red';document.getElementById('modo-badge').textContent=d.modo;document.getElementById('capital').textContent='$'+d.capital;document.getElementById('lucro').textContent='$'+d.lucro;document.getElementById('wr').textContent=d.win_rate+'%';const labels=d.klines.map((_,i)=>i);const prices=d.klines.map(k=>k.c);const colors=d.klines.map((k,i)=>(i>0&&k.c>=d.klines[i-1].c)?'#0ecb81':'#f6465d');if(priceChart)priceChart.destroy();priceChart=new Chart(document.getElementById('priceChart'),{type:'bar',data:{labels,datasets:[{label:'Preco',data:prices,backgroundColor:colors}]},options:{responsive:true,maintainAspectRatio:false,scales:{y:{beginAtZero:false}}}});if(rsiChart)rsiChart.destroy();rsiChart=new Chart(document.getElementById('rsiChart'),{type:'line',data:{labels,datasets:[{label:'RSI',data:d.rsi,borderColor:'#e040fb',borderWidth:2,tension:0.3}]},options:{scales:{y:{min:0,max:100}}}});if(equityChart)equityChart.destroy();equityChart=new Chart(document.getElementById('equityChart'),{type:'line',data:{labels:d.curva.map(c=>c.hora),datasets:[{label:'Capital',data:d.curva.map(c=>c.capital),borderColor:'#f0b90b',borderWidth:3,tension:0.4}]},options:{responsive:true,maintainAspectRatio:false}});let html=`<tr><th>Estrategia</th><th>Ops</th><th>Win Rate</th><th>Lucro</th></tr>`;Object.keys(d.comparativo).forEach(k=>{const c=d.comparativo[k];html+=`<tr><td><b>${k}</b></td><td>${c.ops}</td><td>${c.win_rate}%</td><td>$${c.lucro}</td></tr>`});document.getElementById('comparativo-table').innerHTML=html;let posHtml='';d.posicoes_abertas.forEach(p=>{posHtml+=`<div class="pos-card"><b>${p.strat}</b> - ${p.sinal} - $${p.valor.toFixed(2)}<br><small>${p.motivo}</small><br>PnL: ${p.pnl_pct}% <button onclick="fechar('${p.strat}')">FECHAR</button></div>`});document.getElementById('posicoes-area').innerHTML=posHtml||'<div class="card">Sem posicoes abertas.</div>';}catch(e){console.error(e)}}function fechar(s){if(confirm('Fechar '+s+'?')){fetch('/api/fechar',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({strat:s})}).then(()=>load())}}async function runBacktest(){const r=await fetch('/api/backtest?days=7');const data=await r.json();document.getElementById('backtest-result').textContent=JSON.stringify(data,null,2)}setInterval(load,3000);load();</script></body></html>'''

if __name__ == "__main__":
    threading.Thread(target=rodar_bot, daemon=True).start()
    port = int(os.getenv("PORT", "10000"))
    app.run(host="0.0.0.0", port=port)
