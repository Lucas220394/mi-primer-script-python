# MTF-Zone Bot — zona en temporalidad alta, gatillo en temporalidad baja

Sistema completo de trading en Python + TradingView que automatiza el método
que ya usas a mano: **localizar la zona en una temporalidad grande y bajar a una
pequeña para ver qué está haciendo el precio**, con gestión de riesgo estricta,
backtest realista y validación fuera de muestra.

> **Lo primero, porque es lo que más te va a ahorrar:** no existe una estrategia
> que gane el 80-90 % de las operaciones y sea rentable de forma sostenida. Sí
> se puede tener un 90 % de aciertos —poniendo un stop 5 veces mayor que el
> objetivo— y arruinarse igual: con esos números la probabilidad de perder
> dinero a 200 operaciones es del **100 %** (está calculado en
> [`docs/GESTION_RIESGO.md`](docs/GESTION_RIESGO.md), puedes reproducirlo).
> Lo que sí es alcanzable y sostenible: **45-55 % de aciertos con R:R 1:2 a 1:3**,
> profit factor 1,3-1,8 y esperanza de +0,2R a +0,35R por operación. Este
> repositorio está construido para conseguir eso y para demostrártelo con datos,
> no para prometerte lo otro.

---

## Instalación

```bash
git clone https://github.com/Lucas220394/mi-primer-script-python.git
cd mi-primer-script-python
pip install -r requirements.txt
```

## Uso en 30 segundos

```bash
python run.py demo                              # flujo completo, sin conexión
python run.py size --equity 10 --sl-pips 20     # ¿qué lote puedo permitirme?
python run.py backtest                          # backtest con tus datos
python run.py walkforward                       # ¿aguanta fuera de muestra?
python run.py scan                              # señales de las últimas velas
```

Todo se configura en [`config.yaml`](config.yaml). No hace falta tocar el código.

### Datos reales

Edita `config.yaml` → `mercado.fuente`:

| Fuente | Qué necesitas | Ejemplo de símbolo |
|---|---|---|
| `csv` | Exportar de TradingView / MT5 | `data/EURUSD_M15.csv` |
| `yfinance` | `pip install yfinance` | `EURUSD=X`, `GC=F` (oro), `CL=F` (petróleo), `NG=F` (gas), `BTC-USD`, `NVDA`, `TSLA` |
| `binance` | nada (API pública) | `BTCUSDT` |
| `mt5` | MetaTrader5 en Windows | `EURUSD` |

---

## TradingView

En [`pinescript/`](pinescript/) hay dos scripts listos para pegar en el editor
Pine (v5):

- **`mtf_zone_alerts.pine`** — indicador. Dibuja las zonas del HTF, colorea el
  sesgo, marca las entradas y lanza alertas con entrada, stop, objetivo y
  tamaño sugerido. Es el que usarás para operar.
- **`mtf_zone_strategy.pine`** — misma lógica en formato *strategy*, para
  backtestear dentro de TradingView y contrastar contra el motor de Python.
- **`ny_range_sweep.pine`** — la estrategia de rango NY: dibuja el rango, marca
  los barridos válidos y avisa con los niveles exactos.

Ambos piden los datos del HTF con `lookahead_off` y desplazados una vela, así
que **no repintan**: sólo usan velas del HTF ya cerradas. Si un indicador de
zonas te pinta señales perfectas en el histórico, casi siempre es porque
repinta.

---

## Estrategias incluidas

**1. MTF-Zone** *(por defecto)* — zona en temporalidad alta, gatillo en la baja.
Multi-instrumento. `python run.py backtest`

**2. Rango NY + toma de liquidez** — rango 10:00-13:00 (Uruguay), barrido con
filtro de color de vela, dos objetivos con el mismo stop. Pensada para XAU/USD
en M30. `python run.py nyrange --detalle` ·
[reglas y decisiones](docs/RANGO_NY.md)

---

## La estrategia MTF-Zone

```
   H4 / D1                            M15 / M5
   ─────────                          ─────────
   ¿Dónde estoy?                      ¿Qué hace el precio aquí?
   · Sesgo estructural (BOS/CHoCH)     · CHoCH de micro-estructura
   · Order blocks y FVG                · Vela de rechazo (envolvente/pin)
   · Zona fresca, no mitigada          · Stop tras el extremo de la reacción
                                       · TP1 = 1R (50 % + break-even), TP2 = 3R
```

Reglas completas, tabla de combinaciones de temporalidad, calendario de
noticias y checklist de 10 puntos: [`docs/ESTRATEGIA.md`](docs/ESTRATEGIA.md).

---

## Respuestas a tus tres preguntas

### ¿Qué stop loss me recomiendas con 10 USD?

**Estructural, nunca fijo:** `extremo de la reacción ± 0,5 × ATR(14)`, con un
mínimo de 1 ATR y un máximo de 5 ATR. En EURUSD M15 eso son **20-30 pips**.

Pero lo importante viene antes del stop: **con lote 0,01 estándar, un stop de
20 pips son 2 USD, el 20 % de tu cuenta.** No hay estrategia que sobreviva a
eso. Necesitas una **cuenta nano/cent con lote mínimo 0,001**, donde ese mismo
stop de 20 pips arriesga 0,20 USD = **2 %**, que es el número correcto.

El bot lo comprueba en cada señal y **descarta la operación** si el lote mínimo
obliga a pasar del 5 %. Verás avisos `NO OPERABLE` y son la parte más útil del
programa.

### ¿Es recomendable que el cambio de temporalidad sea automático?

**Sí, y es de lo mejor de automatizarlo.** Cuando lo haces a mano, bajas a M15
*después* de haber decidido que te gusta la zona: ya llevas el sesgo puesto y
siempre encuentras una excusa para entrar. Con las dos temporalidades fijadas
antes de mirar el gráfico, ese autoengaño no cabe.

El peligro real no es cambiar de temporalidad, es **cambiarla para justificar
una entrada** (M15 no da señal → bajo a M5 → bajo a M1). En el código es
imposible: `htf` y `ltf` son parámetros fijos. Por defecto **H4 → M15**, que es
el mejor equilibrio; la tabla completa de combinaciones está en la
documentación de la estrategia.

### ¿La mejor estrategia con 80-90 % de efectividad?

No la hay, y quien la venda no está vendiendo la estrategia. Lo que decide si
ganas no es el % de aciertos sino la **esperanza matemática**:

```
esperanza = (%aciertos × R_medio_ganador) − (%fallos × R_medio_perdedor)
```

Con R:R 1:3 te basta un **25 % de aciertos** para no perder. Con esta estrategia
y 45-55 % de aciertos, la esperanza es claramente positiva. Ese es el objetivo
realista, y el motor de backtest está hecho para medirlo con costes, spread y
ejecución pesimista, no para enseñarte una curva bonita.

---

## Cómo está construido

```
forexbot/
  indicators.py   ATR, EMA, RSI, ADX, patrones de vela (Wilder, igual que TradingView)
  structure.py    swings, BOS/CHoCH, order blocks, FVG   ← todo con confirmed_at
  strategy.py     motor MTF: sesgo HTF + zona + gatillo LTF
  risk.py         instrumentos, pip value, tamaño de posición, tope duro de riesgo
  backtest.py     ejecución pesimista: spread, comisión, slippage, parciales, BE
  metrics.py      win rate, profit factor, esperanza R, drawdown, SQN, Monte Carlo
  optimize.py     grid search + walk-forward con veredicto de sobreajuste
  scanner.py      señales en vivo, formato de alerta, Telegram, diario
  ny_range.py     estrategia rango NY: barrido, filtro de color, dos objetivos
pinescript/       los dos scripts de TradingView
docs/             ESTRATEGIA.md, GESTION_RIESGO.md y RANGO_NY.md
run.py            CLI
config.yaml       toda la parametrización
```

### Tres decisiones de diseño que conviene que conozcas

**1. Nada de lookahead.** Cada swing, order block y FVG lleva un campo
`confirmed_at`: la vela en la que esa información ya era pública. El backtest
sólo consume objetos con `confirmed_at <= vela_actual`. Un pivote con 3 velas a
la derecha no existe hasta 3 velas después. Es la causa número uno de backtests
espectaculares que fallan en real.

**2. Ejecución pesimista.** Entrada en la apertura de la vela *siguiente* a la
señal, spread completo, comisión, slippage extra en los stops, y **si en la
misma vela se tocan stop y objetivo se asume que saltó el stop**. Sin datos de
tick es imposible saber el orden real intravela, así que el motor siempre elige
el peor caso. El resultado que veas es un techo, no una promesa.

**3. El bot no envía órdenes.** Detecta el setup, calcula stop, objetivos y
tamaño, y avisa. La ejecución la confirmas tú. Automatizar la ejecución antes
de tener walk-forward positivo + 3 meses de demo es la forma más rápida de
convertir un error de programación en una pérdida real.

---

## El orden correcto para ponerlo en marcha

1. `python run.py demo` — comprueba que todo funciona (datos sintéticos).
2. Descarga **2 años como mínimo** de M15 reales y lanza `backtest`.
3. `walkforward` — **si el resultado fuera de muestra es negativo, para.** Los
   parámetros estaban sobreajustados; no es cuestión de afinar más.
4. Demo 3 meses, sin tocar parámetros.
5. Real con el tamaño mínimo, 1 mes.
6. Sólo entonces, subir tamaño, y de forma gradual.

Con menos de ~100 operaciones no hay conclusión posible. El optimizador lo
aplica de oficio: penaliza las muestras pequeñas y, por debajo de 30
operaciones fuera de muestra, devuelve `MUESTRA INSUFICIENTE` en lugar de un
veredicto. Un 71 % de aciertos sobre 7 operaciones no es una estrategia, es
suerte con buena presentación.

---

## Pruebas

```bash
python -m unittest discover -s tests -v
```

32 pruebas. La que más importa es `test_sin_lookahead`: genera las señales
sobre el histórico completo y sobre el mismo histórico truncado a la mitad, y
exige que coincidan **exactamente**. Si el motor mirase al futuro, no
coincidirían. También se verifica la aritmética de salidas (50 % en 1R + 50 %
en 3R = 2R exactos), la prioridad del stop cuando una vela toca stop y objetivo,
y que una cuenta de 10 USD con lote 0,01 rechaza la operación. La estrategia de
rango NY tiene 16 pruebas propias con días construidos a mano: verifican el
filtro de color, que un cierre fuera del rango no cuenta como barrido, y que la
entrada es siempre en la apertura de la vela siguiente.

---

## Aviso

Software educativo y de análisis. No es asesoramiento financiero. El trading
apalancado puede hacerte perder todo el capital. Los resultados de un backtest
no predicen resultados futuros. Prueba siempre en demo antes de arriesgar
dinero real.
