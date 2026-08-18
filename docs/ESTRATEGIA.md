# Estrategia MTF-Zone (zona en temporalidad alta → gatillo en temporalidad baja)

## 0. Antes de nada: la cifra del 80-90%

No existe una estrategia que gane el 80-90 % de las operaciones **y** sea
rentable de forma sostenida. Quien la vende, vende el curso, no la estrategia.

La razón es aritmética, no pesimismo:

| Relación riesgo:beneficio | % de aciertos para NO perder |
|---|---|
| 1:1 | 50,0 % |
| 1:2 | 33,3 % |
| 1:3 | 25,0 % |
| 3:1 (stop 3× el objetivo) | 75,0 % |
| 5:1 | 83,3 % |

Fíjate en las dos últimas filas: **sí se puede tener un 80-90 % de aciertos**,
pero sólo poniendo un stop enorme frente a un objetivo pequeño. Esa curva de
resultados sube suave durante meses y devuelve todo en dos operaciones. Es la
firma clásica de las cuentas que revientan (martingala, rejilla, "recovery").

Lo que sí se puede sostener con trabajo:

- **Aciertos del 40-55 %** con R:R de 1:2 a 1:3.
- **Profit factor 1,3-1,8** — por encima de 2,0 sostenido en años, sospecha del backtest.
- **Esperanza de +0,15R a +0,35R** por operación.
- **Drawdowns del 15-25 %** como parte normal del negocio, no como accidente.

La fórmula que manda es la esperanza matemática:

```
esperanza = (%aciertos × R_medio_ganador) − (%fallos × R_medio_perdedor)
```

Con 45 % de aciertos y ganadores de 2,5R: `0,45×2,5 − 0,55×1 = +0,58R`. Eso es
un negocio. Con 90 % de aciertos y perdedores de 8R: `0,90×1 − 0,10×8 = +0,10R`
… hasta que llegan dos pérdidas seguidas y te barren la cuenta.

**Traducción práctica: deja de perseguir el % de aciertos y persigue la
esperanza. Es la única variable que paga las facturas.**

---

## 1. La lógica de la estrategia

Es exactamente tu método —zona en temporalidad grande, ejecución en la
pequeña— pero con reglas cerradas para que no dependa de cómo te levantes.

```
   H4 / D1                          M15 / M5
   ─────────                        ─────────
   ¿Dónde estoy?                    ¿Qué hace el precio aquí?
   · Sesgo estructural (BOS/CHoCH)   · CHoCH de micro-estructura
   · Zonas de oferta/demanda         · Vela de rechazo
   · Zona fresca (0-1 toques)        · Stop tras el extremo de la reacción
```

### Paso 1 — Sesgo en HTF (H4 o D1)
El precio hace máximos y mínimos crecientes → sesgo alcista. Decrecientes →
bajista. El código lo formaliza con rupturas de swing confirmadas (BOS) y
cambios de carácter (CHoCH). Filtro opcional: precio por encima/debajo de la
EMA 200 del HTF.

**Sin sesgo claro, no hay operación.** El módulo devuelve 0 y no arma nada.

### Paso 2 — Zonas en HTF
Dos tipos, ambos calculados sólo con velas cerradas:

- **Order block**: la última vela contraria antes del impulso que rompió
  estructura. Es donde quedó el desequilibrio de órdenes.
- **FVG / imbalance**: hueco de tres velas que el precio dejó sin negociar.

Una zona vale si: es **fresca** (0-1 toques), **no está mitigada** (el precio no
la ha atravesado por completo), **no es demasiado antigua** y **no es demasiado
ancha** (más de 3× el ATR del HTF ya no es una zona, es una región).

### Paso 3 — Gatillo en LTF (M15 o M5)
El precio entra en la zona y el setup queda **armado** durante 20 velas. Para
entrar hacen falta dos cosas:

1. **CHoCH de micro-estructura**: el precio rompe el último micro-máximo
   formado *dentro de la reacción*. No el máximo macro — cuando rompe ese, el
   movimiento ya se fue.
2. **Vela de confirmación**: envolvente o pin bar, en la reacción o en la
   propia ruptura.

Si en 20 velas no pasa, el setup se cancela. Si el precio cierra al otro lado
de la zona, se cancela inmediatamente: la zona ha fallado.

### Paso 4 — Salidas definidas ANTES de entrar
- **Stop**: detrás del extremo de la reacción + 0,5 ATR de colchón. Mínimo
  1 ATR, máximo 5 ATR (si hace falta más, la operación no vale la pena).
- **TP1 = 1R**: cierras el 50 % y mueves el stop a break-even. A partir de ahí
  la operación es gratis.
- **TP2 = 3R** o la zona opuesta del HTF, lo que llegue antes.
- **Salida por tiempo**: 96 velas (1 día en M15). Una operación que no se mueve
  es capital inmovilizado con riesgo.

---

## 2. ¿Es recomendable el cambio automático de temporalidad?

**Sí, y es la mejor parte de automatizarlo — pero con un matiz importante.**

Lo bueno: cuando lo haces a mano, cambias de H4 a M15 *después* de decidir que
te gusta la zona. Ese orden es el problema: ya llevas un sesgo encima y en M15
siempre encuentras una excusa para entrar. El bot fija las dos temporalidades
antes de mirar el gráfico, así que no puede autoengañarse.

El matiz: el peligro real no es cambiar de temporalidad, es **cambiar de
temporalidad para justificar una entrada**. Si el M15 no da el gatillo y bajas
a M5, y luego a M1, ya no estás analizando: estás negociando contigo mismo.
En el código eso es imposible por diseño — `htf` y `ltf` son parámetros fijos.

**Combinaciones que funcionan** (relación 8:1 a 24:1 entre temporalidades):

| Zona (HTF) | Gatillo (LTF) | Para qué |
|---|---|---|
| D1 | H1 | Swing, 2-5 operaciones/mes, poco tiempo delante de la pantalla |
| H4 | M15 | **El equilibrio por defecto.** Intradía sereno |
| H1 | M5 | Intradía activo, exige estar delante |
| M15 | M1 | Scalping. Con 10 USD, el spread te come. No lo recomiendo |

Salto demasiado corto (H4→H1) y el gatillo no aporta precisión. Demasiado largo
(D1→M1) y el ruido de la temporalidad pequeña no tiene nada que ver con la
zona grande.

---

## 3. Noticias: cuándo apartarse

El mejor análisis técnico del mundo no sobrevive a un dato macro. La regla es
sencilla: **no tener posición abierta ni órdenes 30 minutos antes ni 15 después**
de un dato de alto impacto.

Lo que de verdad mueve el mercado:

| Evento | Frecuencia | Qué mueve |
|---|---|---|
| Decisión de tipos Fed / FOMC | 8 al año | Todo. Dólar, oro, índices, cripto |
| NFP (empleo EE. UU.) | 1er viernes del mes, 12:30 UTC | USD, oro, índices |
| CPI EE. UU. | mensual, 12:30 UTC | Todo |
| BCE / BoE | mensual | EUR, GBP |
| Inventarios de crudo (EIA) | miércoles 14:30 UTC | Petróleo |
| Inventarios de gas natural | jueves 14:30 UTC | Gas (movimientos brutales) |
| Resultados NVDA / TSLA | trimestral | La acción ±10 % en el after-hours |

En `config.yaml` los cargas en `news_blackout` y el bot no genera señales en
esa ventana. El calendario lo sacas de ForexFactory o Investing; el bot no lo
descarga solo a propósito: prefiero que lo revises tú cada domingo, porque ese
repaso semanal es la mitad del trabajo.

---

## 4. Particularidades por mercado

- **EURUSD, GBPUSD**: los más limpios para esta estrategia. Spread bajo, buen
  respeto de zonas. Empieza aquí.
- **USDJPY**: tendencias largas y limpias, pero cuidado con las intervenciones
  del Ministerio de Finanzas japonés.
- **Oro (XAUUSD)**: respeta muy bien las zonas de H4, pero su ATR es enorme.
  El stop en dólares es grande → con 10 USD casi nunca es operable. Es el
  instrumento que más cuentas pequeñas destruye.
- **Petróleo / gas**: el gas natural es el instrumento más volátil que ofrece
  un bróker retail. No es sitio para una cuenta pequeña.
- **Cripto**: 24/7, así que el filtro de sesión sobra (`sessions: []`). Los
  fines de semana la liquidez cae y las zonas se respetan peor. BTC y ETH
  funcionan; las alts se saltan cualquier zona.
- **NVDA, TSLA**: sólo en horario regular de EE. UU. (13:30-20:00 UTC). Los
  gaps de apertura invalidan stops: en acciones el stop puede ejecutarse muy
  por debajo. Y los resultados trimestrales son una lotería — fuera esos días.

---

## 5. Checklist antes de cada operación

Imprímelo. Si falla uno solo, no hay operación.

- [ ] ¿El HTF tiene sesgo claro? (estructura + EMA 200)
- [ ] ¿La zona es fresca (0-1 toques) y no está mitigada?
- [ ] ¿La zona tiene un ancho razonable (< 3 ATR del HTF)?
- [ ] ¿El LTF ha dado CHoCH a favor **y** vela de confirmación?
- [ ] ¿El stop cabe en 1-5 ATR y está detrás de una estructura real?
- [ ] ¿El objetivo a 3R tiene camino libre hasta la siguiente zona opuesta?
- [ ] ¿El riesgo en dinero es ≤ 2 % de la cuenta?
- [ ] ¿Estoy fuera de la ventana de noticias?
- [ ] ¿Estoy en sesión de Londres o Nueva York?
- [ ] ¿He apuntado la operación en el diario ANTES de abrirla?

---

## 6. El orden correcto de puesta en marcha

1. **Backtest** con datos reales (mínimo 2 años, mínimo 100 operaciones).
2. **Walk-forward** — si el resultado fuera de muestra es negativo, la
   estrategia está sobreajustada. Vuelve al paso 1, no al bróker.
3. **Demo 3 meses** con los mismos parámetros. Sin tocar nada.
4. **Real con el tamaño mínimo** durante 1 mes.
5. Sólo entonces, subir tamaño — y de forma gradual.

Saltarse pasos no acelera nada: sólo cambia el momento en que descubres que no
funcionaba, y lo cambia por uno en el que ya has pagado.
