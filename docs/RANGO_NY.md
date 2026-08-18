# Estrategia: RANGO NY + toma de liquidez (XAU/USD, M30)

Implementación literal de las reglas que te pasaron, con los tres puntos que la
especificación dejaba abiertos resueltos de forma explícita y configurable.

## Las reglas, tal como están programadas

1. **Rango**: máximo y mínimo entre las **10:00 y las 13:00 hora de Uruguay**
   (UTC−3). Son 6 velas de M30.
2. Pasada esa hora, se busca la **toma de liquidez** en M30: el precio deja una
   mecha fuera del rango y **cierra otra vez dentro**.
3. **Siempre al cierre de la vela M30.** Nada se decide en vela viva.
4. **Filtro de color** — el que descarta la mayoría de los barridos falsos:
   - barrido del **máximo** → la vela debe cerrar **roja** → **venta**
   - barrido del **mínimo** → la vela debe cerrar **verde** → **compra**
   - cualquier otra combinación se descarta, aunque haya habido barrido.
5. **Dos operaciones con el mismo stop**:
   - **A** → R:R 1:1,2 (o mitad del rango, configurable)
   - **B** → TP en el extremo opuesto del rango
6. **Entrada** en la apertura de la vela siguiente. Sin cambiar de temporalidad.
7. **Stop** unos puntos más allá de la mecha del barrido (`sl_buffer`, por
   defecto 0,50 USD en oro).

## Las tres decisiones que tuve que tomar

Tu especificación no las cerraba. Están todas en `config.yaml`, cámbialas si
tenías otra cosa en mente:

**1. "R:R 1:1,2 **o** mitad del rango"** — lo dejé en `tp_a_mode`:
- `rr` *(por defecto)* → siempre 1,2R
- `mid_range` → siempre la mitad del rango
- `nearest` → el que llegue antes de los dos

Con una regla añadida en los tres casos: **A nunca puede quedar más lejos que
B**. Si el rango es estrecho comparado con el stop, 1,2R cae más allá del
extremo opuesto y la operación A dejaría de tener sentido; en ese caso A se
recorta hasta B. Lo verás en el listado cuando `rr_a` sea menor de 1,20.

**2. Hasta cuándo se busca el barrido** — no lo decías. Puse `sweep_end:
"18:00"` (hora de Uruguay) y **una sola señal por día**, la primera válida. Si
quieres permitir un segundo barrido, sube `max_signals_per_day`.

**3. Cuánto se arriesga en total** — dices "abro 2 operaciones", pero no si cada
una lleva tu riesgo completo. Por defecto `split_risk: true`: **el riesgo que
configuras es el total de las dos juntas**, media unidad cada una. Ponlo en
`false` si tu intención era arriesgar el importe completo en cada una — pero
lee antes el apartado siguiente.

## Lo más importante: tus dos operaciones son una sola

A y B comparten entrada y comparten stop. Eso significa que **cuando salta el
stop, saltan las dos**. No son dos apuestas independientes: son una única
apuesta con una salida escalonada.

La consecuencia práctica: si pones tu 1 % de riesgo en cada una, tu riesgo real
por señal es del **2 %**, no del 1 %. Es el error de contabilidad más caro de
este tipo de esquemas, porque parece diversificación y no lo es.

Por eso `split_risk: true` viene activado. Con él, tu estructura equivale a:
*entro con una posición, cierro la mitad en 1,2R y dejo correr el resto hasta el
extremo del rango* — que es exactamente lo mismo, pero contando bien.

El desglose del backtest te lo muestra por separado, porque los dos perfiles no
se parecen en nada:

```
operacion  trades  win_rate_%  R_medio  rr_objetivo_medio
        A     129        36.4   -0.261               1.09
        B     129        28.7   -0.170               3.30
```

A acierta más y gana poco; B acierta menos y gana mucho. Lo normal es que **B
sea la que aporta la esperanza** y A sólo suavice la curva.

## El detalle horario que te va a morder

Uruguay **no cambia de hora** (UTC−3 todo el año). Nueva York **sí**. Tu ventana
10:00–13:00 cae en:

- **08:00–11:00 ET** en invierno del hemisferio norte
- **09:00–12:00 ET** en verano

Es decir, medio año tu rango arranca **antes** de la apertura de la bolsa de
Nueva York (9:30 ET) y medio año **después**. No es lo mismo: la primera media
hora tras la apertura es donde se concentra el barrido de liquidez.

Si lo que buscas es "el rango antes de la apertura de NY", entonces el horario
correcto no es fijo en hora uruguaya: es fijo en hora de Nueva York. Cambia
`tz: America/New_York` y ajusta las horas. **Compruébalo en el backtest con las
dos configuraciones antes de decidir** — es la primera variante que yo probaría.

## Tamaño de cuenta necesario

Esto es lo que hay que mirar antes que ningún backtest. Con oro:

| Stop típico | Riesgo con 0,01 lotes | Cuenta necesaria al 2 % (total) |
|---|---|---|
| 3 USD | 3 USD | ~150 USD |
| 5 USD | 5 USD | ~250 USD |
| 8 USD | 8 USD | ~400 USD |

El lote mínimo del oro (0,01 = 1 onza) mueve **1 USD por cada dólar** que se
mueve el metal. No hay forma de bajar de ahí salvo cuenta cent.

**Con 10 USD esta estrategia no es operable**, y el motor te lo dirá: descarta
la señal y cuenta cuántas descartó. En el backtest de ejemplo fueron 64. Para
practicarla ahora mismo tienes dos vías honestas: demo, o cuenta cent donde
0,01 lotes de oro equivalgan a céntimos.

## Cómo ejecutarla

```bash
python run.py nyrange --detalle
```

Con datos reales: en `config.yaml`, pon `mercado.fuente: csv` y exporta el M30
de XAUUSD desde TradingView, o usa `yfinance` con `GC=F`. Ojo con `GC=F`: son
**futuros** del oro, no el spot XAU/USD del bróker — los horarios y el rango
diario no son idénticos. Para operar en serio, exporta el histórico de tu propio
bróker.

En TradingView: [`pinescript/ny_range_sweep.pine`](../pinescript/ny_range_sweep.pine).
Te dibuja el rango, marca los barridos y lanza dos alertas — una de aviso al
cerrar la vela del barrido, y otra con los niveles exactos en la apertura de la
vela de entrada.

## Antes de arriesgar dinero

Esta familia de estrategias (barrido de liquidez del rango de sesión) es real y
la usa mucha gente; no es humo. Pero eso no dice nada sobre **tu** versión
concreta con **estos** parámetros. Lo que hay que comprobar, en este orden:

1. **Mínimo 2 años de M30 reales de tu bróker.** Son ~1 señal al día como mucho:
   dos años son unas 250-400 operaciones, que ya es muestra suficiente.
2. Mira el desglose A/B por separado. Si B no tiene esperanza positiva, la
   estrategia no funciona por mucho que A parezca cómoda.
3. Prueba `tz: America/New_York` contra `America/Montevideo`. Si los resultados
   cambian mucho, el horario es el parámetro de verdad y hay que fijarlo con
   criterio, no por costumbre.
4. Revisa cuántas señales caen en días de **FOMC, CPI y NFP**. En el oro esos
   días el barrido de liquidez es otra cosa completamente distinta.
5. Sólo entonces: demo 3 meses.

Los números que salen con `fuente: synthetic` **no valen para nada** — la serie
sintética no tiene barridos de liquidez reales, sólo ruido. Sirven para
comprobar que el motor corre, nada más.
