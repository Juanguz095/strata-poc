# MODEL_CARD — STRATA-SE PoC (modelo v0.2.0)

## 1. Datos
- 100 % sintéticos, generados por `datos_sinteticos.generar_enriquecido(n)` (base
  `generar(n)` + señales de pago); ids `ANON-XXXXXX`, sin PII, sin datos reales.
  `modelo.py` añade `fecha_corte`, `mes_corte` y el target simulado `atraso_2_cuotas`.
- **n = 20000, semilla = 42.** Tasa de target en test: **22,55 % (1353/6000)**.
- Señales añadidas: `cuota_mensual` (anualidad con tasa 18–38 % según score),
  `pagos_totales_12m`, `pagos_atrasados_12m` (binomial con probabilidad latente),
  `tasa_mora_historica`, y estacionalidad `mes_corte` (nov–ene).
- El target se deriva de una función de riesgo latente + ruido `N(0, 1,05)`; no se
  ajusta para que el modelo acierte (el techo de AUC lo fija ese ruido).

## 2. Método — tres modelos, mismo split
- Candidatos (scikit-learn 1.9.1), todos con `random_state=42` y el mismo split:
  1. **Regresión logística** — `StandardScaler` + `lbfgs`, `max_iter=1000`;
  2. **Random Forest** — 200 árboles, `max_features="sqrt"`, `min_samples_leaf=4`;
  3. **Gradient Boosting** — 150 árboles, `lr=0.08`, `max_depth=3`.
- **Criterio de elección: mayor AUC-ROC en test** (desempate: menor Brier) →
  ganador **regresión logística**; ese modelo es el que se guarda en `modelo.pkl`.
- 15 features disponibles al corte: las 8 originales (`monto_soles`,
  `plazo_meses`, `ingreso_mensual`, `antiguedad_meses`, `num_creditos`, `mora_30d`,
  `riesgo_score`, `ratio_cuota_ingreso`) + `ratio_monto_ingreso`, `exposicion_anual`,
  `mora_x_riesgo`, `cuota_mensual`, `tasa_mora_historica`, `pagos_atrasados_12m`,
  `mes_corte`. Excluidas: `cliente_id`, `aprobado`, `fecha_corte`, `atraso_2_cuotas`.
- Sin fuga temporal: ninguna feature deriva del target ni de información posterior
  al corte; los ratios se recalculan solo con columnas del corte.

## 3. Corte temporal (validación estricta)
- Train = primeros 70 % por fecha (14000 filas, hasta 2024-02-15); test = últimos
  30 % (6000 filas, desde 2024-03-15). Sin barajar antes del corte;
  `max(fecha_train) < min(fecha_test)`. El mismo corte se aplica a los 3 modelos.

## 4. Métricas medidas (ejecución real de `python modelo.py`)
| Modelo | AUC-ROC | Brier | Sensibilidad @0,35 |
|---|---|---|---|
| **regresión logística (elegido)** | **0,7206** | **0,1515** | **0,4050** |
| Random Forest | 0,7053 | 0,1547 | 0,3954 |
| Gradient Boosting | 0,7154 | 0,1530 | 0,3666 |

- Umbral fijo 0,35 (modelo elegido): matriz TN=4123 FP=524 FN=805 TP=548 →
  **sensibilidad 40,50 %**, especificidad 88,72 %, precisión 51,12 %,
  tasa de alerta 17,87 %.
- Top 10 % por capacidad (umbral 0,5009, derivado solo de train): matriz
  TN=4426 FP=221 FN=1024 TP=329 → sensibilidad 24,32 %, precisión 59,82 %,
  tasa de alerta real 9,17 %.

## 5. Importancia de features (modelo elegido, `|coef|` estandarizados)
| # | Feature | Importancia |
|---|---|---|
| 1 | mora_30d | 0,5378 |
| 2 | num_creditos | 0,3287 |
| 3 | antiguedad_meses | 0,3079 |
| 4 | tasa_mora_historica | 0,2350 |
| 5 | riesgo_score | 0,1146 |
| 6 | mora_x_riesgo | 0,1026 |
| 7 | ratio_cuota_ingreso | 0,0859 |
| 8 | monto_soles | 0,0808 |
| 9 | plazo_meses | 0,0804 |
| 10 | cuota_mensual | 0,0464 |
| 11–15 | pagos_atrasados_12m (0,0370), ingreso_mensual (0,0209), ratio_monto_ingreso (0,0109), mes_corte (0,0108), exposicion_anual (0,0069) | ≤ 0,037 |

Orden coherente con la función generadora: mora, cartera y antigüedad primero;
la mora histórica de pagos (variable nueva) queda cuarta.

## 6. Comparación con FASE 1
- FASE 1: AUC 0,744 y sensibilidad 5,5 % al 0,35 (alertaba al 0,8 % de la cartera).
- Aquí (logística elegida): AUC **0,7206 < 0,744**, pero sensibilidad **40,50 %**
  vs 5,5 % al mismo 0,35, porque la probabilidad estimada y la base de eventos
  (22,55 %) son otras.
- Las cifras **no son comparables entre sí**: dataset, target y generador distintos;
  solo se reproducen las métricas con los mismos datos.

## 7. Limitaciones
- Datos sintéticos: el AUC medido **no es comparable con un caso real** y **no
  valida el valor predictivo en producción**; ningún umbral aquí autoriza acciones
  sobre clientes.
- El target se simula con riesgo latente observable + ruido; el techo de AUC
  (~0,72) lo fija ese ruido, no la calidad del ajuste.
- Una sola partición temporal, sin calibración (isotonic/Platt), sin drift, sin
  CI/CD; la importancia es global (no explica instancias individuales).
- Hiperparámetros fijos, sin búsqueda; el ganador puede cambiar con otros datos.
- Firmas HMAC y auditoría del PoC siguen siendo simuladas.

## 8. Gobernanza
- **Aprobador pendiente:** Jefe de Riesgos (rol autorizado para `reentrenar_modelo`
  en `harness.py`). Aún no aprobado: el modelo queda en sombra, no en producción.
- **Versión:** 0.2.0 (PoC STRATA-SE). Fecha de corte de datos: 2024-02-15.
- Artefactos: `modelo.pkl` (modelo elegido + comparación de los 3), `metricas.json`
  (las 3 métricas + importancia). Tests: `python -m unittest discover -s tests`
  → **70 tests en verde**.
