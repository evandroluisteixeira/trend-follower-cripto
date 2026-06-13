"""
TREND FOLLOWER MULTI-ATIVO — MODO AO VIVO
==========================================
Operacao real na Binance com gestao de risco integrada.
Roda a cada hora via cron ou manualmente.

CONFIGURACAO:
1. Cria um ficheiro config.json com as tuas API keys
2. Define o capital inicial e os parametros de risco
3. Corre: python3 bot_live.py --modo scanner  (avalia ativos)
           python3 bot_live.py --modo executar (coloca ordens)
           python3 bot_live.py --modo status   (ve posicoes abertas)
"""

import requests
import pandas as pd
import numpy as np
import json
import time
import hmac
import hashlib
import argparse
from datetime import datetime
from pathlib import Path

# ============================================================
# CONFIGURACAO — edita este bloco
# ============================================================
CONFIG = {
    "api_key": "COLOCA_AQUI_A_TUA_API_KEY",
    "api_secret": "COLOCA_AQUI_O_TEU_API_SECRET",
    "capital_total": 1000,        # capital em USDT
    "max_ativos": 5,              # max ativos simultaneos
    "risco_por_trade": 0.02,      # 2% do capital por trade
    "modo_testnet": True,         # True = testnet (sem dinheiro real), False = real
    "log_file": "trades_log.json"
}

ATIVOS = [
    "BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT",
    "XRPUSDT", "DOGEUSDT", "ADAUSDT", "AVAXUSDT",
    "DOTUSDT", "LINKUSDT", "MATICUSDT", "LTCUSDT"
]

# ============================================================
# CLIENTE BINANCE
# ============================================================
class BinanceClient:
    def __init__(self, api_key, api_secret, testnet=True):
        self.api_key = api_key
        self.api_secret = api_secret
        if testnet:
            self.base_url = "https://testnet.binance.vision/api"
        else:
            self.base_url = "https://api.binance.com/api"

    def _assinar(self, params):
        query = "&".join([f"{k}={v}" for k, v in params.items()])
        assinatura = hmac.new(
            self.api_secret.encode(),
            query.encode(),
            hashlib.sha256
        ).hexdigest()
        params["signature"] = assinatura
        return params

    def _headers(self):
        return {"X-MBX-APIKEY": self.api_key}

    def get_preco(self, symbol):
        r = requests.get(f"{self.base_url}/v3/ticker/price", params={"symbol": symbol})
        return float(r.json()["price"])

    def get_saldo(self, moeda="USDT"):
        params = {"timestamp": int(time.time() * 1000)}
        params = self._assinar(params)
        r = requests.get(f"{self.base_url}/v3/account", 
                        headers=self._headers(), params=params)
        data = r.json()
        if "balances" not in data:
            return 0
        for b in data["balances"]:
            if b["asset"] == moeda:
                return float(b["free"])
        return 0

    def criar_ordem_market(self, symbol, lado, quantidade):
        """lado: BUY ou SELL"""
        params = {
            "symbol": symbol,
            "side": lado,
            "type": "MARKET",
            "quantity": quantidade,
            "timestamp": int(time.time() * 1000)
        }
        params = self._assinar(params)
        r = requests.post(f"{self.base_url}/v3/order",
                         headers=self._headers(), params=params)
        return r.json()

    def criar_ordem_oco(self, symbol, lado, quantidade, preco_stop, preco_limit):
        """OCO = stop loss + take profit em uma ordem"""
        params = {
            "symbol": symbol,
            "side": lado,
            "quantity": quantidade,
            "price": str(preco_limit),
            "stopPrice": str(preco_stop),
            "stopLimitPrice": str(round(preco_stop * 0.99, 4)),
            "stopLimitTimeInForce": "GTC",
            "timestamp": int(time.time() * 1000)
        }
        params = self._assinar(params)
        r = requests.post(f"{self.base_url}/v3/order/oco",
                         headers=self._headers(), params=params)
        return r.json()

    def get_ordens_abertas(self, symbol=None):
        params = {"timestamp": int(time.time() * 1000)}
        if symbol:
            params["symbol"] = symbol
        params = self._assinar(params)
        r = requests.get(f"{self.base_url}/v3/openOrders",
                        headers=self._headers(), params=params)
        return r.json()

    def cancelar_ordem(self, symbol, order_id):
        params = {
            "symbol": symbol,
            "orderId": order_id,
            "timestamp": int(time.time() * 1000)
        }
        params = self._assinar(params)
        r = requests.delete(f"{self.base_url}/v3/order",
                           headers=self._headers(), params=params)
        return r.json()

# ============================================================
# INDICADORES
# ============================================================
def get_klines(symbol, interval="1h", limit=300):
    url = "https://api.binance.com/api/v3/klines"
    r = requests.get(url, params={"symbol": symbol, "interval": interval, "limit": limit})
    data = r.json()
    df = pd.DataFrame(data, columns=[
        "timestamp","Open","High","Low","Close","Volume",
        "close_time","quote_vol","trades","taker_buy_base","taker_buy_quote","ignore"
    ])
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms")
    df = df.set_index("timestamp")
    return df[["Open","High","Low","Close","Volume"]].astype(float)

def calcular_indicadores(df):
    close = df["Close"]
    high = df["High"]
    low = df["Low"]

    # EMAs
    df["ema20"] = close.ewm(span=20, adjust=False).mean()
    df["ema50"] = close.ewm(span=50, adjust=False).mean()
    df["ema200"] = close.ewm(span=200, adjust=False).mean()

    # RSI
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(com=13, min_periods=14).mean()
    loss = (-delta.clip(upper=0)).ewm(com=13, min_periods=14).mean()
    df["rsi"] = 100 - (100 / (1 + gain / loss))

    # ATR
    tr = pd.concat([
        high - low,
        (high - close.shift()).abs(),
        (low - close.shift()).abs()
    ], axis=1).max(axis=1)
    df["atr"] = tr.ewm(span=14, adjust=False).mean()

    return df

def calcular_score(df):
    """Calcula score do ativo para selecao"""
    if len(df) < 210:
        return None

    d = df.iloc[-1]
    d_prev = df.iloc[-2]

    preco = d["Close"]
    ema20 = d["ema20"]
    ema50 = d["ema50"]
    ema200 = d["ema200"]
    rsi = d["rsi"]
    atr = d["atr"]

    # Score baseado em alinhamento de tendencia
    score = 0

    # Preco acima das medias (tendencia de alta)
    if preco > ema200: score += 3
    if preco > ema50: score += 2
    if preco > ema20: score += 1

    # EMAs alinhadas (tendencia forte)
    if ema20 > ema50 > ema200: score += 4
    elif ema20 > ema50: score += 2

    # RSI favoravel
    if 50 < rsi < 70: score += 2
    elif 45 < rsi < 75: score += 1

    # Volatilidade relativa (ATR/preco)
    vol_rel = atr / preco
    if 0.01 < vol_rel < 0.05: score += 1  # volatilidade saudavel

    # Cruzamento recente (sinal de entrada)
    cruzou_acima = d_prev["ema20"] <= d_prev["ema50"] and d["ema20"] > d["ema50"]
    if cruzou_acima: score += 5  # bonus por sinal recente

    return {
        "score": score,
        "preco": preco,
        "ema20": ema20,
        "ema50": ema50,
        "ema200": ema200,
        "rsi": rsi,
        "atr": atr,
        "sinal": "LONG" if cruzou_acima and preco > ema200 else "AGUARDAR",
        "stop": preco - 2.5 * atr,
        "trailing": preco - 3.0 * atr
    }

# ============================================================
# LOGGER
# ============================================================
def log_trade(acao, symbol, detalhes):
    log_file = Path(CONFIG["log_file"])
    logs = []
    if log_file.exists():
        with open(log_file) as f:
            logs = json.load(f)
    logs.append({
        "timestamp": datetime.now().isoformat(),
        "acao": acao,
        "symbol": symbol,
        **detalhes
    })
    with open(log_file, "w") as f:
        json.dump(logs, f, indent=2)

# ============================================================
# MODOS DE EXECUCAO
# ============================================================
def modo_scanner():
    """Avalia todos os ativos e mostra os melhores"""
    print("\n" + "="*65)
    print(f"  SCANNER — {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    print("="*65)
    print(f"  {'ATIVO':12} {'SCORE':>6} {'PRECO':>10} {'RSI':>6} {'SINAL':>10}")
    print("-"*65)

    resultados = []
    for symbol in ATIVOS:
        try:
            df = get_klines(symbol, "1h", 300)
            df = calcular_indicadores(df)
            info = calcular_score(df)
            if info:
                resultados.append((symbol, info))
            time.sleep(0.1)
        except Exception as e:
            print(f"  {symbol}: erro — {e}")

    resultados.sort(key=lambda x: x[1]["score"], reverse=True)

    for symbol, info in resultados:
        sinal_cor = ">>> ENTRADA" if info["sinal"] == "LONG" else ""
        print(f"  {symbol:12} {info['score']:>6} {info['preco']:>10.4f} "
              f"{info['rsi']:>6.1f} {sinal_cor}")

    print("="*65)
    top5 = resultados[:5]
    print(f"\n  TOP 5 ATIVOS:")
    for symbol, info in top5:
        print(f"  → {symbol}: score={info['score']} | stop={info['stop']:.4f} | sinal={info['sinal']}")

    return resultados

def modo_status():
    """Mostra posicoes abertas e log de trades"""
    print("\n" + "="*65)
    print(f"  STATUS — {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    print("="*65)

    log_file = Path(CONFIG["log_file"])
    if not log_file.exists():
        print("  Nenhum trade registado ainda.")
        return

    with open(log_file) as f:
        logs = json.load(f)

    print(f"\n  Total de operacoes registadas: {len(logs)}\n")
    print(f"  {'TIMESTAMP':20} {'ACAO':10} {'SYMBOL':12} {'DETALHES'}")
    print("-"*65)
    for log in logs[-10:]:  # ultimas 10
        detalhes = " | ".join([f"{k}={v}" for k, v in log.items() 
                               if k not in ["timestamp","acao","symbol"]])
        print(f"  {log['timestamp'][:19]:20} {log['acao']:10} {log['symbol']:12} {detalhes[:40]}")

def modo_executar():
    """
    MODO DE EXECUCAO REAL — so funciona com API keys reais
    Em testnet, simula as ordens sem dinheiro real
    """
    print("\n" + "="*65)
    print(f"  EXECUCAO — {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    if CONFIG["modo_testnet"]:
        print("  [TESTNET — sem dinheiro real]")
    print("="*65)

    if CONFIG["api_key"] == "COLOCA_AQUI_A_TUA_API_KEY":
        print("\n  ⚠ API keys nao configuradas.")
        print("  Edita o CONFIG no inicio do ficheiro com as tuas keys da Binance.")
        print("  Para obter keys de testnet (sem risco): https://testnet.binance.vision")
        return

    client = BinanceClient(
        CONFIG["api_key"],
        CONFIG["api_secret"],
        testnet=CONFIG["modo_testnet"]
    )

    saldo = client.get_saldo("USDT")
    print(f"\n  Saldo USDT disponivel: ${saldo:.2f}")

    # Scanner
    resultados = modo_scanner()
    top5 = resultados[:CONFIG["max_ativos"]]

    # Calcula capital por ativo
    capital_por_ativo = saldo / len(top5) if top5 else 0

    print(f"\n  Capital por ativo: ${capital_por_ativo:.2f}")
    print(f"  Ativos selecionados: {len(top5)}\n")

    for symbol, info in top5:
        if info["sinal"] != "LONG":
            print(f"  {symbol}: aguardando sinal — score={info['score']}")
            continue

        preco = info["preco"]
        quantidade = round(capital_por_ativo / preco, 4)
        stop = round(info["stop"], 4)

        print(f"  {symbol}: ENTRADA LONG")
        print(f"    Preco: {preco:.4f} | Qtd: {quantidade} | Stop: {stop:.4f}")

        if not CONFIG["modo_testnet"]:
            # Ordem real
            resultado = client.criar_ordem_market(symbol, "BUY", quantidade)
            print(f"    Ordem: {resultado.get('orderId', 'erro')}")
            log_trade("COMPRA", symbol, {
                "preco": preco, "quantidade": quantidade,
                "stop": stop, "capital": capital_por_ativo
            })
        else:
            print(f"    [TESTNET] Ordem simulada — BUY {quantidade} {symbol} @ {preco}")
            log_trade("SIMULACAO_COMPRA", symbol, {
                "preco": preco, "quantidade": quantidade,
                "stop": stop, "capital": capital_por_ativo,
                "testnet": True
            })

# ============================================================
# MAIN
# ============================================================
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Trend Follower Multi-Ativo")
    parser.add_argument("--modo", choices=["scanner","executar","status"],
                       default="scanner", help="Modo de execucao")
    args = parser.parse_args()

    if args.modo == "scanner":
        modo_scanner()
    elif args.modo == "executar":
        modo_executar()
    elif args.modo == "status":
        modo_status()