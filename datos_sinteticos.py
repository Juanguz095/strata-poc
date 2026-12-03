"""STRATA-SE PoC — Dataset sintético de microfinanzas (100% generado, sin PII).

Solo random + estadística básica de la librería estándar. Sin scikit-learn.
Identificadores anonimizados con formato ANON-XXXXXX.
"""
from __future__ import annotations

import random
import string
from math import exp, log1p

CAMPOS = ("cliente_id", "monto_soles", "plazo_meses", "ingreso_mensual",
          "antiguedad_meses", "num_creditos", "mora_30d", "riesgo_score",
          "aprobado")

# Señales añadidas por generar_enriquecido (siguen sin PII ni datos reales).
CAMPOS_ENRIQUECIDOS = ("cuota_mensual", "pagos_totales_12m",
                       "pagos_atrasados_12m", "tasa_mora_historica")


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


def generar_enriquecido(n: int, semilla: int = 42) -> list[dict]:
    """``generar(n)`` + señales de pago históricas coherentes con el dominio.

    Añade por fila (todo derivado de columnas ya observadas al corte):

    * ``cuota_mensual``: cuota de anualidad con tasa anual 18 %–38 % según
      ``riesgo_score`` (interacción monto × plazo × tasa);
    * ``pagos_totales_12m`` / ``pagos_atrasados_12m``: agregados temporales
      de pago de los últimos 12 meses (``atrasados`` ~ Binomial con una
      probabilidad latente que depende de mora, score y cuota/ingreso);
    * ``tasa_mora_historica``: ``atrasados / totales`` (12 m).

    El target NO se genera aquí: sigue derivándose en ``modelo.py`` de una
    función con ruido sobre estos observables.
    """
    filas = generar(n, semilla)
    rng = random.Random(semilla * 31 + 7)
    for f in filas:
        tasa_anual = 0.18 + 0.002 * f["riesgo_score"]      # 18 %–38 %
        i_m = tasa_anual / 12.0
        plazo = max(1, f["plazo_meses"])
        cuota = f["monto_soles"] * i_m / (1.0 - (1.0 + i_m) ** (-plazo))
        pagos = max(1, min(12, f["antiguedad_meses"]))     # pagos en 12 m
        z_p = (-1.60
               + 2.00 * f["mora_30d"]
               + 0.02 * (f["riesgo_score"] - 50.0)
               + 0.60 * log1p(cuota / max(f["ingreso_mensual"], 1.0))
               + rng.gauss(0.0, 0.70))
        p_atraso = 1.0 / (1.0 + exp(-z_p))
        atrasados = sum(1 for _ in range(pagos) if rng.random() < p_atraso)
        f["cuota_mensual"] = round(cuota, 2)
        f["pagos_totales_12m"] = pagos
        f["pagos_atrasados_12m"] = atrasados
        f["tasa_mora_historica"] = round(atrasados / pagos, 4)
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
