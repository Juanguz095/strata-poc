"""Tests del harness de bloqueo y de la auditoría append-only."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import (ActionHarness, AuditoriaAppendOnly, ApprovalRequest,
                     firmar_aprobacion, RT_APPROVAL_MISSING, RT_OK,
                     RT_WRONG_ROLE, RT_SIGNATURE_INVALID)


class BaseAuditoria(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ruta = os.path.join(self.tmp.name, "harness.jsonl")
        self.h = ActionHarness(self.ruta)

    def tearDown(self):
        self.tmp.cleanup()


class TestBloqueoSinAprobacion(BaseAuditoria):
    def test_accion_sin_aprobacion_es_bloqueada(self):
        d = self.h.evaluar("contactar_cliente", actor="bot_cobranzas",
                           target="ANON-A1B2C3", approval=None)
        self.assertFalse(d.allow)
        self.assertEqual(d.reason_code, RT_APPROVAL_MISSING)

    def test_todas_las_clases_sin_aprobacion_se_bloquean(self):
        for accion in ("contactar_cliente", "modificar_orden", "reentrenar_modelo"):
            d = self.h.evaluar(accion, actor="bot", target="X", approval=None)
            self.assertFalse(d.allow, accion)
            self.assertEqual(d.reason_code, RT_APPROVAL_MISSING)


class TestAprobacionCorrecta(BaseAuditoria):
    def test_aprobacion_firmada_permite(self):
        ap = firmar_aprobacion("contactar_cliente", "analista_credito",
                               actor="bot_cobranzas", target="ANON-A1B2C3")
        d = self.h.evaluar("contactar_cliente", actor="bot_cobranzas",
                           target="ANON-A1B2C3", approval=ap)
        self.assertTrue(d.allow)
        self.assertEqual(d.reason_code, RT_OK)
        self.assertTrue(d.evidence_ref and d.evidence_ref.startswith("EV-"))
        with open(self.ruta, encoding="utf-8") as fh:
            eventos = [json.loads(l) for l in fh if l.strip()]
        self.assertEqual(len(eventos), 1)
        self.assertTrue(eventos[0]["allow"])


class TestRolEquivocado(BaseAuditoria):
    def test_rol_equivoado_rechazado(self):
        # jefe_almacen intenta aprobar una acción de analista de crédito
        ap = firmar_aprobacion("contactar_cliente", "jefe_almacen",
                               actor="bot_cobranzas", target="ANON-A1B2C3")
        d = self.h.evaluar("contactar_cliente", actor="bot_cobranzas",
                           target="ANON-A1B2C3", approval=ap)
        self.assertFalse(d.allow)
        self.assertEqual(d.reason_code, RT_WRONG_ROLE)

    def test_firma_invalida_rechazada(self):
        ap = firmar_aprobacion("contactar_cliente", "analista_credito",
                               actor="bot_cobranzas", target="ANON-A1B2C3")
        ap_falsificada = ApprovalRequest(ap.action_class, ap.role_aprobador,
                                         ap.actor, ap.target, ap.ts, "0" * 64)
        d = self.h.evaluar("contactar_cliente", actor="bot_cobranzas",
                           target="ANON-A1B2C3", approval=ap_falsificada)
        self.assertFalse(d.allow)
        self.assertEqual(d.reason_code, RT_SIGNATURE_INVALID)


class TestAuditoriaAppendOnly(BaseAuditoria):
    def test_cadena_encadenada(self):
        for i in range(3):
            ap = firmar_aprobacion("modificar_orden", "jefe_almacen",
                                   actor=f"op{i}", target="ORD-1")
            self.h.evaluar("modificar_orden", actor=f"op{i}", target="ORD-1",
                           approval=ap)
        with open(self.ruta, encoding="utf-8") as fh:
            eventos = [json.loads(l) for l in fh if l.strip()]
        self.assertEqual(len(eventos), 3)
        for i, ev in enumerate(eventos):
            self.assertEqual(ev["seq"], i + 1)
            self.assertEqual(ev["prev_hash"], "0" * 64 if i == 0
                             else eventos[i - 1]["hash"])
        ok, detalle = AuditoriaAppendOnly(self.ruta).verificar_integridad()
        self.assertTrue(ok, detalle)

    def test_detecta_manipulacion_de_evento(self):
        ap = firmar_aprobacion("reentrenar_modelo", "jefe_riesgos",
                               actor="mlops", target="modelo_riesgo_v3")
        self.h.evaluar("reentrenar_modelo", actor="mlops",
                       target="modelo_riesgo_v3", approval=ap)
        with open(self.ruta, encoding="utf-8") as fh:
            lineas = [l for l in fh if l.strip()]
        evento = json.loads(lineas[0])
        evento["target"] = "modelo_manipulado"          # ataque: reescribir
        with open(self.ruta, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(evento, ensure_ascii=False) + "\n")
        ok, detalle = AuditoriaAppendOnly(self.ruta).verificar_integridad()
        self.assertFalse(ok)
        self.assertIn("manipulación", detalle)

    def test_detecta_insercion_fuera_de_orden(self):
        ap = firmar_aprobacion("modificar_orden", "jefe_almacen",
                               actor="op1", target="ORD-9")
        self.h.evaluar("modificar_orden", actor="op1", target="ORD-9", approval=ap)
        with open(self.ruta, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"seq": 99, "prev_hash": "x", "hash": "y"}) + "\n")
        ok, _ = AuditoriaAppendOnly(self.ruta).verificar_integridad()
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
