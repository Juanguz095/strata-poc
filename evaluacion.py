"""STRATA-SE PoC — Evaluación automática de resultados (Actividad 24).

Golden set pequeño (`GOLDEN_SET`: caso → entrada + salida esperada) y
`evaluar(predicciones, golden)` → puntuación aciertos/total con detalle de
fallos. `gate_evaluacion` aplica un umbral: por debajo → **FAIL**
(`EV.BELOW_THRESHOLD`), que es lo que bloquea el release en el flujo.

Solo librería estándar; sin red real.
"""
from __future__ import annotations

from dataclasses import dataclass

UMBRAL_APROBACION = 0.85

RT_EVAL_OK = "EV.OK"
RT_EVAL_BAJO_UMBRAL = "EV.BELOW_THRESHOLD"

# --- sistema bajo prueba (regla de negocio de referencia) ---


def clasificar(entrada: dict) -> str:
    """Regla de referencia: mora → rechazar; si no, ingreso mínimo 1200."""
    if entrada.get("mora_30d", 0) == 1:
        return "rechazar"
    return "aprobado" if entrada.get("ingreso_mensual", 0) >= 1200 else "rechazar"


# --- golden set (5 casos, salida esperada) ---
GOLDEN_SET: dict[str, dict] = {
    "caso_mora_alta": {"entrada": {"ingreso_mensual": 5000, "mora_30d": 1},
                       "esperado": "rechazar"},
    "caso_ingreso_bajo": {"entrada": {"ingreso_mensual": 900, "mora_30d": 0},
                          "esperado": "rechazar"},
    "caso_sano": {"entrada": {"ingreso_mensual": 4200, "mora_30d": 0},
                  "esperado": "aprobado"},
    "caso_limite": {"entrada": {"ingreso_mensual": 1500, "mora_30d": 0},
                    "esperado": "aprobado"},
    "caso_mora_baja": {"entrada": {"ingreso_mensual": 3000, "mora_30d": 1},
                       "esperado": "rechazar"},
}


def predicciones_de_referencia(golden: dict | None = None) -> dict:
    """Predicciones del sistema bajo prueba sobre el golden set."""
    golden = GOLDEN_SET if golden is None else golden
    return {cid: clasificar(caso["entrada"]) for cid, caso in golden.items()}


def _coincide(esperado, obtenido) -> bool:
    if isinstance(esperado, bool) or isinstance(obtenido, bool):
        return esperado is obtenido
    if isinstance(esperado, (int, float)) and isinstance(obtenido, (int, float)):
        tolerancia = 1e-9 * max(1.0, abs(float(esperado)))
        return abs(float(esperado) - float(obtenido)) <= tolerancia
    return esperado == obtenido


def evaluar(predicciones: dict, golden: dict | None = None) -> dict:
    """Compara predicciones con el golden set y devuelve la puntuación."""
    golden = GOLDEN_SET if golden is None else golden
    if not isinstance(predicciones, dict):
        raise ValueError("predicciones debe ser un dict caso → salida")
    if not golden:
        raise ValueError("golden set vacío")
    aciertos = 0
    fallos: list[dict] = []
    for cid, caso in golden.items():
        esperado = caso["esperado"]
        if cid not in predicciones:
            fallos.append({"caso": cid, "esperado": esperado, "obtenido": None})
            continue
        obtenido = predicciones[cid]
        if _coincide(esperado, obtenido):
            aciertos += 1
        else:
            fallos.append({"caso": cid, "esperado": esperado, "obtenido": obtenido})
    puntuacion = aciertos / len(golden)
    return {"puntuacion": round(puntuacion, 4), "aciertos": aciertos,
            "total": len(golden), "fallos": fallos}


@dataclass(frozen=True)
class GateDecision:
    """Decisión del gate de evaluación (misma forma que HarnessDecision)."""
    allow: bool
    reason_code: str
    puntuacion: float
    umbral: float


def gate_evaluacion(resultado: dict,
                    umbral: float = UMBRAL_APROBACION) -> GateDecision:
    """Gate con umbral: puntuación por debajo → FAIL (bloqueo)."""
    if not 0.0 <= umbral <= 1.0:
        raise ValueError("umbral debe estar en [0, 1]")
    puntuacion = float(resultado["puntuacion"])
    if puntuacion >= umbral:
        return GateDecision(True, RT_EVAL_OK, puntuacion, umbral)
    return GateDecision(False, RT_EVAL_BAJO_UMBRAL, puntuacion, umbral)
