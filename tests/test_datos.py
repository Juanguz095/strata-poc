"""Tests del dataset sintético (sin PII, sin dependencias externas)."""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from datos_sinteticos import CAMPOS, generar, resumen


class TestDatosSinteticos(unittest.TestCase):
    def test_genera_n_registros(self):
        filas = generar(100)
        self.assertEqual(len(filas), 100)
        self.assertEqual(set(filas[0]), set(CAMPOS))

    def test_sin_pii_ids_anonimos(self):
        filas = generar(50)
        patron = re.compile(r"^ANON-[A-Z0-9]{6}$")
        for f in filas:
            self.assertRegex(f["cliente_id"], patron)

    def test_reproducible_con_semilla(self):
        self.assertEqual(generar(20, semilla=7), generar(20, semilla=7))
        self.assertNotEqual(generar(20, semilla=7), generar(20, semilla=8))

    def test_estadisticas_basicas(self):
        r = resumen(generar(500))
        self.assertEqual(r["n"], 500)
        self.assertLessEqual(r["monto_min"], r["monto_max"])
        self.assertGreater(r["tasa_aprobacion"], 0)
        self.assertLessEqual(r["tasa_aprobacion"], 1)


if __name__ == "__main__":
    unittest.main()
