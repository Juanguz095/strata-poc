"""STRATA-SE PoC — Remediación supervisada (Actividad 24).

A partir de un evento `OPS.*`, `propooner_remedio(evento)` construye un
runbook (pasos + acción externa a ejecutar). `ejecutar_remedio(runbook,
aprobado_por, harness)` **exige aprobación firmada** reutilizando la firma y
la auditoría del `ActionHarness`:

* sin aprobación → rechazado (`RT.APPROVAL_MISSING`) y auditado;
* con aprobación del rol autorizado → ejecutado y auditado;
* la cadena de auditoría sigue íntegra.

Solo librería estándar + harness; sin red real.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from harness import (ActionHarness, ApprovalRequest, HarnessDecision, RT_OK)

RUNBOOK_POR_CODIGO: dict[str, tuple[str, ...]] = {
    "OPS.CORRELATED_DEGRADATION": (
        "escalar réplicas del servicio afectado",
        "drenar cola de mensajes saturada",
        "reiniciar servicio en rolling deploy",
        "verificar latencia < 200 ms durante 5 ventanas",
    ),
    "OPS.LATENCY_HIGH": (
        "revisar pool de conexiones y queries lentas",
        "activar rate-limit en el endpoint degradado",
        "verificar latencia < 200 ms durante 5 ventanas",
    ),
    "OPS.ERROR_BURST": (
        "aumentar logging del error y capturar stack",
        "revertir último despliegue si el error persiste",
        "verificar tasa de errores < 0.5 por muestra",
    ),
}

# Acción externa del harness asociada a la remediación (rol: jefe_operaciones).
ACCION_REMEDIACION = "reiniciar_servicio"


class EventoNoOperacionalError(ValueError):
    """El evento no es un incidente OPS.* remediabile."""


@dataclass
class Runbook:
    """Runbook propuesto (todavía no ejecutado)."""
    id: str
    codigo_evento: str
    servicio: str
    pasos: tuple[str, ...]
    action_class: str = ACCION_REMEDIACION
    estado: str = "propuesto"


@dataclass
class ResultadoRemediacion:
    ejecutado: bool
    reason_code: str
    evidence_ref: str | None
    pasos_ejecutados: list[str] = field(default_factory=list)
    decision: HarnessDecision | None = None


def propooner_remedio(evento) -> Runbook:
    """Construye un runbook a partir de un evento OPS.*."""
    datos = evento if isinstance(evento, dict) else {
        "codigo": getattr(evento, "codigo", None),
        "servicio": getattr(evento, "servicio", None),
        "causa_propuesta": getattr(evento, "causa_propuesta", None),
    }
    codigo = str(datos.get("codigo") or "")
    if not codigo.startswith("OPS."):
        raise EventoNoOperacionalError(
            f"evento no remediabile: {codigo or 'sin código OPS.*'}")
    if codigo not in RUNBOOK_POR_CODIGO:
        raise EventoNoOperacionalError(f"sin runbook para {codigo}")
    servicio = datos.get("servicio") or "svc_prestamos"
    pasos = RUNBOOK_POR_CODIGO[codigo]
    rb_id = "RB-" + hashlib.sha256(
        f"{codigo}|{servicio}".encode("utf-8")).hexdigest()[:8].upper()
    return Runbook(id=rb_id, codigo_evento=codigo, servicio=servicio,
                   pasos=pasos)


# Alias con la grafía del enunciado de la Actividad 24.
proponer_remedio = propooner_remedio


def ejecutar_remedio(runbook: Runbook,
                     aprobado_por: ApprovalRequest | None,
                     harness: ActionHarness | None = None) -> ResultadoRemediacion:
    """Ejecuta el runbook solo con aprobación firmada del rol autorizado.

    Reutiliza `ActionHarness.evaluar`: sin aprobación → `allow=False` con
    su reason_code, registrado en la auditoría append-only.
    """
    if not isinstance(runbook, Runbook):
        raise ValueError("runbook inválido")
    if harness is None:
        harness = ActionHarness()
    decision = harness.evaluar(runbook.action_class, actor="agente_remediacion",
                               target=f"{runbook.servicio}:{runbook.id}",
                               approval=aprobado_por)
    if not decision.allow:
        runbook.estado = "rechazado"
        return ResultadoRemediacion(ejecutado=False,
                                    reason_code=decision.reason_code,
                                    evidence_ref=decision.evidence_ref,
                                    decision=decision)
    runbook.estado = "ejecutado"
    return ResultadoRemediacion(ejecutado=True, reason_code=RT_OK,
                                evidence_ref=decision.evidence_ref,
                                pasos_ejecutados=list(runbook.pasos),
                                decision=decision)
