# Gestión de riesgo — y la respuesta honesta a "¿qué stop loss me recomiendas?"

## 1. La respuesta corta

**Nunca un stop fijo en pips. Siempre un stop estructural validado por ATR.**

```
stop = extremo de la reacción en la zona  ±  0,5 × ATR(14) de la temporalidad de entrada
límites: mínimo 1 ATR, máximo 5 ATR
```

Rangos típicos que salen de esa fórmula:

| Entrada en | Instrumento | Stop habitual | Objetivo (3R) |
|---|---|---|---|
| M5 | EURUSD | 8-15 pips | 24-45 pips |
| **M15** | **EURUSD** | **15-30 pips** | **45-90 pips** |
| H1 | EURUSD | 30-60 pips | 90-180 pips |
| M15 | GBPUSD | 20-40 pips | 60-120 pips |
| M15 | Oro (XAUUSD) | 3-8 USD | 9-24 USD |
| M15 | BTCUSD | 250-600 USD | 750-1800 USD |

Por qué no un número fijo: un stop de 20 pips en EURUSD un martes tranquilo es
holgado; el mismo stop diez minutos después del CPI es una donación. El ATR se
adapta solo; un número fijo, no.

**Y la regla que va antes que el stop: el stop lo pone la estructura, el
tamaño de la posición lo pone tu cuenta.** Nunca al revés. En el momento en que
acortas el stop "para que quepa el lote", has dejado de operar una estrategia.

---

## 2. Tu caso concreto: 10 USD

Vamos con los números reales, sin adornos.

Con un bróker estándar (lote mínimo 0,01 = **0,10 USD/pip** en EURUSD):

- Stop de 20 pips × 0,10 USD = **2,00 USD de riesgo = el 20 % de tu cuenta.**
- Cinco fallos seguidos —algo que ocurre con total normalidad en cualquier
  estrategia sana— y tienes 3,30 USD.

**Con 10 USD y lote 0,01, no existe un stop razonable. Ninguno.** Esto no se
arregla con una estrategia mejor: es aritmética del tamaño de contrato.

### Lo que sí funciona: cuenta nano / cent

Necesitas un bróker con **lote mínimo 0,001** (nano) o una cuenta *cent*, donde
1 pip = **0,01 USD** en EURUSD:

| Stop | Riesgo con 0,001 lotes | % de una cuenta de 10 USD | ¿Viable? |
|---|---|---|---|
| 10 pips | 0,10 USD | 1,0 % | Sí — pero el spread te come (ver §3) |
| **20 pips** | **0,20 USD** | **2,0 %** | **Sí. Este es tu punto óptimo** |
| 30 pips | 0,30 USD | 3,0 % | Aceptable |
| 50 pips | 0,50 USD | 5,0 % | Límite. El bot lo marca en amarillo |
| 80 pips | 0,80 USD | 8,0 % | No. El bot lo rechaza |

Compruébalo tú mismo:

```bash
python run.py size --equity 10 --sl-pips 20
```

El bot aplica un **tope duro** (`max_risk_pct_hard: 5.0`): si el lote mínimo
obliga a arriesgar más del 5 %, descarta la señal y te dice por qué. No es un
fallo, es la función más valiosa del programa: **la operación que no haces es
la que te deja seguir operando el mes que viene.**

### Y el oro, el gas, NVDA…

Con 10 USD, no. El ATR del oro en M15 ronda los 2-4 USD y un stop estructural
son 5-8 USD. Con el lote mínimo del oro (0,01 lotes = 1 oz, **1 USD por cada
dólar que se mueve el oro**), ese stop arriesga **5-8 USD**: entre el 50 % y el
80 % de tu cuenta en una sola operación. El bot te lo dirá directamente:
`NO OPERABLE`.

Para operar oro con un riesgo del 2 % y un stop de 5 USD necesitas unos
**250 USD** de cuenta. Con las dos operaciones simultáneas de la estrategia de
rango NY, unos **500 USD**.

---

## 3. El coste que se lleva las cuentas pequeñas: el spread

Esto es lo que casi nadie te cuenta y es lo que más pesa con 10 USD:

| Tu stop | Spread 1 pip = | 
|---|---|
| 10 pips | **10 % de tu riesgo, en cada operación** |
| 20 pips | 5 % |
| 30 pips | 3,3 % |
| 50 pips | 2 % |
| 80 pips | 1,2 % |

Con stops de 10 pips necesitas que la estrategia sea un 10 % mejor sólo para
empatar con el bróker. Por eso el scalping de M1 en cuentas pequeñas casi
siempre pierde: la estrategia puede ser correcta y la cuenta bajar igual.

**Conclusión operativa: con 10 USD, opera en M15 con stops de 20-30 pips. No
bajes a M1/M5.** Es contraintuitivo —parece que con poco dinero hay que ir a
temporalidades pequeñas— pero es justo al revés.

---

## 4. Cuánto arriesgar por operación

Monte Carlo real: 200 operaciones, estrategia con esperanza de +0,35R
(45 % de aciertos, ganadores de 2R), partiendo de 10 USD:

| Riesgo/op | Mediana final | Percentil 5 | Prob. de perder la mitad | Drawdown p95 |
|---|---|---|---|---|
| 1 % | 19,67 USD | 14,17 | 0,0 % | 15 % |
| **2 %** | **36,97 USD** | **19,23** | **0,0 %** | **29 %** |
| 3 % | 66,44 USD | 25,03 | 0,1 % | 41 % |
| 5 % | 188,34 USD | 37,55 | 1,3 % | 60 % |
| 10 % | 1 238,76 USD | 52,32 | 16,3 % | 87 % |
| 20 % | 3 100,43 USD | 6,58 | **52,5 %** | 99,5 % |

Lee la última fila despacio: arriesgando el 20 % la mediana es espectacular
—3 100 USD— y aun así **más de la mitad de las veces pierdes la mitad de la
cuenta por el camino**, y en el 5 % peor de los casos terminas con 6,58 USD.
La mediana de una lotería no es tu resultado esperado; es el titular con el
que te venden el curso.

**Recomendación para ti: 2 %.** Con 10 USD son 0,20 USD por operación. Sí, es
poco. También lo es la cuenta. Ese es el punto: los 10 USD sirven para
aprender el proceso sin mentirte, no para vivir de ello.

Y esa misma tabla, con la estrategia del "90 % de aciertos" (90 % de ganadores
de 0,2R contra un 10 % de perdedores de 5R): probabilidad de perder dinero
**100 %**, drawdown mediano del 76 %. Nueve de cada diez operaciones ganadoras
y una ruina matemáticamente segura.

---

## 5. Reglas de supervivencia

1. **Máximo 1 operación abierta.** Dos operaciones correlacionadas (EURUSD y
   GBPUSD a la vez) son una sola operación al doble de tamaño.
2. **Máximo 2 pérdidas al día.** A la segunda, cierras la plataforma. La
   tercera operación de un mal día casi nunca es análisis, es revancha.
3. **Máximo 6 % de pérdida semanal.** Se alcanza, se para hasta el lunes.
4. **Nunca mover el stop en contra.** Jamás. Si te descubres justificándolo,
   esa es exactamente la operación que se lleva la cuenta.
5. **TP1 en 1R y stop a break-even.** Convierte una operación arriesgada en
   una operación gratis. Es lo que baja el drawdown de verdad.
6. **Diario obligatorio.** Captura del gráfico, motivo de entrada, cómo te
   sentías. Sin registro no hay mejora, sólo repetición.
7. **Apalancamiento: es margen, no tamaño.** El 1:500 no te hace ganar más;
   sólo te deja abrir posiciones que no deberías. Tu tamaño lo decide el
   riesgo en dinero, nunca el margen disponible.

---

## 6. Expectativas realistas con 10 USD

Con una estrategia sólida (+0,3R de esperanza), 2 % de riesgo y 8 operaciones
al mes, la cuenta crece alrededor de un 5 % mensual. Sobre 10 USD son
**0,50 USD al mes**. Doblar la cuenta lleva más de un año.

Esto no es un fallo de la estrategia ni del bot: es lo que significa operar con
10 USD. Ninguna estrategia arregla la falta de capital, y toda la que promete
hacerlo lo intenta subiendo el riesgo, que es exactamente la fila del 20 % de
la tabla de arriba.

**El uso correcto de esos 10 USD**: comprobar que ejecutas el plan con dinero
real delante —que es psicológicamente muy distinto a la demo— mientras
capitalizas aparte. Con 500-1 000 USD y las mismas reglas, ese +0,3R por
operación empieza a significar algo. Con 10 USD, lo que estás comprando es el
hábito. Que no es poco: es lo único que después escala.
