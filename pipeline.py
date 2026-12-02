"""STRATA-SE PoC — Pipeline DevSecOps (Actividad 24).

`ejecutar_pipeline(cambios)` encadena etapas fijas:

    lint → tests → secretos → sbom → gates

Cada etapa deja **evidencia** (hash sha256 de etapa+detalle+estado). Ante un
fallo (natural en `cambios` o inyectado con `fallo_en`) el pipeline **se
detiene en esa etapa** y no ejecuta las siguientes, dejando la evidencia del
punto de parada. Política dura: **sin SBOM no hay release**
(`GATE.SBOM_AUSENTE`). Solo librería estándar; sin red real.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

ETAPAS: tuple[str, ...] = ("lint", "tests", "secretos", "sbom", "gates")

MOTIVO_OK = "OK"
MOTIVO_SBOM_AUSENTE = "GATE.SBOM_AUSENTE"
MOTIVO_GATE_BLOQUEADO = "GATE.BLOQUEADO"


@dataclass
class ResultadoPipeline:
    """Resultado del pipeline con evidencia hasta el punto de parada."""
    estado: str                       # "aprobado" | "fallido"
    etapa_detenida: str | None
    motivo: str
    evidencias: list[dict] = field(default_factory=list)


def _hash_evidencia(etapa: str, ok: bool, detalle: str) -> str:
    base = f"{etapa}|{ok}|{detalle}"
    return "sha256:" + hashlib.sha256(base.encode("utf-8")).hexdigest()[:16]


def _falla(cambios: dict, fallo_en: str | None, etapa: str) -> bool:
    return fallo_en == etapa


# --- etapas: (ok, detalle, motivo) ---

def _etapa_lint(cambios: dict, fallo_en: str | None) -> tuple[bool, str, str]:
    errores = int(cambios.get("lint_errores", 0))
    if _falla(cambios, fallo_en, "lint") or errores > 0:
        return False, f"lint: {errores or 1} error(es) de estilo", "ETAPA.LINT.FALLIDA"
    return True, "lint: sin errores de estilo", MOTIVO_OK


def _etapa_tests(cambios: dict, fallo_en: str | None) -> tuple[bool, str, str]:
    fallidos = int(cambios.get("tests_fallidos", 0))
    if _falla(cambios, fallo_en, "tests") or fallidos > 0:
        return False, f"tests: {fallidos or 1} prueba(s) fallida(s)", "ETAPA.TESTS.FALLIDA"
    return True, "tests: todas en verde", MOTIVO_OK


def _etapa_secretos(cambios: dict, fallo_en: str | None) -> tuple[bool, str, str]:
    hallazgos = int(cambios.get("secretos_detectados", 0))
    if _falla(cambios, fallo_en, "secretos") or hallazgos > 0:
        return False, f"secretos: {hallazgos or 1} secreto(s) expuesto(s)", \
            "ETAPA.SECRETOS.FALLIDA"
    return True, "secretos: sin hallazgos", MOTIVO_OK


def _etapa_sbom(cambios: dict, fallo_en: str | None) -> tuple[bool, str, str]:
    if _falla(cambios, fallo_en, "sbom"):
        return False, "sbom: fallo inyectado al generar el inventario", \
            "ETAPA.SBOM.FALLIDA"
    if cambios.get("sin_sbom"):
        # Política dura: sin SBOM no hay release.
        return False, "sbom: no se generó el inventario (política: sin SBOM no hay release)", \
            MOTIVO_SBOM_AUSENTE
    return True, "sbom: inventario generado (3 dependencias)", MOTIVO_OK


def _etapa_gates(cambios: dict, fallo_en: str | None) -> tuple[bool, str, str]:
    if _falla(cambios, fallo_en, "gates") or cambios.get("release_bloqueado"):
        return False, "gates: política de release no cumplida", MOTIVO_GATE_BLOQUEADO
    return True, "gates: todas las políticas cumplidas", MOTIVO_OK


_ETAPAS_FUNC = {
    "lint": _etapa_lint,
    "tests": _etapa_tests,
    "secretos": _etapa_secretos,
    "sbom": _etapa_sbom,
    "gates": _etapa_gates,
}


def ejecutar_pipeline(cambios: dict, fallo_en: str | None = None) -> ResultadoPipeline:
    """Ejecuta las etapas encadenadas y se detiene en el primer fallo.

    `cambios` describe el cambio (claves opcionales: `lint_errores`,
    `tests_fallidos`, `secretos_detectados`, `sin_sbom`,
    `release_bloqueado`). `fallo_en` inyecta un fallo simulado en una etapa
    de `ETAPAS` para demostrar la detención.
    """
    if not isinstance(cambios, dict):
        raise ValueError("cambios debe ser un dict")
    if fallo_en is not None and fallo_en not in ETAPAS:
        raise ValueError(f"fallo_en debe ser una de {ETAPAS}")

    evidencias: list[dict] = []
    for etapa in ETAPAS:
        ok, detalle, motivo = _ETAPAS_FUNC[etapa](cambios, fallo_en)
        evidencias.append({
            "etapa": etapa,
            "ok": ok,
            "detalle": detalle,
            "motivo": motivo if not ok else MOTIVO_OK,
            "hash_evidencia": _hash_evidencia(etapa, ok, detalle),
        })
        if not ok:
            return ResultadoPipeline(estado="fallido", etapa_detenida=etapa,
                                     motivo=motivo, evidencias=evidencias)
    return ResultadoPipeline(estado="aprobado", etapa_detenida=None,
                             motivo="RELEASE.APROBADO", evidencias=evidencias)
