"""STRATA-SE PoC — Retroalimentación automática hacia el desarrollo
(Actividad 24).

`generar_feedback(fallo)` convierte un fallo de evaluación o un incidente
`OPS.*` en una propuesta con formato **ADR-lite**:

    problema · causa · cambio_propuesto · prueba_que_lo_verifica

La propuesta entra a una `ColaFeedback` en estado `pendiente_revision`:
**nada se aplica solo**; `aplicar()` exige revisión humana previa
(`revisar(..., "aprobado", revisor=...)`).

Solo librería estándar; sin red real.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, is_dataclass


ESTADO_PENDIENTE = "pendiente_revision"
ESTADO_APROBADO = "aprobado"
ESTADO_RECHAZADO = "rechazado"


class FeedbackNoAplicableError(RuntimeError):
    """La propuesta no tiene revisión humana aprobada."""


@dataclass
class PropuestaADR:
    """Propuesta ADR-lite pendiente de revisión humana."""
    id: str
    origen: str                  # "evaluacion" | "incidente"
    problema: str
    causa: str
    cambio_propuesto: str
    prueba_que_lo_verifica: str
    estado: str = ESTADO_PENDIENTE
    revisor: str | None = None


def _como_dict(fallo) -> dict:
    if is_dataclass(fallo) and not isinstance(fallo, dict):
        return asdict(fallo)
    return dict(fallo) if isinstance(fallo, dict) else {}


def _feedback_evaluacion(datos: dict) -> tuple[str, str, str, str]:
    fallos = datos.get("fallos") or []
    ids = ", ".join(str(f.get("caso")) for f in fallos) or "sin detalle"
    puntuacion = datos.get("puntuacion")
    umbral = datos.get("umbral")
    if puntuacion is not None and umbral is not None:
        problema = (f"Gate de evaluación FAIL: puntuación {puntuacion} "
                    f"< umbral {umbral} (casos: {ids})")
    else:
        problema = datos.get("problema") or f"Fallo de evaluación (casos: {ids})"
    causa = (datos.get("causa")
             or f"la regla/modelo actual no cubre los casos: {ids}")
    cambio = (f"Incorporar los casos fallidos ({ids}) a la spec como regla "
              f"documentada y ampliar el golden set antes de re-evaluar")
    if fallos:
        primero = fallos[0]
        prueba = (f"test_golden_{primero.get('caso')}: espera "
                  f"{primero.get('esperado')!r} y hoy produce "
                  f"{primero.get('obtenido')!r}")
    else:
        prueba = "test del golden set completo con puntuación >= umbral"
    return problema, causa, cambio, prueba


def _feedback_incidente(datos: dict) -> tuple[str, str, str, str]:
    codigo = str(datos.get("codigo"))
    causa = datos.get("causa_propuesta") or "causa no determinada"
    servicio = datos.get("servicio") or "svc_prestamos"
    problema = f"Incidente {codigo} en {servicio}: {causa}"
    causa_txt = (f"detección actual insuficiente o umbral mal calibrado "
                 f"para {codigo}")
    cambio = (f"Añadir a la spec de detección de {servicio} una regla "
              f"explícita para {codigo} (umbral + correlación) y al runbook "
              f"su paso de verificación")
    prueba = (f"test_deteccion_{codigo.lower().replace('.', '_')}: serie "
              f"sintética que debe disparar {codigo}")
    return problema, causa_txt, cambio, prueba


def generar_feedback(fallo) -> PropuestaADR:
    """Convierte un fallo (evaluación u incidente) en una propuesta ADR-lite.

    Solo propone: la propuesta queda `pendiente_revision`, nunca se aplica.
    """
    datos = _como_dict(fallo)
    if not datos:
        raise ValueError("fallo vacío o de tipo no soportado")
    codigo = str(datos.get("codigo") or "")
    if codigo.startswith("OPS."):
        origen, (problema, causa, cambio, prueba) = "incidente", \
            _feedback_incidente(datos)
    else:
        origen = str(datos.get("origen") or "evaluacion")
        problema, causa, cambio, prueba = _feedback_evaluacion(datos)
    aid = "ADR-" + hashlib.sha256(
        json.dumps(datos, sort_keys=True, ensure_ascii=False,
                   default=str).encode("utf-8")).hexdigest()[:8].upper()
    return PropuestaADR(id=aid, origen=origen, problema=problema, causa=causa,
                        cambio_propuesto=cambio,
                        prueba_que_lo_verifica=prueba)


class ColaFeedback:
    """Cola de propuestas pendientes de revisión humana."""

    def __init__(self):
        self.propuestas: list[PropuestaADR] = []

    def agregar(self, propuesta: PropuestaADR) -> str:
        if not isinstance(propuesta, PropuestaADR):
            raise ValueError("se espera una PropuestaADR")
        if propuesta.estado != ESTADO_PENDIENTE:
            raise ValueError("solo entran propuestas pendientes")
        self.propuestas.append(propuesta)
        return propuesta.id

    def pendientes(self) -> list[PropuestaADR]:
        return [p for p in self.propuestas if p.estado == ESTADO_PENDIENTE]

    def obtener(self, pid: str) -> PropuestaADR:
        for p in self.propuestas:
            if p.id == pid:
                return p
        raise KeyError(f"propuesta desconocida: {pid}")

    def revisar(self, pid: str, decision: str, revisor: str | None = None) -> PropuestaADR:
        """Revisión humana: solo `aprobado`/`rechazado` con revisor."""
        if decision not in (ESTADO_APROBADO, ESTADO_RECHAZADO):
            raise ValueError("decision debe ser 'aprobado' o 'rechazado'")
        if decision == ESTADO_APROBADO and not revisor:
            raise ValueError("aprobar exige indicar el revisor humano")
        p = self.obtener(pid)
        if p.estado != ESTADO_PENDIENTE:
            raise ValueError(f"la propuesta {pid} ya fue revisada ({p.estado})")
        p.estado = decision
        p.revisor = revisor
        return p

    def aplicar(self, pid: str) -> dict:
        """Aplica el cambio SOLO si un humano lo aprobó; si no, rechaza."""
        p = self.obtener(pid)
        if p.estado != ESTADO_APROBADO:
            raise FeedbackNoAplicableError(
                f"propuesta {pid} en estado {p.estado}: falta revisión humana")
        return {"propuesta": p.id, "cambio_aplicado": True,
                "aplicado_por": p.revisor, "cambio": p.cambio_propuesto}
