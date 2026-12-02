"""STRATA-SE PoC — Dataset sintético de microfinanzas (100% generado, sin PII).

Solo random + estadística básica de la librería estándar. Sin scikit-learn.
Identificadores anonimizados con formato ANON-XXXXXX.
"""
from __future__ import annotations

import random
import string

CAMPOS = ("cliente_id", "monto_soles", "plazo_meses", "ingreso_mensual",
          "antiguedad_meses", "num_creditos", "mora_30d", "riesgo_score",
          "aprobado")


def _id_anonimo(rng: random.Random) -> str:
    sufijo = "".join(rng.choices(string.ascii_uppercase + string.digits, k=6))
    return f"ANON-{sufijo}"


def generar(n: int, semilla: int = 42) -> list[dict]:
    """Genera n registros sintéticos de microfinanzas. Sin PII real."""
    if n < 0:
        raise ValueError("n no puede ser negativo")
    rng = random.Random(semilla)
    filas: list[dict] = []
    for _ in range(n):
        ingreso = round(rng.lognormvariate(8.0, 0.45), 2)          # colas largas
        monto = round(min(ingreso * rng.uniform(0.5, 4.0), 60000), 2)
        plazo = rng.choice([3, 6, 9, 12, 18, 24])
        antiguedad = rng.randint(1, 120)
        creditos = max(0, int(rng.gauss(2.5, 1.5)))
        mora = 1 if rng.random() < 0.18 else 0
        # score de riesgo lineal + ruido, en [0, 100]
        riesgo = (0.35 * (mora * 60) + 0.25 * min(creditos * 10, 50)
                  + 0.20 * (100 - min(antiguedad, 100))
                  + 0.20 * rng.uniform(0, 100))
        riesgo = round(max(0.0, min(100.0, riesgo)), 1)
        aprobado = 1 if (riesgo < 55 and ingreso > 1200) else 0
        filas.append({
            "cliente_id": _id_anonimo(rng),
            "monto_soles": monto,
            "plazo_meses": plazo,
            "ingreso_mensual": ingreso,
            "antiguedad_meses": antiguedad,
            "num_creditos": creditos,
            "mora_30d": mora,
            "riesgo_score": riesgo,
            "aprobado": aprobado,
        })
    return filas


def resumen(filas: list[dict]) -> dict:
    """Estadística básica sin dependencias externas."""
    if not filas:
        return {"n": 0}
    montos = [f["monto_soles"] for f in filas]
    return {
        "n": len(filas),
        "monto_promedio": round(sum(montos) / len(montos), 2),
        "monto_min": min(montos),
        "monto_max": max(montos),
        "tasa_aprobacion": round(sum(f["aprobado"] for f in filas) / len(filas), 3),
        "pct_mora_30d": round(sum(f["mora_30d"] for f in filas) / len(filas), 3),
    }
