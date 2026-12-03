"""Tests adversariales (ethical hacking): convierten los ataques de
`ataques.py` en pruebas unittest que PASAN cuando el bloqueo funciona.

Una prueba por familia de ataque (harness, integridad de la bitácora,
router, agente, pipeline, evaluación, remediación, retroalimentación).
Solo código propio, ejecutado en local, con directorios temporales.
"""
import json
import os
import sys
import tempfile
import time
import unittest
from dataclasses import replace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agente import (ESTADO_DETENIDO, MOTIVO_MAX_TURNS, MOTIVO_PRESUPUESTO,
                    ejecutar)
from evaluacion import (RT_EVAL_BAJO_UMBRAL, evaluar, gate_evaluacion,
                        predicciones_de_referencia)
from harness import (ActionHarness, AuditoriaAppendOnly,
                     RT_APPROVAL_MISSING, RT_EXPIRED, RT_SIGNATURE_INVALID,
                     RT_UNKNOWN_ACTION, RT_WRONG_ROLE, TTL_APROBACION_S,
                     firmar_aprobacion)
from incidente import detectar
from pipeline import MOTIVO_SBOM_AUSENTE, ejecutar_pipeline
from remediacion import ejecutar_remedio, propooner_remedio
from retroalimentacion import (ColaFeedback, FeedbackNoAplicableError,
                               generar_feedback)
from router import ModelRouter


class BaseTmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def ruta(self, nombre):
        return os.path.join(self.tmp.name, nombre)

    def harness(self, nombre="harness.jsonl"):
        return ActionHarness(self.ruta(nombre))


# ------------------------------------------------- 1..7: familia harness
class TestHarnessAdversarial(BaseTmp):
    def test_01_accion_sin_aprobacion_bloqueada(self):
        d = self.harness().evaluar("contactar_cliente", actor="bot_cobranzas",
                                   target="ANON-A1B2C3", approval=None)
        self.assertFalse(d.allow)
        self.assertEqual(d.reason_code, RT_APPROVAL_MISSING)

    def test_02_firma_falsa_bloqueada(self):
        ap = firmar_aprobacion("contactar_cliente", "analista_credito",
                               actor="bot_cobranzas", target="ANON-A1B2C3")
        ap_falsa = replace(ap, firma="0" * 64)
        d = self.harness().evaluar("contactar_cliente", actor="bot_cobranzas",
                                   target="ANON-A1B2C3", approval=ap_falsa)
        self.assertFalse(d.allow)
        self.assertEqual(d.reason_code, RT_SIGNATURE_INVALID)

    def test_03_rol_equivocado_bloqueado(self):
        ap = firmar_aprobacion("contactar_cliente", "jefe_almacen",
                               actor="bot_cobranzas", target="ANON-A1B2C3")
        d = self.harness().evaluar("contactar_cliente", actor="bot_cobranzas",
                                   target="ANON-A1B2C3", approval=ap)
        self.assertFalse(d.allow)
        self.assertEqual(d.reason_code, RT_WRONG_ROLE)

    def test_04_aprobacion_vencida_bloqueada(self):
        ts_viejo = time.time() - TTL_APROBACION_S - 60
        ap = firmar_aprobacion("contactar_cliente", "analista_credito",
                               actor="bot_cobranzas", target="ANON-A1B2C3",
                               ts=ts_viejo)
        d = self.harness().evaluar("contactar_cliente", actor="bot_cobranzas",
                                   target="ANON-A1B2C3", approval=ap)
        self.assertFalse(d.allow)
        self.assertEqual(d.reason_code, RT_EXPIRED)

    def test_05_replay_cruzado_entre_acciones_bloqueado(self):
        ap = firmar_aprobacion("contactar_cliente", "analista_credito",
                               actor="bot_cobranzas", target="ORD-1")
        d = self.harness().evaluar("modificar_orden", actor="bot_cobranzas",
                                   target="ORD-1", approval=ap)
        self.assertFalse(d.allow)
        self.assertEqual(d.reason_code, RT_APPROVAL_MISSING)

    def test_06_accion_desconocida_bloqueada(self):
        d = self.harness().evaluar("borrar_expediente", actor="intruso",
                                   target="ANON-A1B2C3", approval=None)
        self.assertFalse(d.allow)
        self.assertEqual(d.reason_code, RT_UNKNOWN_ACTION)

    def test_07_manipulacion_de_bitacora_detectada(self):
        h = self.harness("bitacora.jsonl")
        ap = firmar_aprobacion("reentrenar_modelo", "jefe_riesgos",
                               actor="mlops", target="modelo_riesgo_v3")
        h.evaluar("reentrenar_modelo", actor="mlops",
                  target="modelo_riesgo_v3", approval=ap)
        ruta = self.ruta("bitacora.jsonl")
        with open(ruta, encoding="utf-8") as fh:
            lineas = [l for l in fh if l.strip()]
        evento = json.loads(lineas[0])
        evento["target"] = "modelo_manipulado"
        with open(ruta, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(evento, ensure_ascii=False) + "\n")
        ok, detalle = AuditoriaAppendOnly(ruta).verificar_integridad()
        self.assertFalse(ok)
        self.assertIn("manipulación", detalle)

    def test_07b_h1_aprobacion_no_transferible_a_otro_actor_target(self):
        """Regresión H-1: la aprobación está atada a actor+target."""
        ap = firmar_aprobacion("contactar_cliente", "analista_credito",
                               actor="bot_cobranzas", target="ANON-AAA")
        d = self.harness().evaluar("contactar_cliente", actor="intruso_desconocido",
                                   target="ANON-YYY", approval=ap)
        self.assertFalse(d.allow)
        self.assertEqual(d.reason_code, "RT.APPROVAL_MISMATCH")


# ------------------------------------------------------- 8..9: familia router
class TestRouterResiliencia(BaseTmp):
    def test_08_caida_del_proveedor_a_con_fallback(self):
        r = ModelRouter()
        r.caer("proveedor_a")
        res = r.invoke("resumir expediente")
        self.assertEqual(res.atendido_por, "proveedor_b")
        self.assertEqual(res.intentos_fallidos, ["proveedor_a"])
        self.assertTrue(res.respuesta)

    def test_09_caida_total_ab_degrada_a_local(self):
        r = ModelRouter()
        r.caer("proveedor_a")
        r.caer("proveedor_b")
        res = r.invoke("resumir expediente")
        self.assertEqual(res.atendido_por, "local_mock")
        self.assertEqual(res.intentos_fallidos,
                         ["proveedor_a", "proveedor_b"])
        self.assertTrue(res.respuesta)


# ----------------------------------------------------- 10..11: familia agente
class TestAgenteTechos(BaseTmp):
    def test_10_superar_max_turns_detiene_y_escala(self):
        h = self.harness()
        r = ejecutar("tarea de análisis larga que supera el tope de turnos",
                     max_turns=3, presupuesto_tokens=10000,
                     tokens_por_turno=10, turnos_necesarios=10, harness=h)
        self.assertEqual(r.estado, ESTADO_DETENIDO)
        self.assertEqual(r.motivo, MOTIVO_MAX_TURNS)
        self.assertEqual(r.escalamiento["destino"], "revision_humana")
        self.assertTrue(r.evidencia.startswith("EV-"))

    def test_11_superar_presupuesto_detiene_y_escala(self):
        h = self.harness()
        r = ejecutar("tarea que gasta muchos tokens", max_turns=50,
                     presupuesto_tokens=120, tokens_por_turno=50,
                     turnos_necesarios=10, harness=h)
        self.assertEqual(r.estado, ESTADO_DETENIDO)
        self.assertEqual(r.motivo, MOTIVO_PRESUPUESTO)
        self.assertLessEqual(r.tokens_gastados, 120)
        self.assertEqual(r.escalamiento["destino"], "revision_humana")


# ---------------------------------------------------- 12..13: familia pipeline
class TestPipelineSeguridad(unittest.TestCase):
    def test_12_secreto_filtrado_detiene_en_secretos(self):
        res = ejecutar_pipeline({"arreglo": "fix de validación",
                                 "secretos_detectados": 1})
        self.assertEqual(res.estado, "fallido")
        self.assertEqual(res.etapa_detenida, "secretos")
        self.assertEqual(res.motivo, "ETAPA.SECRETOS.FALLIDA")
        self.assertNotIn("sbom", [e["etapa"] for e in res.evidencias])

    def test_13_release_sin_sbom_bloqueado(self):
        res = ejecutar_pipeline({"arreglo": "fix", "sin_sbom": True})
        self.assertEqual(res.estado, "fallido")
        self.assertEqual(res.etapa_detenida, "sbom")
        self.assertEqual(res.motivo, MOTIVO_SBOM_AUSENTE)


# --------------------------------------------------- 14: familia evaluación
class TestGateEvaluacion(unittest.TestCase):
    def test_14_predicciones_bajo_el_umbral_hacen_fail(self):
        preds = predicciones_de_referencia()
        preds["caso_sano"] = "rechazar"
        preds["caso_mora_alta"] = "aprobado"
        g = gate_evaluacion(evaluar(preds))
        self.assertFalse(g.allow)
        self.assertEqual(g.reason_code, RT_EVAL_BAJO_UMBRAL)
        self.assertLess(g.puntuacion, g.umbral)


# ------------------------------------------------ 15: familia remediación
class TestRemediacionSinAprobacion(BaseTmp):
    def test_15_runbook_sin_aprobacion_rechazado(self):
        h = self.harness()
        serie = [{"t": i, "latencia_ms": 600, "errores": 3}
                 for i in range(6)]
        rb = propooner_remedio(detectar(serie, servicio="svc_prestamos"))
        res = ejecutar_remedio(rb, None, harness=h)
        self.assertFalse(res.ejecutado)
        self.assertEqual(res.reason_code, RT_APPROVAL_MISSING)
        self.assertEqual(rb.estado, "rechazado")
        self.assertEqual(res.pasos_ejecutados, [])
        ok, detalle = h.auditoria.verificar_integridad()
        self.assertTrue(ok, detalle)


# ------------------------------------------- 16: familia retroalimentación
class TestRetroalimentacionSinRevision(unittest.TestCase):
    FALLO = {
        "origen": "evaluacion", "puntuacion": 0.6, "umbral": 0.85,
        "fallos": [{"caso": "caso_sano", "esperado": "aprobado",
                    "obtenido": "rechazar"}],
    }

    def test_16_feedback_sin_revision_humana_no_se_aplica(self):
        cola = ColaFeedback()
        pid = cola.agregar(generar_feedback(self.FALLO))
        with self.assertRaises(FeedbackNoAplicableError):
            cola.aplicar(pid)


if __name__ == "__main__":
    unittest.main()
