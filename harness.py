"""STRATA-SE PoC — Harness de bloqueo de acción con aprobación firmada.

Regla base: ninguna acción externa se ejecuta sin un ApprovalRequest firmado
por el rol autorizado para esa clase de acción. Toda decisión se registra en
una auditoría append-only con hash encadenado.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from dataclasses import dataclass

# Secreto compartido del firmante (simulado; en producción estaría en un KMS).
SECRETO_FIRMA = b"strata-se-poc-secret-v1"

# Clase de acción -> rol autorizado a aprobarla.
ROLES_POR_ACCION: dict[str, str] = {
    "contactar_cliente": "analista_credito",
    "modificar_orden": "jefe_almacen",
    "reentrenar_modelo": "jefe_riesgos",
    "reiniciar_servicio": "jefe_operaciones",
}

# Razones de denegación (códigos RT.*).
RT_APPROVAL_MISSING = "RT.APPROVAL_MISSING"
RT_WRONG_ROLE = "RT.WRONG_ROLE"
RT_SIGNATURE_INVALID = "RT.SIGNATURE_INVALID"
RT_UNKNOWN_ACTION = "RT.UNKNOWN_ACTION"
RT_EXPIRED = "RT.APPROVAL_EXPIRED"
RT_APPROVAL_MISMATCH = "RT.APPROVAL_MISMATCH"
RT_OK = "OK"

TTL_APROBACION_S = 3600  # vigencia máxima de una aprobación


@dataclass(frozen=True)
class ApprovalRequest:
    """Aprobación firmada por el rol autorizado."""
    action_class: str
    role_aprobador: str
    actor: str
    target: str
    ts: float
    firma: str


@dataclass(frozen=True)
class HarnessDecision:
    """Resultado del veto del harness."""
    allow: bool
    reason_code: str
    evidence_ref: str | None = None


def _mensaje(action_class: str, role: str, actor: str, target: str, ts: float) -> bytes:
    return f"{action_class}|{role}|{actor}|{target}|{ts}".encode()


def firmar_aprobacion(action_class: str, role_aprobador: str, actor: str,
                      target: str, ts: float | None = None) -> ApprovalRequest:
    """Crea una ApprovalRequest firmada con el secreto del firmante."""
    ts = time.time() if ts is None else ts
    firma = hmac.new(SECRETO_FIRMA,
                     _mensaje(action_class, role_aprobador, actor, target, ts),
                     hashlib.sha256).hexdigest()
    return ApprovalRequest(action_class, role_aprobador, actor, target, ts, firma)


def _firma_valida(ap: ApprovalRequest) -> bool:
    esperado = hmac.new(SECRETO_FIRMA,
                        _mensaje(ap.action_class, ap.role_aprobador, ap.actor,
                                 ap.target, ap.ts),
                        hashlib.sha256).hexdigest()
    return hmac.compare_digest(esperado, ap.firma)


class AuditoriaAppendOnly:
    """Log JSONL append-only con hash encadenado (sha256(prev_hash + registro))."""

    def __init__(self, ruta: str):
        self.ruta = ruta
        d = os.path.dirname(ruta)
        if d:
            os.makedirs(d, exist_ok=True)
        if not os.path.exists(ruta):
            open(ruta, "w", encoding="utf-8").close()

    def _leer(self) -> list[dict]:
        with open(self.ruta, encoding="utf-8") as fh:
            return [json.loads(l) for l in fh if l.strip()]

    @property
    def prev_hash(self) -> str:
        registros = self._leer()
        return registros[-1]["hash"] if registros else "0" * 64

    @staticmethod
    def _calcular_hash(prev_hash: str, cuerpo: dict) -> str:
        base = prev_hash + json.dumps(cuerpo, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(base.encode("utf-8")).hexdigest()

    def append(self, cuerpo: dict) -> dict:
        """Agrega un evento. Nunca reescribe los existentes."""
        prev = self.prev_hash
        seq = len(self._leer()) + 1
        evento = {"seq": seq, "prev_hash": prev, **cuerpo}
        evento["hash"] = self._calcular_hash(prev, {k: v for k, v in evento.items()
                                                    if k not in ("hash", "prev_hash")})
        with open(self.ruta, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(evento, ensure_ascii=False) + "\n")
        return evento

    def verificar_integridad(self) -> tuple[bool, str]:
        """Recalcula toda la cadena; (False, detalle) si hubo manipulación."""
        registros = self._leer()
        prev = "0" * 64
        for i, ev in enumerate(registros, 1):
            if ev.get("seq") != i:
                return False, f"seq inesperado en evento {i}"
            if ev.get("prev_hash") != prev:
                return False, f"cadena rota en evento {i}"
            cuerpo = {k: v for k, v in ev.items() if k not in ("hash", "prev_hash")}
            if ev["hash"] != self._calcular_hash(prev, cuerpo):
                return False, f"hash inválido en evento {i} (manipulación detectada)"
            prev = ev["hash"]
        return True, "cadena íntegra"


class ActionHarness:
    """Veto de acciones externas + registro de auditoría."""

    def __init__(self, ruta_auditoria: str = os.path.join("auditoria", "harness.jsonl")):
        self.auditoria = AuditoriaAppendOnly(ruta_auditoria)

    def evaluar(self, action_class: str, actor: str, target: str,
                approval: ApprovalRequest | None = None) -> HarnessDecision:
        if action_class not in ROLES_POR_ACCION:
            return self._denegar(action_class, actor, target, RT_UNKNOWN_ACTION)

        if approval is None:
            return self._denegar(action_class, actor, target, RT_APPROVAL_MISSING)

        if approval.action_class != action_class:
            return self._denegar(action_class, actor, target, RT_APPROVAL_MISSING)

        rol_requerido = ROLES_POR_ACCION[action_class]
        if not _firma_valida(approval):
            return self._denegar(action_class, actor, target, RT_SIGNATURE_INVALID,
                                 approval=approval)

        # H-1 (ethical hacking): la aprobación debe estar atada al actor y al objetivo.
        if approval.actor != actor or approval.target != target:
            return self._denegar(action_class, actor, target, RT_APPROVAL_MISMATCH,
                                 approval=approval)

        if approval.role_aprobador != rol_requerido:
            return self._denegar(action_class, actor, target, RT_WRONG_ROLE,
                                 approval=approval)

        if time.time() - approval.ts > TTL_APROBACION_S:
            return self._denegar(action_class, actor, target, RT_EXPIRED,
                                 approval=approval)

        evento = self.auditoria.append({
            "tipo": "accion_concedida",
            "action_class": action_class,
            "actor": actor,
            "target": target,
            "rol_aprobador": approval.role_aprobador,
            "allow": True,
            "reason_code": RT_OK,
        })
        return HarnessDecision(True, RT_OK, evidence_ref=f"EV-{evento['hash'][:12]}")

    def _denegar(self, action_class: str, actor: str, target: str, code: str,
                 approval: ApprovalRequest | None = None) -> HarnessDecision:
        evento = self.auditoria.append({
            "tipo": "accion_denegada",
            "action_class": action_class,
            "actor": actor,
            "target": target,
            "rol_aprobador": approval.role_aprobador if approval else None,
            "allow": False,
            "reason_code": code,
        })
        return HarnessDecision(False, code, evidence_ref=f"EV-{evento['hash'][:12]}")
