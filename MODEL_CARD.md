# MODEL_CARD — STRATA-SE PoC (modelo v0.1.0)

## 1. Datos
- 100 % sintéticos, generados por `datos_sinteticos.generar(n)`; ids `ANON-XXXXXX`, sin PII,
  sin datos reales. `modelo.py` solo añade `fecha_corte` (20 cortes mensuales, base 2023-01-15)
  y el target simulado `atraso_2_cuotas`.
- n = 5000, semilla = 42. Tasa de target en test: 22,3 % (335/1500).

## 2. Método
- Regresión logística scikit-learn 1.9.1 (`StandardScaler` + `lbfgs`, `max_iter=1000`,
  `random_state=42`). 8 features disponibles al corte: monto_soles, plazo_meses,
  ingreso_mensual, antiguedad_meses, num_creditos, mora_30d, riesgo_score,
  ratio_cuota_ingreso. Excluidas: `cliente_id`, `aprobado`, `fecha_corte`, `atraso_2_cuotas`.
- Sin fuga temporal: ninguna feature es ni deriva del target ni de información posterior al corte.

## 3. Corte temporal (validación estricta)
- Train = primeros 70 % por fecha (3500 filas, hasta 2024-02-15); test = últimos 30 %
  (1500 filas, a partir de 2024-03-15). Sin barajar antes del corte; `max(fecha_train) < min(fecha_test)`.

## 4. Métricas medidas (ejecución real de `python modelo.py`)
- **AUC-ROC = 0,69980**; **Brier = 0,15616**.
- Umbral fijo 0,35: matriz TN=1023 FP=142 FN=212 TP=123 → **sensibilidad 36,72 %**,
  especificidad 87,81 %, precisión 46,42 %, tasa de alerta 17,67 %.
- Umbral por capacidad top 10 % (0,4583, derivado solo de train): matriz TN=1100 FP=65
  FN=259 TP=76 → sensibilidad 22,69 %, precisión 53,90 %, tasa de alerta real 9,40 %.

## 5. Comparación con FASE 1
- FASE 1: AUC 0,744 y sensibilidad 5,5 % al 0,35 (alertaba al 0,8 % de la cartera).
- Aquí: AUC **inferior** (0,6998 < 0,744) pero sensibilidad **mucho mayor** al mismo 0,35
  (36,72 % vs 5,5 %), porque la probabilidad estimada y la base de eventos (22,3 %) son otras.
- Las dos cifras **no son comparables entre sí**: dataset, target y generador distintos;
  solo se reproducen las métricas con los mismos datos.

## 6. Limitaciones
- Datos sintéticos: el AUC medido **no es comparable con un caso real** y **no valida el
  valor predictivo en producción**; ningún umbral aquí autoriza acciones sobre clientes.
- El target se simula con riesgo latente observable + ruido (no hay historial de pagos real);
  el techo de AUC (~0,70) lo fija ese ruido, no la calidad del ajuste.
- Una sola partición temporal, sin calibración (isotonic/Platt), sin drift, sin CI/CD, sin
  explicabilidad por instancia más allá de los coeficientes estandarizados.
- Firmas HMAC y auditoría del PoC siguen siendo simuladas.

## 7. Gobernanza
- **Aprobador pendiente:** Jefe de Riesgos (rol autorizado para `reentrenar_modelo` en
  `harness.py`). Aún no aprobado: el modelo queda en sombra, no en producción.
- **Versión:** 0.1.0 (PoC STRATA-SE). Fecha de corte de datos: 2024-02-15.
- Artefactos: `modelo.pkl`, `metricas.json`. Tests: `python -m unittest discover -s tests`.
