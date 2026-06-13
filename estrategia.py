import requests
import pandas as pd
import numpy as np
import time
from backtesting import Strategy
from backtesting.lib import FractionalBacktest
from backtesting.test import SMA

def get_binance(symbol, interval="1h", meses=6):
    url = "https://api.binance.com/api/v3/klines"
    todos = []
    lotes = meses * 30
    end_time = None
    for i in range(lotes):
        params = {"symbol": symbol, "interval": interval, "limit": 1000}
        if end_time:
            params["endTime"] = end_time
        try:
            r = requests.get(url, params=params, timeout=10)
            data = r.json()
        except Exception:
            break
        if not data or isinstance(data, dict):
            break
        df = pd.DataFrame(data, columns=[
            "timestamp","Open","High","Low","Close","Volume",
            "close_time","quote_vol","trades","taker_buy_base",
            "taker_buy_quote","ignore"
        ])
        df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms")
        df = df.set_index("timestamp")
        df = df[["Open","High","Low","Close","Volume"]].astype(float)
        todos.append(df)
        end_time = int(data[0][0]) - 1
        time.sleep(0.2)
    if not todos:
        return None
    resultado = pd.concat(todos).sort_index()
    return resultado[~resultado.index.duplicated()]

def EMA(array, n):
    return pd.Series(array).ewm(span=n, adjust=False).mean().values

def RSI(array, n=14):
    delta = pd.Series(array).diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(com=n-1, min_periods=n).mean()
    avg_loss = loss.ewm(com=n-1, min_periods=n).mean()
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))

def ATR(high, low, close, n=14):
    high = pd.Series(high)
    low = pd.Series(low)
    close = pd.Series(close)
    tr = pd.concat([
        high - low,
        (high - close.shift()).abs(),
        (low - close.shift()).abs()
    ], axis=1).max(axis=1)
    return tr.ewm(span=n, adjust=False).mean().values

class TrendFollowerHWM(Strategy):
    ema_rapida = 20
    ema_lenta = 50
    ema_tendencia = 200
    rsi_n = 14
    rsi_min_long = 50
    rsi_max_short = 50
    atr_n = 14
    atr_stop_mult = 2.5
    trailing_atr_mult = 3.0

    # High Water Mark — protecao de lucro
    dd_reducao_1 = 15   # drawdown de 15% -> reduz para 60% da exposicao
    dd_reducao_2 = 25   # drawdown de 25% -> reduz para 30% da exposicao
    dd_stop = 35        # drawdown de 35% -> para de operar ate recuperar

    def init(self):
        self.ema_r = self.I(EMA, self.data.Close, self.ema_rapida)
        self.ema_l = self.I(EMA, self.data.Close, self.ema_lenta)
        self.ema_t = self.I(EMA, self.data.Close, self.ema_tendencia)
        self.rsi = self.I(RSI, self.data.Close, self.rsi_n)
        self.atr = self.I(ATR, self.data.High, self.data.Low, self.data.Close, self.atr_n)
        self.stop_price = None
        self.hwm = self.equity  # high water mark inicial

    def next(self):
        preco = self.data.Close[-1]
        atr = self.atr[-1]
        equity = self.equity

        if np.isnan(atr) or np.isnan(self.ema_t[-1]):
            return

        # Atualiza high water mark
        if equity > self.hwm:
            self.hwm = equity

        # Calcula drawdown atual
        dd = (equity - self.hwm) / self.hwm * 100

        # Determina tamanho da posicao baseado no drawdown
        if dd <= -self.dd_stop:
            size = 0  # para de operar
        elif dd <= -self.dd_reducao_2:
            size = 0.30  # 30% da exposicao normal
        elif dd <= -self.dd_reducao_1:
            size = 0.60  # 60% da exposicao normal
        else:
            size = 0.99  # exposicao normal

        # Fecha posicao se deve parar de operar
        if size == 0 and self.position:
            self.position.close()
            self.stop_price = None
            return

        # Trailing stop
        if self.position.is_long:
            novo_stop = preco - self.trailing_atr_mult * atr
            if self.stop_price is None or novo_stop > self.stop_price:
                self.stop_price = novo_stop
            cruzou_abaixo = self.ema_r[-2] >= self.ema_l[-2] and self.ema_r[-1] < self.ema_l[-1]
            if preco < self.stop_price or cruzou_abaixo:
                self.position.close()
                self.stop_price = None
            return

        if self.position.is_short:
            novo_stop = preco + self.trailing_atr_mult * atr
            if self.stop_price is None or novo_stop < self.stop_price:
                self.stop_price = novo_stop
            cruzou_acima = self.ema_r[-2] <= self.ema_l[-2] and self.ema_r[-1] > self.ema_l[-1]
            if preco > self.stop_price or cruzou_acima:
                self.position.close()
                self.stop_price = None
            return

        if size == 0:
            return

        acima_ema200 = preco > self.ema_t[-1]
        abaixo_ema200 = preco < self.ema_t[-1]
        cruzou_acima = self.ema_r[-2] <= self.ema_l[-2] and self.ema_r[-1] > self.ema_l[-1]
        cruzou_abaixo = self.ema_r[-2] >= self.ema_l[-2] and self.ema_r[-1] < self.ema_l[-1]

        if cruzou_acima and acima_ema200 and self.rsi[-1] > self.rsi_min_long:
            stop = preco - self.atr_stop_mult * atr
            self.buy(size=size, sl=stop)
            self.stop_price = stop

        elif cruzou_abaixo and abaixo_ema200 and self.rsi[-1] < self.rsi_max_short:
            stop = preco + self.atr_stop_mult * atr
            self.sell(size=size, sl=stop)
            self.stop_price = stop

def avaliar_ativo(symbol, dados, inicio, fim):
    janela = dados.loc[inicio:fim]
    if len(janela) < 250:
        return None
    try:
        bt = FractionalBacktest(janela, TrendFollowerHWM, cash=10000, commission=0.001)
        r = bt.run()
        retorno = r['Return [%]']
        wr = r['Win Rate [%]']
        sharpe = r['Sharpe Ratio'] if not np.isnan(r['Sharpe Ratio']) else -999
        score = retorno * 0.6 + wr * 0.2 + (sharpe * 10 if sharpe > -100 else -50)
        return {'retorno': retorno, 'wr': wr, 'score': score}
    except Exception:
        return None

TODOS_ATIVOS = [
    "BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT",
    "XRPUSDT", "DOGEUSDT", "ADAUSDT", "AVAXUSDT",
    "DOTUSDT", "LINKUSDT", "MATICUSDT", "LTCUSDT"
]

CAPITAL_INICIAL = 10000
JANELA_TREINO_DIAS = 60
JANELA_OPERACAO_DIAS = 30
MAX_ATIVOS = 5

print("Baixando dados...")
dados_todos = {}
for symbol in TODOS_ATIVOS:
    dados = get_binance(symbol, interval="1h", meses=6)
    if dados is not None and len(dados) > 500:
        dados_todos[symbol] = dados
        print(f"  ✓ {symbol}")
    else:
        print(f"  ✗ {symbol}")

data_inicio_global = max(d.index[0] for d in dados_todos.values())
data_fim_global = min(d.index[-1] for d in dados_todos.values())

janelas = []
cursor = data_inicio_global + pd.Timedelta(days=JANELA_TREINO_DIAS)
while cursor + pd.Timedelta(days=JANELA_OPERACAO_DIAS) <= data_fim_global:
    janelas.append((
        cursor - pd.Timedelta(days=JANELA_TREINO_DIAS),
        cursor, cursor,
        cursor + pd.Timedelta(days=JANELA_OPERACAO_DIAS)
    ))
    cursor += pd.Timedelta(days=JANELA_OPERACAO_DIAS)

print(f"\n{len(janelas)} ciclos\n")

capital = CAPITAL_INICIAL
hwm_portfolio = CAPITAL_INICIAL
historico = []

print("="*70)
print(f"  {'#':<4} {'PERIODO':<22} {'ATIVOS':<28} {'DD%':>5} {'RET':>7} {'CAPITAL':>10}")
print("="*70)

for i, (t_ini, t_fim, op_ini, op_fim) in enumerate(janelas):
    # Drawdown do portfolio
    dd_portfolio = (capital - hwm_portfolio) / hwm_portfolio * 100

    scores_ciclo = {}
    for symbol, dados in dados_todos.items():
        resultado = avaliar_ativo(symbol, dados, t_ini, t_fim)
        if resultado and resultado['score'] > 0:
            scores_ciclo[symbol] = resultado

    if not scores_ciclo:
        historico.append({'ciclo': i+1, 'retorno': 0, 'capital': capital, 'dd': dd_portfolio})
        print(f"  {i+1:<4} {str(op_ini.date())}→{str(op_fim.date())}  {'sem ativos':<28} {dd_portfolio:>+4.0f}% {'0.0%':>7} ${capital:>9,.0f}")
        continue

    selecionados = sorted(scores_ciclo.items(), key=lambda x: x[1]['score'], reverse=True)[:MAX_ATIVOS]
    total_score = sum(info['score'] for _, info in selecionados)
    portfolio = {s: info['score']/total_score for s, info in selecionados}

    capital_novo = 0
    for symbol, peso in portfolio.items():
        janela_op = dados_todos[symbol].loc[op_ini:op_fim]
        if len(janela_op) < 50:
            capital_novo += capital * peso
            continue
        try:
            cap_ativo = capital * peso
            bt = FractionalBacktest(janela_op, TrendFollowerHWM,
                                    cash=cap_ativo, commission=0.001)
            r = bt.run()
            capital_novo += cap_ativo * (1 + r['Return [%]']/100)
        except Exception:
            capital_novo += capital * peso

    retorno_pct = (capital_novo / capital - 1) * 100
    capital = capital_novo

    if capital > hwm_portfolio:
        hwm_portfolio = capital

    ativos_str = " ".join([s.replace("USDT","") for s in portfolio.keys()])
    historico.append({'ciclo': i+1, 'retorno': retorno_pct, 'capital': capital, 'dd': dd_portfolio})

    sinal = "▲" if retorno_pct > 0 else "▼"
    dd_cor = "" if dd_portfolio > -15 else "⚠" if dd_portfolio > -25 else "🛑"
    print(f"  {i+1:<4} {str(op_ini.date())}→{str(op_fim.date())}  {ativos_str:<28} {dd_portfolio:>+4.0f}% {dd_cor} {sinal}{abs(retorno_pct):>4.1f}% ${capital:>9,.0f}")

print("="*70)
retorno_total = (capital / CAPITAL_INICIAL - 1) * 100
retornos = [h['retorno'] for h in historico]
ciclos_pos = sum(1 for h in historico if h['retorno'] > 0)
dd_max = min(h['dd'] for h in historico)

print(f"\n  Capital inicial:   ${CAPITAL_INICIAL:>10,.0f}")
print(f"  Capital final:     ${capital:>10,.2f}")
print(f"  Retorno total:     {retorno_total:>+10.1f}%")
print(f"  Ciclos positivos:  {ciclos_pos}/{len(historico)}")
print(f"  Drawdown maximo:   {dd_max:>+10.1f}%")
print(f"  Melhor ciclo:      {max(retornos):>+10.1f}%")
print(f"  Pior ciclo:        {min(retornos):>+10.1f}%")
print(f"  Media por ciclo:   {np.mean(retornos):>+10.1f}%")