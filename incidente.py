"""STRATA-SE PoC — Detección inteligente de incidente (Actividad 24).

Telemetría simulada (serie de latencias/errores) + `detectar(serie)` con
umbral y correlación simple (fracción de muestras donde latencia y errores
se elevan a la vez). Produce un evento `OPS.*` con causa propuesta, o `None`
si la serie es normal.

Solo librería estándar; sin red real.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from statistics import mean

OPS_LATENCIA = "OPS.LATENCY_HIGH"
OPS_ERRORES = "OPS.ERROR_BURST"
OPS_CORRELADO = "OPS.CORRELATED_DEGRADATION"

UMBRAL_LATENCIA_MS = 200.0
UMBRAL_ERRORES = 0.5          # media de errores por muestra en la ventana
VENTANA_DEFECTO = 5


@dataclass(frozen=True)
class EventoIncidente:
    """Evento OPS.* con causa propuesta y evidencia de la ventana."""
    codigo: str
    nivel: str                  # "warning" | "critico"
    causa_propuesta: str
    servicio: str
    latencia_media: float
    tasa_errores: float
    correlacion: float          # fracción de muestras con ambos indicadores críticos
    ventana: tuple[int, ...] = field(default_factory=tuple)


def serie_simulada(escenario: str = "normal", n: int = 20,
                   semilla: int = 7) -> list[dict]:
    """Genera telemetría simulada determinista (dicts latencia_ms/errores)."""
    if n < 1:
        raise ValueError("n debe ser >= 1")
    if escenario not in ("normal", "degradacion", "errores_solo"):
        raise ValueError(f"escenario desconocido: {escenario}")
    rng = random.Random(semilla)
    serie: list[dict] = []
    for i in range(n):
        latencia = round(90 + rng.uniform(-15, 25), 1)
        errores = 0
        if escenario == "degradacion" and i >= n - 6:
            latencia = round(420 + rng.uniform(0, 80), 1)
            errores = rng.randint(1, 3)
        elif escenario == "errores_solo" and i >= n - 6:
            errores = rng.randint(2, 4)
        serie.append({"t": i, "latencia_ms": latencia, "errores": errores})
    return serie


def _ventana(serie: list[dict]) -> list[dict]:
    if not serie:
        raise ValueError("serie vacía")
    for m in serie:
        if "latencia_ms" not in m or "errores" not in m:
            raise ValueError("cada muestra requiere latencia_ms y errores")
    return serie


def detectar(serie: list[dict], umbral_latencia: float = UMBRAL_LATENCIA_MS,
             umbral_errores: float = UMBRAL_ERRORES,
             ventana: int = VENTANA_DEFECTO,
             servicio: str = "svc_prestamos") -> EventoIncidente | None:
    """Detecta degradación en las últimas `ventana` muestras.

    - latencia media > umbral y tasa de errores > umbral → evento correlado;
    - solo latencia → `OPS.LATENCY_HIGH`; solo errores → `OPS.ERROR_BURST`;
    - nada por encima de umbral → `None` (sin incidente).
    """
    if ventana < 1:
        raise ValueError("ventana debe ser >= 1")
    serie = _ventana(serie)
    recientes = serie[-ventana:]
    latencias = [float(m["latencia_ms"]) for m in recientes]
    errores = [float(m["errores"]) for m in recientes]
    lat_media = round(mean(latencias), 2)
    tasa_errores = round(mean(errores), 3)

    lat_critica = latencias and lat_media > umbral_latencia
    err_critico = tasa_errores > umbral_errores
    if not lat_critica and not err_critico:
        return None

    # Correlación simple: proporción de muestras con ambos indicadores críticos.
    criticas = sum(1 for m in recientes
                   if float(m["latencia_ms"]) > umbral_latencia
                   and float(m["errores"]) > umbral_errores)
    correlacion = round(criticas / len(recientes), 3)

    if lat_critica and err_critico:
        codigo, nivel = OPS_CORRELADO, "critico"
        causa = (f"saturación del backend: latencia ({lat_media} ms) y errores "
                 f"({tasa_errores}/muestra) suben a la vez; correlación "
                 f"{correlacion} en la ventana")
    elif lat_critica:
        codigo, nivel = OPS_LATENCIA, "warning"
        causa = (f"cuello de botella upstream: latencia media {lat_media} ms "
                 f"sin caída de errores")
    else:
        codigo, nivel = OPS_ERRORES, "critico"
        causa = (f"errores de aplicación: {tasa_errores} errores/muestra con "
                 f"latencia normal ({lat_media} ms)")

    return EventoIncidente(codigo=codigo, nivel=nivel, causa_propuesta=causa,
                           servicio=servicio, latencia_media=lat_media,
                           tasa_errores=tasa_errores, correlacion=correlacion,
                           ventana=tuple(m["t"] for m in recientes))
