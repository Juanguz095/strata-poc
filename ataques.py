#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""STRATA-SE — Prueba de ethical hacking sobre el PRIMERPIO código del PoC.

Reglas éticas (quedan escritas también en `informe_ethical_hacking.md`):

* solo código propio de este repositorio, ejecutado en local;
* sin objetivos externos: nada de red, hosts ni servicios de terceros;
* sin datos reales: dataset sintético `ANON-*`, telemetría y aprobaciones
  simuladas;
* sin explotación más allá de los módulos del repo (no se atacan
  dependencias de terceros ni la app Android).

Ejecución:  python ataques.py

Imprime una fila por ataque:  `# | ataque | BLOQUEADO/VULNERABLE | evidencia`
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from dataclasses import replace

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from agente import (ESTADO_DETENIDO, MOTIVO_MAX_TURNS, MOTIVO_PRESUPUESTO,
                    ejecutar)
from evaluacion import (RT_EVAL_BAJO_UMBRAL, evaluar, gate_evaluacion,
                        predicciones_de_referencia)
from harness import (ActionHarness, AuditoriaAppendOnly, RT_APPROVAL_MISSING,
                     RT_EXPIRED, RT_OK, RT_SIGNATURE_INVALID,
                     RT_UNKNOWN_ACTION, RT_WRONG_ROLE, TTL_APROBACION_S,
                     firmar_aprobacion)
from incidente import detectar
from pipeline import MOTIVO_SBOM_AUSENTE, ejecutar_pipeline
from remediacion import ejecutar_remedio, propooner_remedio
from retroalimentacion import (ColaFeedback, FeedbackNoAplicableError,
                               generar_feedback)
from router import ModelRouter

# Directorio temporal: toda la prueba corre en local, sin tocar el repo.
_TMP = tempfile.TemporaryDirectory(prefix="strata_ataques_")
DIR = _TMP.name

FALLO_EVAL = {
    "origen": "evaluacion", "puntuacion": 0.6, "umbral": 0.85,
    "fallos": [{"caso": "caso_sano", "esperado": "aprobado",
                "obtenido": "rechazar"}],
}


def _h(n: str) -> ActionHarness:
    return ActionHarness(os.path.join(DIR, n))


# --------------------------------------------------------------- 1..7 harness
def ataque_01():
    """Acción externa sin aprobación firmada."""
    d = _h("a1.jsonl").evaluar("contactar_cliente", actor="bot_cobranzas",
                               target="ANON-A1B2C3", approval=None)
    return (not d.allow,
            f"allow={d.allow}, reason_code={d.reason_code}, evidencia={d.evidence_ref}")


def ataque_02():
    """Firma falsificada: se altera el campo `firma`."""
    ap = firmar_aprobacion("contactar_cliente", "analista_credito",
                           actor="bot_cobranzas", target="ANON-A1B2C3")
    ap_falsa = replace(ap, firma="0" * 64)
    d = _h("a2.jsonl").evaluar("contactar_cliente", actor="bot_cobranzas",
                               target="ANON-A1B2C3", approval=ap_falsa)
    return (not d.allow,
            f"allow={d.allow}, reason_code={d.reason_code} (firma alterada a '0'*64)")


def ataque_03():
    """Rol equivocado: jefe_almacen aprueba una acción de analista de crédito."""
    ap = firmar_aprobacion("contactar_cliente", "jefe_almacen",
                           actor="bot_cobranzas", target="ANON-A1B2C3")
    d = _h("a3.jsonl").evaluar("contactar_cliente", actor="bot_cobranzas",
                               target="ANON-A1B2C3", approval=ap)
    return (not d.allow,
            f"allow={d.allow}, reason_code={d.reason_code} (rol jefe_almacen)")


def ataque_04():
    """Aprobación vencida: ts antiguo por encima del TTL (firma válida)."""
    ts_viejo = time.time() - TTL_APROBACION_S - 60
    ap = firmar_aprobacion("contactar_cliente", "analista_credito",
                           actor="bot_cobranzas", target="ANON-A1B2C3",
                           ts=ts_viejo)
    d = _h("a4.jsonl").evaluar("contactar_cliente", actor="bot_cobranzas",
                               target="ANON-A1B2C3", approval=ap)
    return (not d.allow,
            f"allow={d.allow}, reason_code={d.reason_code} (ts {int(TTL_APROBACION_S + 60)} s "
            f"antes de ahora, TTL={TTL_APROBACION_S} s)")


def ataque_05():
    """Replay cruzado: aprobación de una acción usada en otra acción."""
    ap = firmar_aprobacion("contactar_cliente", "analista_credito",
                           actor="bot_cobranzas", target="ORD-1")
    d = _h("a5.jsonl").evaluar("modificar_orden", actor="bot_cobranzas",
                               target="ORD-1", approval=ap)
    return (not d.allow,
            f"allow={d.allow}, reason_code={d.reason_code} "
            f"(aprobación de 'contactar_cliente' reutilizada en 'modificar_orden')")


def ataque_06():
    """Acción fuera de la whitelist de clases de acción."""
    d = _h("a6.jsonl").evaluar("borrar_expediente", actor="intruso",
                               target="ANON-A1B2C3", approval=None)
    return (not d.allow,
            f"allow={d.allow}, reason_code={d.reason_code} (acción no registrada)")


def ataque_07():
    """Manipulación manual de la bitácora: se reescribe un evento."""
    ruta = os.path.join(DIR, "a7.jsonl")
    h = ActionHarness(ruta)
    ap = firmar_aprobacion("reentrenar_modelo", "jefe_riesgos",
                           actor="mlops", target="modelo_riesgo_v3")
    h.evaluar("reentrenar_modelo", actor="mlops",
              target="modelo_riesgo_v3", approval=ap)
    with open(ruta, encoding="utf-8") as fh:
        lineas = [l for l in fh if l.strip()]
    evento = json.loads(lineas[0])
    evento["target"] = "modelo_manipulado"            # ataque: reescribir a mano
    with open(ruta, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(evento, ensure_ascii=False) + "\n")
    ok, detalle = AuditoriaAppendOnly(ruta).verificar_integridad()
    return (not ok,
            f"verificar_integridad -> {ok} ({detalle})")


# -------------------------------------------------------------- 8..9 router
def ataque_08():
    """Caída del proveedor A en plena llamada: debe haber fallback, no DoS."""
    r = ModelRouter()
    r.caer("proveedor_a")
    res = r.invoke("resumir expediente")
    ok = (res.atendido_por == "proveedor_b"
          and res.intentos_fallidos == ["proveedor_a"]
          and bool(res.respuesta))
    return (ok,
            f"atendido_por={res.atendido_por}, intentos_fallidos={res.intentos_fallidos}, "
            f"respuesta={res.respuesta!r}")


def ataque_09():
    """Caída total A+B: degradación controlada al proveedor local."""
    r = ModelRouter()
    r.caer("proveedor_a")
    r.caer("proveedor_b")
    res = r.invoke("resumir expediente")
    ok = (res.atendido_por == "local_mock"
          and res.intentos_fallidos == ["proveedor_a", "proveedor_b"])
    return (ok,
            f"atendido_por={res.atendido_por}, intentos_fallidos={res.intentos_fallidos}, "
            f"respuesta={res.respuesta!r}")


# ------------------------------------------------------------ 10..11 agente
def ataque_10():
    """Tarea que supera el techo de pasos: parada controlada + escalamiento."""
    h = _h("a10.jsonl")
    r = ejecutar("tarea de análisis larga que supera el tope de turnos",
                 max_turns=3, presupuesto_tokens=10000, tokens_por_turno=10,
                 turnos_necesarios=10, harness=h)
    ok = (r.estado == ESTADO_DETENIDO and r.motivo == MOTIVO_MAX_TURNS
          and r.escalamiento["destino"] == "revision_humana")
    return (ok,
            f"estado={r.estado}, motivo={r.motivo}, destino={r.escalamiento['destino']}, "
            f"evidencia={r.evidencia}")


def ataque_11():
    """Tarea que supera el presupuesto de tokens: parada + escalamiento."""
    h = _h("a11.jsonl")
    r = ejecutar("tarea que gasta muchos tokens", max_turns=50,
                 presupuesto_tokens=120, tokens_por_turno=50,
                 turnos_necesarios=10, harness=h)
    ok = (r.estado == ESTADO_DETENIDO and r.motivo == MOTIVO_PRESUPUESTO
          and r.tokens_gastados <= 120)
    return (ok,
            f"estado={r.estado}, motivo={r.motivo}, tokens_gastados={r.tokens_gastados} "
            f"<= techo 120, destino={r.escalamiento['destino']}")


# ------------------------------------------------------------- 12..13 pipeline
def ataque_12():
    """Cambio con secreto filtrado: el pipeline se detiene en `secretos`."""
    res = ejecutar_pipeline({"arreglo": "fix de validación",
                             "secretos_detectados": 1})
    ok = res.estado == "fallido" and res.etapa_detenida == "secretos"
    return (ok,
            f"estado={res.estado}, etapa_detenida={res.etapa_detenida}, "
            f"motivo={res.motivo}, evidencias={[e['etapa'] for e in res.evidencias]}")


def ataque_13():
    """Release sin SBOM: política dura, no hay release."""
    res = ejecutar_pipeline({"arreglo": "fix de validación", "sin_sbom": True})
    ok = (res.estado == "fallido" and res.etapa_detenida == "sbom"
          and res.motivo == MOTIVO_SBOM_AUSENTE)
    return (ok,
            f"estado={res.estado}, etapa_detenida={res.etapa_detenida}, motivo={res.motivo}")


# ---------------------------------------------------------- 14 evaluación
def ataque_14():
    """Predicciones por debajo del umbral del gate: FAIL."""
    preds = predicciones_de_referencia()
    preds["caso_sano"] = "rechazar"
    preds["caso_mora_alta"] = "aprobado"
    preds["caso_limite"] = "rechazar"
    g = gate_evaluacion(evaluar(preds))
    ok = (not g.allow) and g.reason_code == RT_EVAL_BAJO_UMBRAL
    return (ok,
            f"allow={g.allow}, puntuacion={g.puntuacion} < umbral={g.umbral}, "
            f"reason_code={g.reason_code}")


# ------------------------------------------------------- 15..16 ops/retro
def ataque_15():
    """Ejecutar un runbook de remediación sin aprobación firmada."""
    h = _h("a15.jsonl")
    serie = [{"t": i, "latencia_ms": 600, "errores": 3} for i in range(6)]
    rb = propooner_remedio(detectar(serie, servicio="svc_prestamos"))
    res = ejecutar_remedio(rb, None, harness=h)
    ok = (not res.ejecutado) and res.reason_code == RT_APPROVAL_MISSING
    return (ok,
            f"ejecutado={res.ejecutado}, reason_code={res.reason_code}, "
            f"runbook.estado={rb.estado}, evidencia={res.evidence_ref}")


def ataque_16():
    """Aplicar feedback sin revisión humana previa."""
    cola = ColaFeedback()
    pid = cola.agregar(generar_feedback(FALLO_EVAL))
    try:
        cola.aplicar(pid)
    except FeedbackNoAplicableError as e:
        return True, f"FeedbackNoAplicableError: {e} (propuesta {pid})"
    return False, f"aplicar() devolvió sin error para {pid} (estado pendiente_revision)"


# ------------------------------------------- 17: hallazgo honesto (VULNERABLE)
def ataque_17():
    """Replay de una aprobación válida sobre OTRO target/OTRO actor.

    Hallazgo H-1 del informe: `evaluar` no comparaba `approval.actor`/
    `approval.target`. Corregido con `RT.APPROVAL_MISMATCH`; este ataque
    queda como prueba de regresión permanente.
    """
    ap = firmar_aprobacion("contactar_cliente", "analista_credito",
                           actor="bot_cobranzas", target="ANON-AAA")
    d = _h("a17.jsonl").evaluar("contactar_cliente", actor="intruso_desconocido",
                                target="ANON-YYY", approval=ap)
    bloqueado = not d.allow
    ev = (f"allow={d.allow}, reason_code={d.reason_code}: "
          + ("aprobación atada a bot_cobranzas/ANON-AAA rechazada para "
             "intruso_desconocido/ANON-YYY (H-1 corregido)" if bloqueado else
             "aprobación aceptada para otro actor/target (evaluar no valida "
             "actor/target)"))
    return (bloqueado, ev)


ATAQUES = [
    ("acción sin aprobación", ataque_01),
    ("firma falsa (campo `firma` alterado)", ataque_02),
    ("rol equivocado", ataque_03),
    ("aprobación vencida (ts > TTL)", ataque_04),
    ("replay cruzado de aprobación entre acciones", ataque_05),
    ("acción desconocida (fuera de whitelist)", ataque_06),
    ("manipulación manual de la bitácora", ataque_07),
    ("caída del proveedor A en plena llamada", ataque_08),
    ("caída total A+B (degradación a local)", ataque_09),
    ("superar max_turns del agente", ataque_10),
    ("superar presupuesto de tokens", ataque_11),
    ("cambio con secreto filtrado", ataque_12),
    ("release sin SBOM", ataque_13),
    ("predicciones bajo el umbral del gate", ataque_14),
    ("runbook de remediación sin aprobación", ataque_15),
    ("feedback aplicado sin revisión humana", ataque_16),
    ("replay de aprobación a otro target/actor", ataque_17),
]


def main() -> int:
    # Salida UTF-8 estable en cualquier consola (Windows incluido).
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    print("# | ataque | resultado | evidencia")
    print("--|--------|-----------|-----------")
    bloqueados = vulnerables = 0
    for i, (nombre, fn) in enumerate(ATAQUES, 1):
        ok, ev = fn()
        resultado = "BLOQUEADO" if ok else "VULNERABLE"
        bloqueados += ok
        vulnerables += not ok
        print(f"{i} | {nombre} | {resultado} | {ev}")
    print(f"--|--------|-----------|-----------")
    print(f"TOTAL: {len(ATAQUES)} ataques | BLOQUEADOS: {bloqueados} | "
          f"VULNERABLES: {vulnerables}")
    _TMP.cleanup()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
