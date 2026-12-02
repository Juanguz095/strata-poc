"""STRATA-SE PoC — Recuperación ante un fallo (Actividad 24).

`crear_snapshot(estado)` fija un punto conocido con hash canónico;
`recuperar(estado_previo)` hace **rollback** a ese snapshot y ejecuta una
**verificación post-recuperación**: el hash del estado restaurado debe
coincidir con el del snapshot. Si se pasó una `AuditoriaAppendOnly`, la
recuperación se registra y se comprueba que la **integridad de la auditoría
sigue intacta** (append-only, cadena encadenada).

Solo librería estándar + harness; sin red real.
"""
from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass

from harness import AuditoriaAppendOnly


@dataclass(frozen=True)
class Snapshot:
    """Punto de recuperación conocido."""
    id: str
    hash_estado: str
    estado: dict
    etiqueta: str = ""


@dataclass
class ResultadoRecuperacion:
    """Resultado del rollback + verificación."""
    restaurado: dict
    verificacion: bool
    detalle: str
    hash_esperado: str
    hash_obtenido: str
    rollback_aplicado: bool
    integridad_auditoria: tuple[bool, str] | None = None
    evento_auditoria: dict | None = None


def _canonico(estado: dict) -> str:
    return json.dumps(estado, sort_keys=True, ensure_ascii=False)


def hash_estado(estado: dict) -> str:
    return hashlib.sha256(_canonico(estado).encode("utf-8")).hexdigest()


def crear_snapshot(estado: dict, etiqueta: str = "") -> Snapshot:
    """Fija el estado actual como punto de recuperación conocido."""
    if not isinstance(estado, dict) or not estado:
        raise ValueError("estado debe ser un dict no vacío")
    h = hash_estado(estado)
    sid = "SNAP-" + hashlib.sha256(
        (_canonico(estado) + etiqueta).encode("utf-8")).hexdigest()[:8].upper()
    return Snapshot(id=sid, hash_estado=h,
                    estado=copy.deepcopy(estado), etiqueta=etiqueta)


def recuperar(estado_previo, *, estado_actual: dict | None = None,
              auditoria: AuditoriaAppendOnly | None = None
              ) -> ResultadoRecuperacion:
    """Rollback al estado previo conocido + verificación post-recuperación.

    `estado_previo` puede ser un `Snapshot` o un dict (se snapshottea al
    vuelo). `estado_actual` es el estado corrupto/alterado que se sustituye.
    """
    if isinstance(estado_previo, Snapshot):
        snap = estado_previo
    else:
        snap = crear_snapshot(estado_previo)

    restaurado = copy.deepcopy(snap.estado)
    hash_obtenido = hash_estado(restaurado)
    verificacion = hash_obtenido == snap.hash_estado

    rollback_aplicado = True
    if estado_actual is not None:
        if not isinstance(estado_actual, dict):
            raise ValueError("estado_actual debe ser un dict")
        rollback_aplicado = hash_estado(estado_actual) != snap.hash_estado

    detalle = ("estado restaurado y verificado contra el snapshot"
               if verificacion else
               "hash tras el rollback no coincide con el snapshot")

    integridad: tuple[bool, str] | None = None
    evento: dict | None = None
    if auditoria is not None:
        evento = auditoria.append({
            "tipo": "recuperacion",
            "snapshot": snap.id,
            "verificacion": verificacion,
            "rollback_aplicado": rollback_aplicado,
        })
        integridad = auditoria.verificar_integridad()
        if not integridad[0]:
            verificacion = False
            detalle = f"integridad de auditoría comprometida: {integridad[1]}"

    return ResultadoRecuperacion(restaurado=restaurado, verificacion=verificacion,
                                 detalle=detalle,
                                 hash_esperado=snap.hash_estado,
                                 hash_obtenido=hash_obtenido,
                                 rollback_aplicado=rollback_aplicado,
                                 integridad_auditoria=integridad,
                                 evento_auditoria=evento)
