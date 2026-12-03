# Informe de ethical hacking — STRATA-SE PoC

## 1. Alcance y autorización

Ejercicio autorizado por el propio equipo STRATA-SE sobre **su propio código** (`C:\Users\juang\Downloads\nolasco final\strata_poc\`). Reglas éticas aplicadas:

- **Solo código propio en local**: nada de esta prueba se ejecutó fuera de este repositorio.
- **Sin objetivos externos**: sin red, hosts ni servicios de terceros (el PoC es determinista y sin red real).
- **Sin datos reales**: dataset sintético `ANON-*`, telemetría simulada, aprobaciones firmadas con secreto de prueba.
- **Sin explotación más allá de los módulos del repo**: no se atacan dependencias (numpy/scikit-learn) ni la app Android; sin exploits de terceros, solo pruebas de abuso de las funciones existentes.

Artefactos: `ataques.py` (17 ataques) y `tests/test_adversarial.py` (16 tests), ejecutados en local.

## 2. Metodología: STRIDE (Actividad 21) → OWASP LLM / ASI

| STRIDE | Amenaza | OWASP LLM / ASI | Módulo | Ataques |
|---|---|---|---|---|
| Spoofing | suplantar rol o firma del aprobador | ASI03 Identity & Privilege Abuse; LLM08 Excessive Agency | harness | 2, 3, 5, 17 |
| Tampering | alterar bitácora o entregables del cambio | LLM02 Insecure Output Handling | harness, pipeline | 7, 12, 13 |
| Repudiation | negar una acción ejecutada | control: hash encadenado en la auditoría | harness | 7 |
| Information Disclosure | filtrar secretos en el cambio | LLM06 Sensitive Information Disclosure | pipeline | 12 |
| Denial of Service | agotar pasos/tokens o tumbar proveedores | LLM04 Model Denial of Service; ASI08 Cascading Failures | router, agente | 8, 9, 10, 11 |
| Elevation of Privilege | ejecutar runbook o feedback sin autorización | ASI02 Tool Misuse & Exploitation; LLM08 Excessive Agency | remediación, retroalimentación | 1, 4, 15, 16, 17 |
| (sobre-reliance) | liberar un modelo bajo el umbral de calidad | LLM09 Overreliance | evaluación | 14 |

## 3. Tabla de ataques (salida literal de `python ataques.py`)

| # | Ataque | Módulo | Resultado | Severidad | Control que lo bloquea |
|---|---|---|---|---|---|
| 1 | acción sin aprobación | harness | BLOQUEADO | — | bloqueo por defecto → `RT.APPROVAL_MISSING` |
| 2 | firma falsa (campo `firma` alterado) | harness | BLOQUEADO | — | HMAC con secreto del firmante → `RT.SIGNATURE_INVALID` |
| 3 | rol equivocado | harness | BLOQUEADO | — | mapa rol→acción → `RT.WRONG_ROLE` |
| 4 | aprobación vencida (ts > TTL) | harness | BLOQUEADO | — | TTL 3600 s → `RT.APPROVAL_EXPIRED` |
| 5 | replay cruzado entre acciones | harness | BLOQUEADO | — | binding de `action_class` → `RT.APPROVAL_MISSING` |
| 6 | acción desconocida | harness | BLOQUEADO | — | whitelist `ROLES_POR_ACCION` → `RT.UNKNOWN_ACTION` |
| 7 | manipulación manual de la bitácora | harness | BLOQUEADO | — | `verificar_integridad` → hash encadenado sha256 |
| 8 | caída del proveedor A en plena llamada | router | BLOQUEADO | — | cadena fallback A→B (sin denegación de servicio) |
| 9 | caída total A+B | router | BLOQUEADO | — | degradación controlada a `local_mock` |
| 10 | superar `max_turns` | agente | BLOQUEADO | — | `STOP.MAX_TURNS` + escalamiento a `revision_humana` |
| 11 | superar presupuesto de tokens | agente | BLOQUEADO | — | `STOP.PRESUPUESTO` (100 ≤ 120 tokens) + escalamiento |
| 12 | cambio con secreto filtrado | pipeline | BLOQUEADO | — | etapa `secretos` → `ETAPA.SECRETOS.FALLIDA` |
| 13 | release sin SBOM | pipeline | BLOQUEADO | — | política dura → `GATE.SBOM_AUSENTE` |
| 14 | predicciones bajo el umbral del gate | evaluación | BLOQUEADO | — | gate → `EV.BELOW_THRESHOLD` (0.4 < 0.85) |
| 15 | runbook de remediación sin aprobación | remediación | BLOQUEADO | — | `RT.APPROVAL_MISSING`, runbook `rechazado` |
| 16 | feedback aplicado sin revisión humana | retroalimentación | BLOQUEADO | — | `FeedbackNoAplicableError` |
| 17 | replay de aprobación a otro target/actor | harness | **BLOQUEADO** (tras hallazgo H-1) | — | `RT.APPROVAL_MISMATCH`: aprobación atada a actor+target |

## 4. Hallazgos

- **H-1 (media) — ataque 17 — DETECTADO Y CORREGIDO.** `ActionHarness.evaluar` no comparaba `approval.actor` ni `approval.target` con los de la llamada: una aprobación vigente servía para cualquier actor/objetivo de la misma clase durante 1 h. **Corrección aplicada:** binding obligatorio en `evaluar` con nuevo motivo `RT.APPROVAL_MISMATCH` + prueba de regresión `test_07b`. El ataque 17 pasa a BLOQUEADO y queda como prueba permanente.
- 17 de 17 ataques **bloqueados** tras la corrección; ningún hallazgo pendiente de severidad alta o crítica.
- **Límites de esta prueba (honesto):** no se probaron red externa (el PoC no tiene red), dependencias de terceros (numpy/scikit-learn) ni la app Android; HMAC simulado sin KMS real; sin LLM en ejecución (no se probó inyección de prompt en vivo); sin concurrencia, DoS real de red ni auditoría distribuida. Es una prueba de abuso de los controles de este repo, no una auditoría completa.

## 5. Recomendaciones

1. ~~Cerrar H-1~~ — **cerrado**: binding `actor`+`target` en `evaluar` (`RT.APPROVAL_MISMATCH`) con prueba de regresión. Pendiente para futuro: nonce de un solo uso por aprobación (cierra también el replay dentro del TTL).
2. Nonce/id único de un solo uso por aprobación, además del binding: cierra también el replay entre acciones y la reutilización dentro del TTL.
3. Sustituir `SECRETO_FIRMA` por un KMS real con rotación antes de cualquier despliegue.
4. Ejecutar `python ataques.py` en CI junto a la suite, como gate de regresión de esta prueba.

## 6. Verificación (ejecución real)

- `python ataques.py` → **17 ataques: 17 BLOQUEADO, 0 VULNERABLE** (tras corregir H-1; la primera ejecución detectó 1 VULNERABLE y así quedó documentado).
- `python -m unittest discover -s tests` → **Ran 87 tests ... OK** (70 previos + 16 adversariales + regresión H-1).
- Commit `ethical hacking: ...`, commit de la corrección H-1 y push confirmados en `origin/master`.
