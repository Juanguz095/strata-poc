"""Tests del Model Router con cadena de fallback."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from router import ModelRouter, ProviderDownError


class TestRouter(unittest.TestCase):
    def test_route_elige_proveedor_a(self):
        r = ModelRouter()
        self.assertEqual(r.route("resumir_expediente"), "proveedor_a")

    def test_fallback_cadena_completa(self):
        r = ModelRouter()
        self.assertEqual(r.fallback_chain("resumir_expediente"),
                         ["proveedor_a", "proveedor_b", "local_mock"])

    def test_proveedor_a_caido_sigue_funcionando(self):
        r = ModelRouter()
        r.caer("proveedor_a")
        res = r.invoke("resumir_expediente")
        self.assertEqual(res.atendido_por, "proveedor_b")
        self.assertEqual(res.intentos_fallidos, ["proveedor_a"])
        self.assertIn("proveedor_b", res.respuesta)

    def test_cae_a_y_b_usa_local_mock(self):
        r = ModelRouter()
        r.caer("proveedor_a")
        r.caer("proveedor_b")
        res = r.invoke("resumir_expediente")
        self.assertEqual(res.atendido_por, "local_mock")
        self.assertEqual(res.intentos_fallidos, ["proveedor_a", "proveedor_b"])

    def test_registro_quien_atendio(self):
        r = ModelRouter()
        r.caer("proveedor_a")
        r.invoke("tarea_1")
        self.assertEqual(r.registro_llamadas[0]["elegido"], "proveedor_a")
        self.assertEqual(r.registro_llamadas[0]["atendido_por"], "proveedor_b")
        self.assertEqual(r.registro_llamadas[0]["intentos_fallidos"],
                         ["proveedor_a"])

    def test_cadena_agotada_lanza_error(self):
        r = ModelRouter()
        for n in ("proveedor_a", "proveedor_b", "local_mock"):
            r.caer(n)
        with self.assertRaises(ProviderDownError):
            r.invoke("resumir_expediente")

    def test_constraint_de_capacidad(self):
        r = ModelRouter()
        cadena = r.fallback_chain("vision", {"capacidades": {"vision"}})
        self.assertEqual(cadena, ["proveedor_a"])


if __name__ == "__main__":
    unittest.main()
