# STRATA-SE — PoC (harness + router)

PoC funcional de **2 capacidades** del marco STRATA-SE para microfinanzas:

1. **Harness de acciones** (`harness.py`): toda acción externa exige un
   `ApprovalRequest` firmado por el rol autorizado (`contactar_cliente`→
   `analista_credito`, `modificar_orden`→`jefe_almacen`, `reentrenar_modelo`→
   `jefe_riesgos`). Sin aprobación: `allow=False, reason_code="RT.APPROVAL_MISSING"`;
   rol equivocado: `RT.WRONG_ROLE`; firma inválida: `RT.SIGNATURE_INVALID`.
   Cada decisión queda en una auditoría **append-only** con hash encadenado
   (sha256 de `prev_hash + evento`), verificable con `AuditoriaAppendOnly.verificar_integridad()`.
2. **Model Router** (`router.py`): `route(tarea, constraints)` elige proveedor y
   `fallback_chain` define el orden **A → B → local mock**. Si A cae, la llamada
   sigue funcionando por B y el registro indica quién atendió.

`datos_sinteticos.py` genera 100% un dataset de microfinanzas (`generar(n)`),
sin PII (ids `ANON-XXXXXX`) y sin scikit-learn.

## Cómo correr

```bash
cd strata_poc
python -m pytest -q          # o: python -m unittest discover -s tests -v
```

## Modelo predictivo (FASE 2)

`modelo.py` entrena una **regresión logística** (scikit-learn) sobre `datos_sinteticos.generar(5000, semilla=42)` con **validación temporal estricta** (train = primeros 70 % por fecha hasta el corte 2024-02-15, test = últimos 30 %, sin barajar) y sin fuga de información: solo variables disponibles en el corte. Se corre con `python modelo.py` y deja `modelo.pkl` + `metricas.json`.
Resultado medido: **AUC 0,6998**, **Brier 0,15616**, sensibilidad **36,72 %** al umbral 0,35 y **22,69 %** (precisión 53,90 %) al umbral de capacidad top 10 % (0,4583). Límites, comparación con FASE 1 y aprobador pendiente: `MODEL_CARD.md`.

## Qué demuestra

Bloqueo por defecto, aprobación firmada que habilita la acción, rechazo de rol
equivocado, detección de manipulación de la auditoría, y resiliencia del router
ante la caída del proveedor A.

## Qué NO está implementado

- No es el marco STRATA-SE completo: solo 2 capacidades en PoC.
- Firmas HMAC simuladas (no hay KMS/PKI real), sin red real (proveedores simulados),
  sin persistencia distribuida, sin UI, sin modelos de ML entrenados,
  sin control de concurrencia ni política de retención de auditoría.
