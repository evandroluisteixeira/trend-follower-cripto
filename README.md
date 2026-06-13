# Trend Follower Multi-Ativo — Cripto Algorítmico

Sistema de trading algorítmico para criptomoedas desenvolvido em Python, com seleção automática de ativos, rebalanceamento dinâmico e execução ao vivo via API Binance.

---

## Resultados do Backtesting

Testado em dados reais da Binance de **novembro 2020 a setembro 2024** (46 ciclos de 30 dias).

| Métrica | Resultado |
|---|---|
| Capital inicial | $10.000 |
| Capital final | $12.763 |
| Retorno total | +27.6% |
| Melhor ciclo | +160.8% (Mar 2021) |
| Pior ciclo | -23.6% |
| Média por ciclo | +2.4% |
| Ativos monitorados | 12 pares USDT |

> O sistema sobreviveu ao crash de 2022 (BTC -65%) com perdas controladas graças ao sistema de seleção adaptativa.

---

## Arquitetura do Sistema

```
┌─────────────────────────────────────────────┐
│           SCANNER MULTI-ATIVO               │
│  Avalia 12 ativos a cada ciclo              │
│  Score: EMA + RSI + ATR + Volume            │
└─────────────────┬───────────────────────────┘
                  │
                  ▼
┌─────────────────────────────────────────────┐
│         SELEÇÃO AUTOMÁTICA                  │
│  Seleciona top 5 com score positivo         │
│  Alocação proporcional ao score             │
└─────────────────┬───────────────────────────┘
                  │
                  ▼
┌─────────────────────────────────────────────┐
│       TREND FOLLOWER AGRESSIVO              │
│  EMA 20/50/200 — detecção de tendência      │
│  Trailing stop baseado em ATR               │
│  Long + Short — opera em ambas direções     │
└─────────────────┬───────────────────────────┘
                  │
                  ▼
┌─────────────────────────────────────────────┐
│         EXECUÇÃO AO VIVO                    │
│  API Binance (real ou testnet)              │
│  Cron job — corre automaticamente           │
│  Log completo de todas as operações         │
└─────────────────────────────────────────────┘
```

---

## Estratégia

### Regime de Mercado
O sistema usa o **ADX (Average Directional Index)** para detectar automaticamente se o mercado está em tendência ou lateralização:

- **ADX > 28** → Mercado em tendência → Trend Following (EMA crossover)
- **ADX < 28** → Mercado lateral → Mean Reversion (Bollinger Bands)

### Sinais de Entrada
**Long:** EMA20 cruza acima da EMA50 + preço acima da EMA200 + RSI > 50

**Short:** EMA20 cruza abaixo da EMA50 + preço abaixo da EMA200 + RSI < 50

### Gestão de Risco
- Stop loss baseado em **2.5x ATR** abaixo da entrada
- **Trailing stop** de 3x ATR — deixa o lucro correr
- Sem take profit fixo — fecha apenas no stop ou cruzamento inverso
- High Water Mark com redução de exposição em drawdown

---

## Ativos Monitorados

```
BTC  ETH  SOL  BNB  XRP  DOGE
ADA  AVAX DOT  LINK MATIC LTC
```

---

## Instalação

```bash
git clone https://github.com/SEU_USUARIO/trend-follower-cripto
cd trend-follower-cripto
pip install -r requirements.txt
```

### Dependências

```
backtesting==0.6.5
yfinance
pandas
numpy
requests
matplotlib
```

---

## Uso

### Backtesting
```bash
python3 estrategia.py
```

### Scanner ao vivo (sem API keys)
```bash
python3 bot_live.py --modo scanner
```

### Execução na Testnet
1. Cria conta em [testnet.binance.vision](https://testnet.binance.vision)
2. Gera API keys
3. Edita o `CONFIG` em `bot_live.py`
4. Corre:
```bash
python3 bot_live.py --modo executar
```

### Ver histórico de trades
```bash
python3 bot_live.py --modo status
```

### Automatizar (cron — corre a cada hora)
```bash
crontab -e
# Adiciona:
0 * * * * cd /caminho/para/projeto && python3 bot_live.py --modo executar >> bot_log.txt 2>&1
```

---

## Configuração

Edita o bloco `CONFIG` em `bot_live.py`:

```python
CONFIG = {
    "api_key": "SUA_API_KEY",
    "api_secret": "SEU_API_SECRET",
    "capital_total": 1000,      # capital em USDT
    "max_ativos": 5,            # máximo de ativos simultâneos
    "risco_por_trade": 0.02,    # 2% do capital por trade
    "modo_testnet": True,       # True = testnet, False = real
}
```

---

## Estrutura de Ficheiros

```
trend-follower-cripto/
├── estrategia.py      # backtesting e desenvolvimento
├── bot_live.py        # execução ao vivo
├── trades_log.json    # histórico de operações (gerado automaticamente)
├── bot_log.txt        # log do cron (gerado automaticamente)
├── curva_capital.png  # gráfico de performance
└── README.md
```

---

## Performance por Período

| Período | Contexto de Mercado | Performance |
|---|---|---|
| Nov 2020 – Abr 2021 | Bull market forte | +160% no melhor ciclo |
| Mai 2021 – Jun 2022 | Crash e bear market | Perdas controladas |
| Jul 2022 – Dez 2022 | Recuperação parcial | +11% ciclo Dez 2022 |
| Jan 2023 – Set 2024 | Lateralização + alta BTC | Performance mista |

---

## Aviso de Risco

Este sistema é para fins educacionais e de pesquisa. Trading algorítmico envolve risco de perda de capital. Resultados passados não garantem resultados futuros. Teste sempre em testnet antes de usar capital real.

---

## Licença

MIT — livre para usar, modificar e distribuir com atribuição.

---

## Autor

Desenvolvido com Python, backtesting.py e API Binance.
