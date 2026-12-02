"""STRATA-SE PoC — Modelo predictivo de alerta temprana de mora (100% sintético).

Regresión logística (scikit-learn) con **validación temporal estricta**:

* base de datos: ``datos_sinteticos.generar(n)`` (ids ANON-*, sin PII);
* se añade un calendario de cortes mensuales (fecha_corte) y un target futuro
  ``atraso_2_cuotas`` (atraso en las 2 próximas cuotas) que NO es feature;
* features = solo información disponible al momento del corte (sin fuga temporal);
* split por fecha: train = primeros 70 % por fecha, test = últimos 30 %,
  sin barajar antes del corte;
* métricas: AUC-ROC, Brier, matriz de confusión al umbral 0,35 y umbral
  calibrado por capacidad (top 10 % de la cartera);
* artefactos: ``modelo.pkl`` (pickle) y ``metricas.json``.

Uso:  python modelo.py
"""
from __future__ import annotations

import json
import pickle
from datetime import date
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, confusion_matrix, roc_auc_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

import datos_sinteticos

BASE_DIR = Path(__file__).resolve().parent
RUTA_MODELO = BASE_DIR / "modelo.pkl"
RUTA_METRICAS = BASE_DIR / "metricas.json"

SEMILLA = 42
N_DEFECTO = 5000
UMBRAL_FIJO = 0.35
K_TOP = 0.10                 # capacidad: top 10 % de la cartera
MESES_CORTE = 20             # calendario de cortes mensuales (día 15)
FECHA_BASE = date(2023, 1, 15)
VERSION_MODELO = "0.1.0"
TARGET = "atraso_2_cuotas"

# Columnas que existen en el dataset pero que NO pueden ser feature:
#  - cliente_id: identificador, no variable explicativa;
#  - aprobado:  decisión de otorgamiento tomada con el score vigente (etiqueta de negocio);
#  - fecha_corte: solo se usa para partir, no como predictor;
#  - TARGET: información posterior al corte (¡fuga si entrara al modelo!).
FEATURES: tuple[str, ...] = (
    "monto_soles",
    "plazo_meses",
    "ingreso_mensual",
    "antiguedad_meses",
    "num_creditos",
    "mora_30d",
    "riesgo_score",
    "ratio_cuota_ingreso",     # cuota estimada / ingreso, calculada al corte
)

PROHIBIDAS = (TARGET, "cliente_id", "aprobado", "fecha_corte")

# Referencia FASE 1 (auditoría): AUC 0,744 y sensibilidad 5,5 % con umbral 0,35.
FASE1 = {"auc": 0.744, "sensibilidad": 0.055}


# ---------------------------------------------------------------- datos -----
def _sumar_meses(fecha: date, k: int) -> date:
    anio = fecha.year + (fecha.month - 1 + k) // 12
    mes = (fecha.month - 1 + k) % 12 + 1
    return date(anio, mes, 15)


def generar_dataset(n: int = N_DEFECTO, semilla: int = SEMILLA) -> list[dict]:
    """Base generar(n) + fecha_corte (calendario mensual) + target futuro.

    El target se simula con un riesgo latente explicado por variables
    observables al corte más ruido no observable, de modo que el modelo solo
    puede aprovechar información disponible en el momento del corte.
    """
    filas = datos_sinteticos.generar(n, semilla=semilla)
    rng = np.random.default_rng(semilla)
    for i, f in enumerate(filas):
        mes = min(MESES_CORTE - 1, i * MESES_CORTE // n) if n else 0
        f["fecha_corte"] = _sumar_meses(FECHA_BASE, mes)
        ratio = (f["monto_soles"] / f["plazo_meses"]) / max(f["ingreso_mensual"], 1.0)
        z = (-1.30
             + 1.70 * f["mora_30d"]
             + 0.30 * (f["num_creditos"] - 2.5)
             - 0.012 * f["antiguedad_meses"]
             + 0.55 * float(np.log1p(ratio))
             + 0.35 * (1.0 if f["plazo_meses"] >= 18 else 0.0)
             + rng.normal(0.0, 1.10))
        f[TARGET] = int(1.0 / (1.0 + np.exp(-z)) > rng.random())
    return filas


def matriz_features(filas: list[dict]) -> np.ndarray:
    """X construida SOLO con información disponible al momento del corte."""
    X = np.empty((len(filas), len(FEATURES)), dtype=float)
    for i, f in enumerate(filas):
        ratio = (f["monto_soles"] / f["plazo_meses"]) / max(f["ingreso_mensual"], 1.0)
        valores = dict(f)
        valores["ratio_cuota_ingreso"] = ratio
        X[i] = [valores[c] for c in FEATURES]
    return X


def corte_temporal(filas: list[dict], proporcion_train: float = 0.70
                   ) -> tuple[list[dict], list[dict], date]:
    """Ordena por fecha y parte 70/30 SIN barajar: max(fecha_train) < min(fecha_test)."""
    ordenadas = sorted(filas, key=lambda f: f["fecha_corte"])
    idx = int(round(proporcion_train * len(ordenadas)))
    idx = max(1, min(idx, len(ordenadas) - 1))
    fecha_corte = ordenadas[idx - 1]["fecha_corte"]
    train = [f for f in ordenadas if f["fecha_corte"] <= fecha_corte]
    test = [f for f in ordenadas if f["fecha_corte"] > fecha_corte]
    if not test or max(f["fecha_corte"] for f in train) >= min(
            f["fecha_corte"] for f in test):
        raise ValueError("el corte temporal no separa train y test de forma estricta")
    return train, test, fecha_corte


# ------------------------------------------------------------- métricas -----
def _evaluar(y_true: np.ndarray, scores: np.ndarray, umbral: float) -> dict:
    y_pred = (scores >= umbral).astype(int)
    tn, fp, fn, tp = (int(v) for v in
                      confusion_matrix(y_true, y_pred, labels=[0, 1]).ravel())
    positivos = tp + fn
    negativos = tn + fp
    return {
        "umbral": float(umbral),
        "matriz_confusion": {"tn": tn, "fp": fp, "fn": fn, "tp": tp},
        "sensibilidad": tp / positivos if positivos else 0.0,
        "especificidad": tn / negativos if negativos else 0.0,
        "precision": tp / (tp + fp) if (tp + fp) else 0.0,
        "tasa_alerta": (tp + fp) / len(y_true) if len(y_true) else 0.0,
    }


def entrenar(n: int = N_DEFECTO, semilla: int = SEMILLA, escribir: bool = True,
             ruta_modelo: Path | str = RUTA_MODELO,
             ruta_metricas: Path | str = RUTA_METRICAS) -> dict:
    """Entrena con split temporal estricto y devuelve las métricas."""
    filas = generar_dataset(n, semilla)
    train, test, fecha_corte = corte_temporal(filas)

    X_train = matriz_features(train)
    y_train = np.array([f[TARGET] for f in train], dtype=int)
    X_test = matriz_features(test)
    y_test = np.array([f[TARGET] for f in test], dtype=int)

    pipe = Pipeline([
        ("scaler", StandardScaler()),
        ("logreg", LogisticRegression(solver="lbfgs", max_iter=1000,
                                      random_state=semilla)),
    ])
    pipe.fit(X_train, y_train)

    scores_train = pipe.predict_proba(X_train)[:, 1]
    scores_test = pipe.predict_proba(X_test)[:, 1]
    auc = float(roc_auc_score(y_test, scores_test))
    brier = float(brier_score_loss(y_test, scores_test))

    # Umbral fijo 0,35 (comparable con FASE 1) y umbral por capacidad top-K
    # derivado SOLO de train (sin usar etiquetas de test).
    fijo = _evaluar(y_test, scores_test, UMBRAL_FIJO)
    umbral_top_k = float(np.quantile(scores_train, 1.0 - K_TOP))
    top_k = _evaluar(y_test, scores_test, umbral_top_k)

    coef = {nombre: round(float(valor), 6)
            for nombre, valor in zip(FEATURES, pipe.named_steps["logreg"].coef_[0])}

    metricas = {
        "modelo": "regresion_logistica sklearn",
        "version_modelo": VERSION_MODELO,
        "fuente_datos": "datos_sinteticos.generar (sintético, sin PII, ANON-*)",
        "n": int(n),
        "semilla": int(semilla),
        "n_train": len(train),
        "n_test": len(test),
        "fecha_corte": fecha_corte.isoformat(),
        "split": "train = primeros 70% por fecha, test = últimos 30%, sin barajar",
        "features": list(FEATURES),
        "features_prohibidas": list(PROHIBIDAS),
        "target": TARGET,
        "auc_roc": auc,
        "brier": brier,
        "umbral_fijo": UMBRAL_FIJO,
        "metricas_umbral_fijo": fijo,
        "capacidad_top_k": {"k": K_TOP, **top_k},
        "coeficientes_estandarizados": coef,
        "fase1_referencia": FASE1,
    }

    if escribir:
        with open(ruta_modelo, "wb") as fh:
            pickle.dump({
                "pipeline": pipe,
                "features": list(FEATURES),
                "target": TARGET,
                "umbral_fijo": UMBRAL_FIJO,
                "umbral_top_k": umbral_top_k,
                "k_top": K_TOP,
                "semilla": semilla,
                "n": n,
                "fecha_corte": fecha_corte.isoformat(),
                "version": VERSION_MODELO,
            }, fh)
        with open(ruta_metricas, "w", encoding="utf-8") as fh:
            json.dump(metricas, fh, ensure_ascii=False, indent=2)
    return metricas


def imprimir(metricas: dict) -> None:
    m = metricas
    f = m["metricas_umbral_fijo"]
    t = m["capacidad_top_k"]
    print("=== STRATA-SE - modelo predictivo (datos sinteticos) ===")
    print(f"n={m['n']} semilla={m['semilla']} | train={m['n_train']} "
          f"test={m['n_test']} | corte={m['fecha_corte']}")
    print(f"features ({len(m['features'])}): {', '.join(m['features'])}")
    print(f"AUC-ROC      : {m['auc_roc']:.4f}")
    print(f"Brier        : {m['brier']:.4f}")
    print(f"Umbral 0,35  : matriz={f['matriz_confusion']} "
          f"sensibilidad={f['sensibilidad']:.4f} "
          f"especificidad={f['especificidad']:.4f} "
          f"precision={f['precision']:.4f} "
          f"tasa_alerta={f['tasa_alerta']:.4f}")
    print(f"Top {t['k'] * 100:.0f}% (umbral {t['umbral']:.4f}): "
          f"matriz={t['matriz_confusion']} "
          f"sensibilidad={t['sensibilidad']:.4f} "
          f"precision={t['precision']:.4f} "
          f"tasa_alerta={t['tasa_alerta']:.4f}")
    print(f"FASE 1 (referencia): AUC {FASE1['auc']}, "
          f"sensibilidad {FASE1['sensibilidad']:.1%} al 0,35")
    print(f"Artefactos: {RUTA_MODELO.name}, {RUTA_METRICAS.name}")


def main() -> dict:
    metricas = entrenar()
    imprimir(metricas)
    return metricas


if __name__ == "__main__":
    main()
