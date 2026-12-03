# Explicación por partes — modelo STRATA-SE (cifras reales de `python modelo.py`)

## 1. ¿Qué es el modelo?
Clasificador binario que estima, al momento de cada corte mensual, la probabilidad de
que un cliente se atrase en las **2 próximas cuotas** (`atraso_2_cuotas`). Se entrenan
**tres algoritmos** con el mismo split y gana el de mayor AUC: **regresión logística**
(AUC 0,7206) frente a Random Forest (0,7053) y Gradient Boosting (0,7154). Los datos
son **100 % sintéticos** (n=20000, semilla 42): el target sale de una función de
riesgo latente + ruido, no está fabricado para que el modelo acierte.

## 2. Cada feature y por qué importa (15, todas disponibles en el corte)
| Feature | Por qué importa |
|---|---|
| `mora_30d` | mora actual: el mejor indicador directo (importancia 0,5378) |
| `num_creditos` | sobreendeudamiento en la cartera (0,3287) |
| `antiguedad_meses` | historial largo = cliente probado (0,3079) |
| `tasa_mora_historica` | pagos atrasados/12 m: comportamiento previo (0,2350) |
| `riesgo_score` | score interno de riesgo (0,1146) |
| `mora_x_riesgo` | interacción: mora con score alto pesa más (0,1026) |
| `ratio_cuota_ingreso` | cuota/ingreso: esfuerzo de pago (0,0859) |
| `monto_soles` | monto expuesto (0,0808) |
| `plazo_meses` | plazos largos (≥18) empeoran el cumplimiento (0,0804) |
| `cuota_mensual` | anualidad con tasa 18–38 % según score (0,0464) |
| `pagos_atrasados_12m` | conteo de retrasos en 12 meses (0,0370) |
| `ingreso_mensual` | capacidad de pago (0,0209) |
| `ratio_monto_ingreso` | interacción monto×ingreso (0,0109) |
| `mes_corte` | estacionalidad (nov–ene sube la mora; conocida al puntuar) (0,0108) |
| `exposicion_anual` | interacción monto×plazo (0,0069) |

## 3. Split temporal: por qué evita fuga
Train = **primeros 70 % por fecha** (14000 filas, hasta 2024-02-15); test = **últimos
30 %** (6000 filas, desde 2024-03-15). Sin barajar antes del corte:
`max(fecha_train) < min(fecha_test)`. Así el modelo **nunca entrena con meses
posteriores a los que evalúa**: no puede "recordar" el futuro. Las features se
recalculan solo con columnas existentes en el corte; `fecha_corte`, `cliente_id`,
`aprobado` y el propio target quedan excluidos.

## 4. Qué mide AUC
Probabilidad de que un cliente que **sí** se atrasa puntúe más alto que uno que no:
0,5 = azar, 1,0 = perfecto. Medido en test: logística **0,7206**, Random Forest
0,7053, Gradient Boosting 0,7154 (las tres entre 0,5 y 1,0).

## 5. Qué mide Brier
Error cuadrático medio de la probabilidad estimada (mide calibración + discriminación):
0 = perfecto, peor cuanto más se equivoca en sus porcentajes. Medido: logística
**0,1515**, Random Forest 0,1547, Gradient Boosting 0,1530.

## 6. El umbral 0,35
Quien supera 0,35 se marca para alerta. Modelo elegido: matriz
TN=4123 FP=524 FN=805 TP=548 → **sensibilidad 40,50 %** (de 1353 atrasos reales en
test, detecta 548), especificidad 88,72 %, precisión 51,12 %, tasa de alerta 17,87 %.

## 7. El top-10 %
Umbral de **capacidad**: solo se alerta al peor 10 % de la cartera. Se deriva del
percentil 90 de las scores de **train** (0,5009), sin tocar etiquetas de test.
Resultado en test: alerta real 9,17 %, precisión **59,82 %**, sensibilidad 24,32 %.

## 8. Comparación con el 0,744 del original
FASE 1: AUC **0,744** y sensibilidad **5,5 %** al 0,35. Aquí: AUC **0,7206**
(−0,0234) pero sensibilidad **40,50 %** al mismo umbral. No son cifras comparables:
dataset, target y generador distintos; solo sirve como referencia de línea base.
Los datos siguen siendo sintéticos: esto **no** valida el modelo en producción.
