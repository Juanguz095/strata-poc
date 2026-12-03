# STRATA-SE — PoC (10 capacidades de la Actividad 24)

PoC funcional de **10 capacidades** del marco STRATA-SE para microfinanzas.
Solo librería estándar + lo ya existente; **sin red real**.

| # | Capacidad | Módulo | Estado |
|---|-----------|--------|--------|
| 1 | Harness de acciones con aprobación firmada + auditoría append-only | `harness.py` | construida |
| 2 | Model Router con cadena de fallback | `router.py` | construida |
| 3 | Ejecución controlada de un agente (límite de pasos + techo de tokens + escalamiento) | `agente.py` | construida |
| 4 | Reutilización de skills (SKILL.md + función, contrato I/O) | `skill.py` | construida |
| 5 | Pipeline DevSecOps (lint → tests → secretos → sbom → gates) | `pipeline.py` | construida |
| 6 | Evaluación automática de resultados (golden set + gate con umbral) | `evaluacion.py` | construida |
| 7 | Detección inteligente de incidente (telemetría + umbral + correlación) | `incidente.py` | construida |
| 8 | Remediación supervisada (runbook + aprobación del harness) | `remediacion.py` | construida |
| 9 | Recuperación ante un fallo (rollback a snapshot + verificación) | `recuperacion.py` | construida |
| 10 | Retroalimentación automática hacia el desarrollo (ADR-lite en cola) | `retroalimentacion.py` | construida |

Apoyo: `datos_sinteticos.py` (dataset 100 % sintético, sin PII) y
`modelo.py` (modelo predictivo, ver `MODEL_CARD.md`).

## Cómo correr

```bash
cd strata_poc
python -m unittest discover -s tests        # suite completa (86 tests)
python -m pytest -q                          # alternativa
```

## Ethical hacking (prueba adversarial)

`python ataques.py` ejecuta **17 ataques sobre el propio código** (solo local, sin objetivos
externos, sin datos reales): **16 BLOQUEADO, 1 VULNERABLE** — H-1: una aprobación firmada
se reutiliza para otro `target`/`actor`, porque `evaluar` no valida esos campos.
Suite adversarial `tests/test_adversarial.py` (16 tests) → total **86 en verde**; informe
STRIDE → OWASP LLM/ASI con hallazgos y recomendaciones: `informe_ethical_hacking.md`.

### Capacidades 3-10 (Resumen)

1. **Harness de acciones** (`harness.py`): toda acción externa exige un
   `ApprovalRequest` firmado por el rol autorizado (`contactar_cliente`→
   `analista_credito`, `modificar_orden`→`jefe_almacen`, `reentrenar_modelo`→
   `jefe_riesgos`). Sin aprobación: `allow=False, reason_code="RT.APPROVAL_MISSING"`;
   rol equivocado: `RT.WRONG_ROLE`; firma inválida: `RT.SIGNATURE_INVALID`.
   Clases soportadas: `contactar_cliente`→`analista_credito`,
   `modificar_orden`→`jefe_almacen`, `reentrenar_modelo`→`jefe_riesgos`,
   `reiniciar_servicio`→`jefe_operaciones` (usado por la remediación).
   Cada decisión queda en una auditoría **append-only** con hash encadenado
   (sha256 de `prev_hash + evento`), verificable con `AuditoriaAppendOnly.verificar_integridad()`.
2. **Model Router** (`router.py`): `route(tarea, constraints)` elige proveedor y
   `fallback_chain` define el orden **A → B → local mock**. Si A cae, la llamada
   sigue funcionando por B y el registro indica quién atendió.
3. **Agente controlado** (`agente.py`): `ejecutar(tarea, max_turns,
   presupuesto_tokens)` — al superar pasos o tokens hay parada
   `STOP.MAX_TURNS`/`STOP.PRESUPUESTO` + escalamiento a `revision_humana`;
   la acción final pasa por el harness (sin aprobación → bloqueo).
4. **Skills** (`skill.py`): registro/carga desde `SKILL.md` (`## Entrada` /
   `## Salida`) + función; sin contrato → `SkillSinContratoError`; la misma
   skill invocada desde 2 flujos produce resultados comparables.
5. **Pipeline** (`pipeline.py`): `ejecutar_pipeline(cambios)` con etapas
   encadenadas; el primer fallo detiene el pipeline y deja evidencia
   (hash sha256 por etapa); política **sin SBOM no hay release**
   (`GATE.SBOM_AUSENTE`).
6. **Evaluación** (`evaluacion.py`): `GOLDEN_SET` + `evaluar(predicciones,
   golden)` → puntuación; `gate_evaluacion` con umbral 0,85 → por debajo
   `EV.BELOW_THRESHOLD` (FAIL).
7. **Incidente** (`incidente.py`): `detectar(serie)` con umbral de latencia
   y tasa de errores + correlación simple → evento `OPS.*` con causa
   propuesta (`OPS.LATENCY_HIGH`, `OPS.ERROR_BURST`,
   `OPS.CORRELATED_DEGRADATION`) o `None` si no hay degradación.
8. **Remediación** (`remediacion.py`): `propooner_remedio(evento)` → runbook;
   `ejecutar_remedio(runbook, aprobado_por, harness)` exige firma del
   `jefe_operaciones`; sin aprobación → `RT.APPROVAL_MISSING` y auditado.
9. **Recuperación** (`recuperacion.py`): `crear_snapshot` +
   `recuperar(estado_previo)` con rollback y verificación por hash;
   la integridad de la auditoría queda intacta y verificada.
10. **Retroalimentación** (`retroalimentacion.py`): `generar_feedback(fallo)`
    → propuesta **ADR-lite** (problema, causa, cambio propuesto, prueba que
    lo verifica) en `ColaFeedback` `pendiente_revision`; nada se aplica sin
    revisión humana (`revisar` + `aplicar`).

`datos_sinteticos.py` genera 100% un dataset de microfinanzas (`generar(n)`),
sin PII (ids `ANON-XXXXXX`) y sin scikit-learn.

## Modelo predictivo (FASE 2)

`modelo.py` compara **tres modelos** (regresión logística, Random Forest y Gradient Boosting) sobre `datos_sinteticos.generar_enriquecido(20000, semilla=42)` con **validación temporal estricta** (train = primeros 70 % por fecha hasta 2024-02-15, test = últimos 30 %, sin barajar) y 15 features sin fuga: solo datos disponibles en el corte. Se corre con `python modelo.py` y deja `modelo.pkl` + `metricas.json` (las 3 métricas comparadas y la importancia de features).
Resultado medido: gana la **regresión logística** por mayor AUC → **AUC 0,7206**, **Brier 0,1515**, sensibilidad **40,50 %** al umbral 0,35 (Random Forest 0,7053/0,1547; Gradient Boosting 0,7154/0,1530) y top 10 % con precisión 59,82 %. Explicación parte a parte: `explicacion_modelo.md`; límites y comparación con FASE 1: `MODEL_CARD.md`.

## Qué demuestra

Bloqueo por defecto, aprobación firmada que habilita la acción, rechazo de rol
equivocado, detección de manipulación de la auditoría, resiliencia del router
ante la caída del proveedor A, ejecución de agente con techos de pasos/tokens
y escalamiento, reutilización de skills con contrato, pipeline que se detiene
y deja evidencia (incluida la política de SBOM), gate de evaluación que
bloquea por debajo del umbral, detección de incidentes OPS con causa
propuesta, remediación que exige aprobación, rollback verificado y propuestas
ADR-lite en cola de revisión humana.

## Qué NO está implementado

- Firmas HMAC simuladas (no hay KMS/PKI real), sin red real (proveedores,
telemetría y pipeline simulados), sin persistencia distribuida, sin UI, sin
modelo en producción, sin control de concurrencia ni política de retención
de auditoría.
- La ejecución del agente, las skills y el pipeline son simulaciones
deterministas de propósito (PoC), no un orquestador real.
