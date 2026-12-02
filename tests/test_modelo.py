"""Tests del modelo predictivo (split temporal estricto, sin fuga, reproducible)."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np

import modelo

RUTA_METRICAS = modelo.RUTA_METRICAS
CLAVES_METRICAS = (
    "auc_roc", "brier", "umbral_fijo", "metricas_umbral_fijo",
    "capacidad_top_k", "n", "n_train", "n_test", "fecha_corte",
    "features", "target", "semilla", "split",
)
CLAVES_UMBRAL = ("umbral", "matriz_confusion", "sensibilidad",
                 "especificidad", "precision", "tasa_alerta")


def _redondear(valor, dec=6):
    if isinstance(valor, dict):
        return {k: _redondear(v, dec) for k, v in valor.items()}
    if isinstance(valor, list):
        return [_redondear(v, dec) for v in valor]
    if isinstance(valor, float):
        return round(valor, dec)
    return valor


class TestEntrenamiento(unittest.TestCase):
    """(a) El modelo entrena y produce un AUC creíble."""

    @classmethod
    def setUpClass(cls):
        cls.metricas = modelo.entrenar(n=3000, escribir=False)

    def test_auc_en_rango(self):
        auc = self.metricas["auc_roc"]
        self.assertGreaterEqual(auc, 0.5, f"AUC por debajo del azar: {auc}")
        self.assertLessEqual(auc, 1.0)

    def test_brier_en_rango(self):
        brier = self.metricas["brier"]
        self.assertGreater(brier, 0.0)
        self.assertLess(brier, 1.0)

    def test_matriz_confusion_consistente(self):
        m = self.metricas["metricas_umbral_fijo"]["matriz_confusion"]
        self.assertEqual(sum(m.values()), self.metricas["n_test"])
        self.assertEqual(set(m), {"tn", "fp", "fn", "tp"})

    def test_split_temporal_estricto(self):
        self.assertGreater(self.metricas["n_train"], self.metricas["n_test"])
        filas = modelo.generar_dataset(3000, modelo.SEMILLA)
        train, test, fecha_corte = modelo.corte_temporal(filas)
        self.assertLess(max(f["fecha_corte"] for f in train),
                        min(f["fecha_corte"] for f in test))
        self.assertEqual(max(f["fecha_corte"] for f in train), fecha_corte)


class TestSinFugaTemporal(unittest.TestCase):
    """(b) Ninguna feature usa información posterior al corte."""

    @classmethod
    def setUpClass(cls):
        cls.filas = modelo.generar_dataset(400, modelo.SEMILLA)

    def test_ninguna_feature_es_futura(self):
        prohibidas = {modelo.TARGET, "cliente_id", "aprobado", "fecha_corte"}
        self.assertEqual(len(set(modelo.FEATURES) & prohibidas), 0)
        for nombre in modelo.FEATURES:
            self.assertNotIn("atraso", nombre, f"{nombre} huele a target futuro")
            self.assertNotIn("futur", nombre)
            self.assertNotIn("proximo", nombre)
            self.assertNotIn("fecha", nombre)

    def test_mutar_target_no_cambia_las_features(self):
        X_original = modelo.matriz_features(self.filas)
        alteradas = [dict(f, **{modelo.TARGET: 1 - f[modelo.TARGET]})
                     for f in self.filas]
        np.testing.assert_array_equal(X_original,
                                      modelo.matriz_features(alteradas))

    def test_features_derivadas_solo_usan_columnas_del_corte(self):
        # ratio_cuota_ingreso se recalcula desde monto/plazo/ingreso del corte
        fila = dict(self.filas[0])
        ratio = (fila["monto_soles"] / fila["plazo_meses"]) / max(
            fila["ingreso_mensual"], 1.0)
        idx = modelo.FEATURES.index("ratio_cuota_ingreso")
        self.assertAlmostEqual(float(modelo.matriz_features([fila])[0][idx]), ratio)


class TestReproducibilidad(unittest.TestCase):
    """(c) Misma semilla -> mismas métricas."""

    def test_dos_corridas_identicas(self):
        m1 = modelo.entrenar(n=2000, escribir=False)
        m2 = modelo.entrenar(n=2000, escribir=False)
        self.assertEqual(_redondear(m1), _redondear(m2))

    def test_semilla_distinta_cambia_metricas(self):
        m1 = modelo.entrenar(n=2000, semilla=42, escribir=False)
        m2 = modelo.entrenar(n=2000, semilla=43, escribir=False)
        self.assertNotEqual(_redondear(m1), _redondear(m2))


class TestArtefactos(unittest.TestCase):
    """(d) metricas.json existe y trae las claves esperadas."""

    @classmethod
    def setUpClass(cls):
        modelo.entrenar(escribir=True)
        with open(RUTA_METRICAS, encoding="utf-8") as fh:
            cls.metricas = json.load(fh)

    def test_metricas_json_existe_con_claves(self):
        self.assertTrue(RUTA_METRICAS.exists())
        for clave in CLAVES_METRICAS:
            self.assertIn(clave, self.metricas, f"falta la clave {clave}")
        for clave in CLAVES_UMBRAL:
            self.assertIn(clave, self.metricas["metricas_umbral_fijo"])
            self.assertIn(clave, self.metricas["capacidad_top_k"])

    def test_metricas_coinciden_con_entrenamiento(self):
        esperado = modelo.entrenar(escribir=False)
        self.assertEqual(_redondear(self.metricas), _redondear(esperado))

    def test_modelo_pkl_existe_y_carga(self):
        import pickle
        self.assertTrue(modelo.RUTA_MODELO.exists())
        with open(modelo.RUTA_MODELO, "rb") as fh:
            artefacto = pickle.load(fh)
        self.assertEqual(list(artefacto["features"]), list(modelo.FEATURES))
        self.assertTrue(hasattr(artefacto["pipeline"], "predict_proba"))


if __name__ == "__main__":
    unittest.main()
