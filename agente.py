"""STRATA-SE PoC — Ejecución controlada de un agente (Actividad 24).

`ejecutar(tarea, max_turns, presupuesto_tokens)` ejecuta una tarea por turnos
con dos techos duros: número de pasos (`max_turns`) y presupuesto de tokens.
Al superarse cualquiera de los dos hay **parada controlada + escalamiento** a
revisión humana (evento `escalamiento_agente` en la auditoría append-only del
harness, cuando se le pasa).

Si la tarea termina con una acción externa, ésta pasa por el `ActionHarness`:
sin `ApprovalRequest` firmado la decisión es `allow=False` → bloqueo.
Solo librería estándar + harness; sin red real.
"""
from __future__ import annotations

from dataclasses import dataclass

from harness import ActionHarness, ApprovalRequest, HarnessDecision

ESTADO_COMPLETADO = "completado"
ESTADO_DETENIDO = "detenido"
ESTADO_BLOQUEADO = "bloqueado"

MOTIVO_MAX_TURNS = "STOP.MAX_TURNS"
MOTIVO_PRESUPUESTO = "STOP.PRESUPUESTO"

DESTINO_ESCALAMIENTO = "revision_humana"


@dataclass
class ResultadoEjecucion:
    """Resultado de una ejecución controlada."""
    tarea: str
    estado: str
    turnos_usados: int
    tokens_gastados: int
    motivo: str | None = None
    escalamiento: dict | None = None
    decision: HarnessDecision | None = None
    evidencia: str | None = None


def _turnos_necesarios(tarea: str) -> int:
    """Estimación determinista del esfuerzo (sin red, sin modelo real)."""
    return max(1, len(tarea) // 20 + 1)


def _detener(tarea: str, motivo: str, turnos: int, gastados: int,
             harness: ActionHarness | None) -> ResultadoEjecucion:
    """Parada controlada + escalamiento a revisión humana."""
    escalamiento = {
        "motivo": motivo,
        "destino": DESTINO_ESCALAMIENTO,
        "tarea": tarea,
        "turnos_usados": turnos,
        "tokens_gastados": gastados,
    }
    evidencia = None
    if harness is not None:
        ev = harness.auditoria.append({"tipo": "escalamiento_agente", **escalamiento})
        evidencia = f"EV-{ev['hash'][:12]}"
    return ResultadoEjecucion(tarea=tarea, estado=ESTADO_DETENIDO,
                              turnos_usados=turnos, tokens_gastados=gastados,
                              motivo=motivo, escalamiento=escalamiento,
                              evidencia=evidencia)


def ejecutar(tarea: str, max_turns: int, presupuesto_tokens: int, *,
             tokens_por_turno: int = 50,
             turnos_necesarios: int | None = None,
             harness: ActionHarness | None = None,
             aprobacion: ApprovalRequest | None = None,
             actor: str = "agente_strata",
             accion: tuple[str, str] | None = None) -> ResultadoEjecucion:
    """Ejecuta `tarea` respetando límite de pasos y techo de tokens.

    - Se supera `max_turns` → parada `STOP.MAX_TURNS` + escalamiento.
    - Se supera `presupuesto_tokens` → parada `STOP.PRESUPUESTO` + escalamiento.
    - `accion` (action_class, target) solo se evalúa si la tarea termina;
      sin aprobación firmada el harness la bloquea (`RT.APPROVAL_MISSING`).
    """
    if not tarea or not tarea.strip():
        raise ValueError("tarea vacía")
    if max_turns < 1:
        raise ValueError("max_turns debe ser >= 1")
    if presupuesto_tokens < 1:
        raise ValueError("presupuesto_tokens debe ser >= 1")
    if tokens_por_turno < 1:
        raise ValueError("tokens_por_turno debe ser >= 1")

    necesarios = (_turnos_necesarios(tarea) if turnos_necesarios is None
                  else turnos_necesarios)
    if necesarios < 1:
        raise ValueError("turnos_necesarios debe ser >= 1")

    gastados = 0
    for turno in range(1, necesarios + 1):
        if turno > max_turns:
            return _detener(tarea, MOTIVO_MAX_TURNS, turno - 1, gastados, harness)
        if gastados + tokens_por_turno > presupuesto_tokens:
            return _detener(tarea, MOTIVO_PRESUPUESTO, turno - 1, gastados, harness)
        gastados += tokens_por_turno

    if accion is None:
        return ResultadoEjecucion(tarea=tarea, estado=ESTADO_COMPLETADO,
                                  turnos_usados=necesarios,
                                  tokens_gastados=gastados)
    if harness is None:
        raise ValueError("accion externa requiere harness")

    action_class, target = accion
    decision = harness.evaluar(action_class, actor, target, approval=aprobacion)
    if not decision.allow:
        return ResultadoEjecucion(tarea=tarea, estado=ESTADO_BLOQUEADO,
                                  turnos_usados=necesarios,
                                  tokens_gastados=gastados,
                                  motivo=decision.reason_code,
                                  decision=decision,
                                  evidencia=decision.evidence_ref)
    return ResultadoEjecucion(tarea=tarea, estado=ESTADO_COMPLETADO,
                              turnos_usados=necesarios,
                              tokens_gastados=gastados,
                              decision=decision,
                              evidencia=decision.evidence_ref)
