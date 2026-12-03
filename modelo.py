"""STRATA-SE PoC — Modelo predictivo de alerta temprana de mora (100% sintético).

Compara **TRES modelos** con **validación temporal estricta**:

* base de datos: ``datos_sinteticos.generar_enriquecido(n)`` (ids ANON-*,
  sin PII) con agregados de pago históricos y cuota mensual;
* se añade un calendario de cortes mensuales (fecha_corte, mes_corte) y un
  target futuro ``atraso_2_cuotas`` que NO es feature y que se deriva de una
  función de riesgo latente + ruido (no se fabrica para que el modelo acierte);
* features = originales + ratios e interacciones derivados, todos con
  información disponible al momento del corte (sin fuga temporal);
* split por fecha: train = primeros 70 % por fecha, test = últimos 30 %,
  sin barajar antes del corte (idéntico para los 3 modelos);
* se entrenan regresión logística, Random Forest y Gradient Boosting y se
  reporta AUC-ROC, Brier y sensibilidad al umbral 0,35 de los tres;
* selección: **mayor AUC en test** (desempate: menor Brier) → ese modelo se
  guarda como ``modelo.pkl``; se imprime su importancia de features;
* artefactos: ``modelo.pkl`` (pickle) y ``metricas.json``.

Uso:  python modelo.py
"""
from __future__ import annotations

import json
import pickle
from datetime import date
from pathlib import Path

import numpy as np
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, confusion_matrix, roc_auc_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

import datos_sinteticos

BASE_DIR = Path(__file__).resolve().parent
RUTA_MODELO = BASE_DIR / "modelo.pkl"
RUTA_METRICAS = BASE_DIR / "metricas.json"

SEMILLA = 42
N_DEFECTO = 20000
UMBRAL_FIJO = 0.35
K_TOP = 0.10                 # capacidad: top 10 % de la cartera
MESES_CORTE = 20             # calendario de cortes mensuales (día 15)
FECHA_BASE = date(2023, 1, 15)
VERSION_MODELO = "0.2.0"
TARGET = "atraso_2_cuotas"

# Los tres algoritmos se comparan con el MISMO split temporal.
MODELOS: tuple[str, ...] = ("regresion_logistica", "random_forest",
                            "gradient_boosting")
ETIQUETAS = {
    "regresion_logistica": "regresion_logistica sklearn",
    "random_forest": "random_forest sklearn",
    "gradient_boosting": "gradient_boosting sklearn",
}
CRITERIO_SELECCION = "mayor AUC-ROC en test (desempate: menor Brier)"

# Columnas que existen en el dataset pero que NO pueden ser feature:
#  - cliente_id: identificador, no variable explicativa;
#  - aprobado:  decisión de otorgamiento tomada con el score vigente (etiqueta de negocio);
#  - fecha_corte: solo se usa para partir, no como predictor;
#  - TARGET: información posterior al corte (¡fuga si entrara al modelo!).
FEATURES: tuple[str, ...] = (
    # --- originales (observables al corte) ---
    "monto_soles",
    "plazo_meses",
    "ingreso_mensual",
    "antiguedad_meses",
    "num_creditos",
    "mora_30d",
    "riesgo_score",
    # --- ratios e interacciones derivados (solo columnas del corte) ---
    "ratio_cuota_ingreso",     # (monto/plazo) / ingreso
    "ratio_monto_ingreso",     # monto / ingreso
    "exposicion_anual",        # monto * plazo / 12 (interacción monto×plazo)
    "mora_x_riesgo",           # mora_30d * (riesgo_score/100)
    # --- señales enriquecidas (agregados de pago + cuota) ---
    "cuota_mensual",           # anualidad con tasa según score
    "tasa_mora_historica",     # pagos atrasados / pagos totales (12 m)
    "pagos_atrasados_12m",     # agregado temporal de pago
    # --- estacionalidad (mes del corte: conocido al puntuar) ---
    "mes_corte",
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
    """Base generar_enriquecido(n) + fecha_corte/mes_corte + target futuro.

    El target se simula con un riesgo latente explicado por variables
    observables al corte (mora, cuota/ingreso, mora histórica de pagos,
    estacionalidad del corte) más ruido no observable, de modo que el modelo
    solo puede aprovechar información disponible en el momento del corte.
    Aquí NO se ajusta el target para que el modelo acierte: es la función
    generadora + ruido, y de ella depende el techo de AUC.
    """
    filas = datos_sinteticos.generar_enriquecido(n, semilla=semilla)
    rng = np.random.default_rng(semilla)
    for i, f in enumerate(filas):
        mes = min(MESES_CORTE - 1, i * MESES_CORTE // n) if n else 0
        fecha = _sumar_meses(FECHA_BASE, mes)
        f["fecha_corte"] = fecha
        f["mes_corte"] = fecha.month
        ratio = (f["monto_soles"] / f["plazo_meses"]) / max(f["ingreso_mensual"], 1.0)
        estacional = 1.0 if fecha.month in (11, 12, 1) else 0.0   # fin de año
        z = (-1.60
             + 1.55 * f["mora_30d"]
             + 0.28 * (f["num_creditos"] - 2.5)
             - 0.012 * f["antiguedad_meses"]
             + 0.50 * float(np.log1p(ratio))
             + 0.30 * (1.0 if f["plazo_meses"] >= 18 else 0.0)
             + 1.10 * f["tasa_mora_historica"]
             + 0.35 * estacional
             + rng.normal(0.0, 1.05))
        f[TARGET] = int(1.0 / (1.0 + np.exp(-z)) > rng.random())
    return filas


def _valores_fila(f: dict) -> dict:
    """Fila con las features derivadas recalculadas SOLO desde el corte."""
    v = dict(f)
    ingreso = max(f["ingreso_mensual"], 1.0)
    v["ratio_cuota_ingreso"] = (f["monto_soles"] / f["plazo_meses"]) / ingreso
    v["ratio_monto_ingreso"] = f["monto_soles"] / ingreso
    v["exposicion_anual"] = f["monto_soles"] * f["plazo_meses"] / 12.0
    v["mora_x_riesgo"] = f["mora_30d"] * (f["riesgo_score"] / 100.0)
    v["mes_corte"] = f["fecha_corte"].month
    return v


def matriz_features(filas: list[dict]) -> np.ndarray:
    """X construida SOLO con información disponible al momento del corte."""
    X = np.empty((len(filas), len(FEATURES)), dtype=float)
    for i, f in enumerate(filas):
        valores = _valores_fila(f)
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


# -------------------------------------------------------------- modelos -----
def _crear_modelo(nombre: str, semilla: int):
    """Fábrica de los tres candidatos (hiperparámetros fijos y declarados)."""
    if nombre == "regresion_logistica":
        return Pipeline([
            ("scaler", StandardScaler()),
            ("logreg", LogisticRegression(solver="lbfgs", max_iter=1000,
                                          random_state=semilla)),
        ])
    if nombre == "random_forest":
        return RandomForestClassifier(n_estimators=200, max_features="sqrt",
                                      min_samples_leaf=4,
                                      random_state=semilla, n_jobs=-1)
    if nombre == "gradient_boosting":
        return GradientBoostingClassifier(n_estimators=150, learning_rate=0.08,
                                          max_depth=3, random_state=semilla)
    raise ValueError(f"modelo desconocido: {nombre}")


def importancia_features(est, nombres: tuple[str, ...] = FEATURES
                         ) -> tuple[dict[str, float], str]:
    """Importancia del modelo ajustado: |coef| (logística) o feature_importances_."""
    if hasattr(est, "named_steps"):                     # pipeline de logística
        valores = np.abs(est.named_steps["logreg"].coef_[0])
        tipo = "coeficientes estandarizados (|coef|) de la regresion logistica"
    else:                                               # árboles
        valores = np.asarray(est.feature_importances_, dtype=float)
        tipo = "feature_importances_ del arbol (Gini/impurity)"
    pares = sorted(zip(nombres, valores), key=lambda p: -p[1])
    return {n: round(float(x), 6) for n, x in pares}, tipo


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
    """Entrena los 3 modelos con split temporal estricto y devuelve las métricas."""
    filas = generar_dataset(n, semilla)
    train, test, fecha_corte = corte_temporal(filas)

    X_train = matriz_features(train)
    y_train = np.array([f[TARGET] for f in train], dtype=int)
    X_test = matriz_features(test)
    y_test = np.array([f[TARGET] for f in test], dtype=int)

    resultados: dict[str, dict] = {}
    ajustes: dict[str, object] = {}
    for nombre in MODELOS:
        est = _crear_modelo(nombre, semilla)
        est.fit(X_train, y_train)
        scores = est.predict_proba(X_test)[:, 1]
        fijo = _evaluar(y_test, scores, UMBRAL_FIJO)
        resultados[nombre] = {
            "auc_roc": float(roc_auc_score(y_test, scores)),
            "brier": float(brier_score_loss(y_test, scores)),
            "sensibilidad_035": fijo["sensibilidad"],
            "metricas_umbral_fijo": fijo,
        }
        ajustes[nombre] = est

    # Selección: mayor AUC en test; empate → menor Brier.
    elegido = max(MODELOS,
                  key=lambda k: (resultados[k]["auc_roc"],
                                 -resultados[k]["brier"]))
    est_elegido = ajustes[elegido]

    # Umbral fijo 0,35 (comparable con FASE 1) y umbral por capacidad top-K
    # derivado SOLO de train del modelo elegido (sin usar etiquetas de test).
    scores_test = est_elegido.predict_proba(X_test)[:, 1]
    scores_train = est_elegido.predict_proba(X_train)[:, 1]
    top_k = _evaluar(y_test, scores_test,
                     float(np.quantile(scores_train, 1.0 - K_TOP)))
    umbral_top_k = top_k["umbral"]

    # Importancia del modelo elegido + coeficientes de la logística (siempre).
    importancia, tipo_importancia = importancia_features(est_elegido)
    coef = {nombre: round(float(valor), 6)
            for nombre, valor in zip(
                FEATURES, ajustes["regresion_logistica"]
                .named_steps["logreg"].coef_[0])}

    metricas = {
        "modelo": ETIQUETAS[elegido],
        "modelo_elegido": elegido,
        "criterio_seleccion": CRITERIO_SELECCION,
        "version_modelo": VERSION_MODELO,
        "fuente_datos": "datos_sinteticos.generar_enriquecido (sintético, sin PII, ANON-*)",
        "n": int(n),
        "semilla": int(semilla),
        "n_train": len(train),
        "n_test": len(test),
        "fecha_corte": fecha_corte.isoformat(),
        "split": "train = primeros 70% por fecha, test = últimos 30%, sin barajar",
        "features": list(FEATURES),
        "features_prohibidas": list(PROHIBIDAS),
        "target": TARGET,
        "auc_roc": resultados[elegido]["auc_roc"],
        "brier": resultados[elegido]["brier"],
        "modelos": resultados,
        "umbral_fijo": UMBRAL_FIJO,
        "metricas_umbral_fijo": resultados[elegido]["metricas_umbral_fijo"],
        "capacidad_top_k": {"k": K_TOP, **top_k},
        "coeficientes_estandarizados": coef,
        "importancia_features": importancia,
        "tipo_importancia": tipo_importancia,
        "fase1_referencia": FASE1,
    }

    if escribir:
        with open(ruta_modelo, "wb") as fh:
            pickle.dump({
                "pipeline": est_elegido,
                "modelo": elegido,
                "modelos_comparados": {k: {"auc_roc": v["auc_roc"],
                                           "brier": v["brier"]}
                                       for k, v in resultados.items()},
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
    print("Comparacion de 3 modelos (mismo split temporal 70/30):")
    for nombre in MODELOS:
        r = m["modelos"][nombre]
        marca = " <- elegido" if nombre == m["modelo_elegido"] else ""
        print(f"  {nombre:20s} AUC={r['auc_roc']:.4f} "
              f"Brier={r['brier']:.4f} "
              f"sensibilidad@0,35={r['sensibilidad_035']:.4f}{marca}")
    print(f"Criterio de eleccion: {m['criterio_seleccion']}")
    print(f"Modelo elegido: {m['modelo_elegido']} ({m['modelo']})")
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
    print(f"Importancia de features (modelo elegido; {m['tipo_importancia']}):")
    for nombre, valor in m["importancia_features"].items():
        print(f"  {nombre:24s} {valor:.4f}")
    print(f"FASE 1 (referencia): AUC {FASE1['auc']}, "
          f"sensibilidad {FASE1['sensibilidad']:.1%} al 0,35")
    print(f"Artefactos: {RUTA_MODELO.name}, {RUTA_METRICAS.name}")


def main() -> dict:
    metricas = entrenar()
    imprimir(metricas)
    return metricas


if __name__ == "__main__":
    main()
