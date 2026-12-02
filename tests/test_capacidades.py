"""Tests de las 8 capacidades restantes de la Actividad 24 (STRATA-SE)."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agente import (ESTADO_BLOQUEADO, ESTADO_COMPLETADO, ESTADO_DETENIDO,
                    MOTIVO_MAX_TURNS, MOTIVO_PRESUPUESTO, ejecutar)
from evaluacion import (GOLDEN_SET, RT_EVAL_BAJO_UMBRAL, RT_EVAL_OK,
                        evaluar, gate_evaluacion, predicciones_de_referencia)
from harness import (ActionHarness, RT_APPROVAL_MISSING, RT_OK,
                     firmar_aprobacion)
from incidente import (OPS_CORRELADO, OPS_ERRORES, OPS_LATENCIA, detectar,
                       serie_simulada)
from pipeline import ETAPAS, MOTIVO_SBOM_AUSENTE, ejecutar_pipeline
from recuperacion import Snapshot, crear_snapshot, hash_estado, recuperar
from remediacion import (EventoNoOperacionalError, ejecutar_remedio,
                         proponer_remedio, propooner_remedio)
from retroalimentacion import (ColaFeedback, ESTADO_APROBADO,
                               FeedbackNoAplicableError, generar_feedback)
from skill import (Contrato, RegistroSkills, Skill, SkillContratoError,
                   SkillSinContratoError)


class BaseTmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def ruta(self, nombre):
        return os.path.join(self.tmp.name, nombre)


# ---------------------------------------------------------------- 1. agente
class TestAgenteControlado(BaseTmp):
    def _harness(self):
        return ActionHarness(self.ruta("harness.jsonl"))

    def test_ejecucion_completa_con_aprobacion(self):
        h = self._harness()
        ap = firmar_aprobacion("contactar_cliente", "analista_credito",
                               actor="agente_strata", target="ANON-A1B2C3")
        r = ejecutar("gestionar cobranza de la cartera morosa", 5, 500,
                     harness=h, aprobacion=ap,
                     accion=("contactar_cliente", "ANON-A1B2C3"))
        self.assertEqual(r.estado, ESTADO_COMPLETADO)
        self.assertTrue(r.decision.allow)
        self.assertEqual(r.decision.reason_code, RT_OK)
        self.assertTrue(r.evidencia.startswith("EV-"))
        self.assertGreater(r.turnos_usados, 0)
        self.assertLessEqual(r.tokens_gastados, 500)

    def test_accion_sin_aprobacion_se_bloquea(self):
        h = self._harness()
        r = ejecutar("gestionar cobranza", 5, 500, harness=h, aprobacion=None,
                     accion=("contactar_cliente", "ANON-A1B2C3"))
        self.assertEqual(r.estado, ESTADO_BLOQUEADO)
        self.assertEqual(r.motivo, RT_APPROVAL_MISSING)
        self.assertFalse(r.decision.allow)
        with open(self.ruta("harness.jsonl"), encoding="utf-8") as fh:
            eventos = [json.loads(l) for l in fh if l.strip()]
        self.assertEqual(eventos[0]["tipo"], "accion_denegada")

    def test_tope_de_turnos_genera_escalamiento(self):
        h = self._harness()
        r = ejecutar("tarea larga de análisis completo", max_turns=3,
                     presupuesto_tokens=10000, tokens_por_turno=10,
                     turnos_necesarios=10, harness=h)
        self.assertEqual(r.estado, ESTADO_DETENIDO)
        self.assertEqual(r.motivo, MOTIVO_MAX_TURNS)
        self.assertEqual(r.escalamiento["destino"], "revision_humana")
        self.assertTrue(r.evidencia.startswith("EV-"))
        with open(self.ruta("harness.jsonl"), encoding="utf-8") as fh:
            eventos = [json.loads(l) for l in fh if l.strip()]
        self.assertEqual(eventos[0]["tipo"], "escalamiento_agente")
        self.assertEqual(eventos[0]["motivo"], MOTIVO_MAX_TURNS)

    def test_presupuesto_de_tokens_genera_escalamiento(self):
        h = self._harness()
        r = ejecutar("tarea que gasta mucho", max_turns=50,
                     presupuesto_tokens=120, tokens_por_turno=50,
                     turnos_necesarios=10, harness=h)
        self.assertEqual(r.estado, ESTADO_DETENIDO)
        self.assertEqual(r.motivo, MOTIVO_PRESUPUESTO)
        self.assertEqual(r.tokens_gastados, 100)   # no excede el techo
        self.assertEqual(r.escalamiento["motivo"], MOTIVO_PRESUPUESTO)

    def test_argumentos_invalidos(self):
        with self.assertRaises(ValueError):
            ejecutar("", 5, 500)
        with self.assertRaises(ValueError):
            ejecutar("tarea", 0, 500)
        with self.assertRaises(ValueError):
            ejecutar("tarea", 5, 0)


# ----------------------------------------------------------------- 2. skill
def _resumir(datos: dict) -> dict:
    texto = datos["texto"]
    return {"resumen": texto[:20], "palabras": len(texto.split())}


SKILL_MD = """# Skill: resumen_expediente
Resume un expediente de cliente a un texto corto.
## Entrada
- texto: str
## Salida
- resumen: str
- palabras: int
"""

SKILL_MD_SIN_SALIDA = """# Skill: rota
## Entrada
- texto: str
"""


class TestSkill(BaseTmp):
    def _registro(self):
        reg = RegistroSkills()
        skill = Skill(nombre="resumen_expediente",
                      contrato=Contrato(("texto",), ("resumen", "palabras")),
                      funcion=_resumir, descripcion="resume")
        reg.registrar(skill)
        return reg

    def test_skill_registrada_e_invocada(self):
        reg = self._registro()
        out = reg.invocar("resumen_expediente",
                          {"texto": "cliente con mora de tres meses"})
        self.assertEqual(out["palabras"], 6)
        self.assertEqual(len(reg.llamadas), 1)
        self.assertIsNone(reg.llamadas[0]["flujo"])

    def test_skill_sin_contrato_rechazada(self):
        reg = RegistroSkills()
        mala = Skill(nombre="mala", contrato=Contrato((), ()),
                     funcion=_resumir)
        with self.assertRaises(SkillSinContratoError):
            reg.registrar(mala)

    def test_carga_desde_md(self):
        ruta = self.ruta("SKILL.md")
        with open(ruta, "w", encoding="utf-8") as fh:
            fh.write(SKILL_MD)
        reg = RegistroSkills()
        skill = reg.cargar_desde_md(ruta, _resumir)
        self.assertEqual(skill.nombre, "resumen_expediente")
        self.assertEqual(skill.contrato.entrada, ("texto",))
        self.assertEqual(skill.contrato.salida, ("resumen", "palabras"))
        out = reg.invocar("resumen_expediente", {"texto": "hola cliente mío"})
        self.assertIn("resumen", out)

    def test_md_sin_contrato_de_salida_rechazado(self):
        ruta = self.ruta("SKILL_rota.md")
        with open(ruta, "w", encoding="utf-8") as fh:
            fh.write(SKILL_MD_SIN_SALIDA)
        reg = RegistroSkills()
        with self.assertRaises(SkillSinContratoError):
            reg.cargar_desde_md(ruta, _resumir)

    def test_misma_skill_dos_flujos_comparables(self):
        reg = self._registro()
        datos = {"texto": "cliente con mora de tres meses"}
        out_a = reg.invocar_flujo("flujo_origen", "resumen_expediente", datos)
        out_b = reg.invocar_flujo("flujo_destino", "resumen_expediente", datos)
        self.assertEqual(out_a, out_b)              # resultados comparables
        self.assertEqual([l["flujo"] for l in reg.llamadas],
                         ["flujo_origen", "flujo_destino"])
        self.assertEqual({l["skill"] for l in reg.llamadas},
                         {"resumen_expediente"})

    def test_entrada_y_salida_incompletas_rechazadas(self):
        reg = self._registro()
        with self.assertRaises(SkillContratoError):
            reg.invocar("resumen_expediente", {})   # falta 'texto'

        parcial = RegistroSkills()
        parcial.registrar(Skill(
            nombre="parcial", contrato=Contrato(("texto",), ("resumen",)),
            funcion=lambda d: {"otro": 1}))
        with self.assertRaises(SkillContratoError):
            parcial.invocar("parcial", {"texto": "x"})


# -------------------------------------------------------------- 3. pipeline
class TestPipeline(unittest.TestCase):
    def test_pipeline_aprobado_con_evidencia(self):
        res = ejecutar_pipeline({"arreglo": "fix de validación"})
        self.assertEqual(res.estado, "aprobado")
        self.assertIsNone(res.etapa_detenida)
        self.assertEqual([e["etapa"] for e in res.evidencias], list(ETAPAS))
        self.assertTrue(all(e["ok"] for e in res.evidencias))
        hashes = {e["hash_evidencia"] for e in res.evidencias}
        self.assertEqual(len(hashes), len(ETAPAS))
        self.assertTrue(all(h.startswith("sha256:") for h in hashes))

    def test_fallo_en_cada_etapa_detiene_y_deja_evidencia(self):
        for i, etapa in enumerate(ETAPAS):
            with self.subTest(etapa=etapa):
                res = ejecutar_pipeline({"arreglo": "x"}, fallo_en=etapa)
                self.assertEqual(res.estado, "fallido")
                self.assertEqual(res.etapa_detenida, etapa)
                # evidencia solo hasta la etapa de parada (las demás no corren)
                self.assertEqual(len(res.evidencias), i + 1)
                self.assertEqual(res.evidencias[-1]["ok"], False)
                self.assertNotIn("RELEASE.APROBADO", res.motivo)

    def test_sin_sbom_no_hay_release(self):
        res = ejecutar_pipeline({"arreglo": "x", "sin_sbom": True})
        self.assertEqual(res.estado, "fallido")
        self.assertEqual(res.etapa_detenida, "sbom")
        self.assertEqual(res.motivo, MOTIVO_SBOM_AUSENTE)
        self.assertNotIn("gates", [e["etapa"] for e in res.evidencias])

    def test_fallo_inyectado_invalido(self):
        with self.assertRaises(ValueError):
            ejecutar_pipeline({}, fallo_en="deploy")


# ------------------------------------------------------------ 4. evaluacion
class TestEvaluacion(unittest.TestCase):
    def test_evaluacion_perfecta_pasa_el_gate(self):
        preds = predicciones_de_referencia()
        res = evaluar(preds, GOLDEN_SET)
        self.assertEqual(res["puntuacion"], 1.0)
        self.assertEqual(res["fallos"], [])
        g = gate_evaluacion(res)
        self.assertTrue(g.allow)
        self.assertEqual(g.reason_code, RT_EVAL_OK)

    def test_evaluacion_parcial_puntua(self):
        preds = predicciones_de_referencia()
        preds["caso_sano"] = "rechazar"        # 2 de 5 mal
        preds["caso_mora_alta"] = "aprobado"
        res = evaluar(preds, GOLDEN_SET)
        self.assertEqual(res["puntuacion"], 0.6)
        self.assertEqual(res["aciertos"], 3)
        self.assertEqual(len(res["fallos"]), 2)

    def test_gate_bloquea_por_debajo_del_umbral(self):
        preds = predicciones_de_referencia()
        preds["caso_sano"] = "rechazar"
        preds["caso_mora_alta"] = "aprobado"
        preds["caso_limite"] = "rechazar"
        g = gate_evaluacion(evaluar(preds, GOLDEN_SET))   # 0.6 < 0.85
        self.assertFalse(g.allow)
        self.assertEqual(g.reason_code, RT_EVAL_BAJO_UMBRAL)

    def test_caso_faltante_cuenta_como_fallo(self):
        res = evaluar({"caso_sano": "aprobado", "caso_limite": "aprobado"},
                      GOLDEN_SET)
        self.assertEqual(res["total"], 5)
        self.assertEqual(res["aciertos"], 2)
        self.assertEqual(len(res["fallos"]), 3)
        self.assertIsNone(res["fallos"][0]["obtenido"])


# ------------------------------------------------------------- 5. incidente
class TestIncidente(unittest.TestCase):
    def test_serie_normal_sin_incidente(self):
        self.assertIsNone(detectar(serie_simulada("normal")))

    def test_pico_de_latencia_dispara_ops_latency_high(self):
        serie = [{"t": i, "latencia_ms": 520, "errores": 0}
                 for i in range(6)]
        ev = detectar(serie, umbral_latencia=200.0, umbral_errores=0.5)
        self.assertIsNotNone(ev)
        self.assertEqual(ev.codigo, OPS_LATENCIA)
        self.assertEqual(ev.nivel, "warning")
        self.assertTrue(ev.causa_propuesta)
        self.assertGreater(ev.latencia_media, 200.0)

    def test_latencia_y_errores_correlacionados(self):
        serie = [{"t": i, "latencia_ms": 600, "errores": 3}
                 for i in range(6)]
        ev = detectar(serie)
        self.assertEqual(ev.codigo, OPS_CORRELADO)
        self.assertEqual(ev.nivel, "critico")
        self.assertGreater(ev.correlacion, 0.5)
        self.assertIn("correlación", ev.causa_propuesta)

    def test_errores_sin_latencia(self):
        serie = [{"t": i, "latencia_ms": 90, "errores": 4}
                 for i in range(6)]
        ev = detectar(serie)
        self.assertEqual(ev.codigo, OPS_ERRORES)
        self.assertEqual(ev.nivel, "critico")

    def test_telemetria_invalida(self):
        with self.assertRaises(ValueError):
            detectar([])
        with self.assertRaises(ValueError):
            detectar([{"t": 0}])


# ----------------------------------------------------------- 6. remediacion
class TestRemediacion(BaseTmp):
    def _harness(self):
        return ActionHarness(self.ruta("harness.jsonl"))

    def _evento(self):
        serie = [{"t": i, "latencia_ms": 600, "errores": 3}
                 for i in range(6)]
        return detectar(serie, servicio="svc_prestamos")

    def test_propone_runbook_desde_evento(self):
        rb = propooner_remedio(self._evento())
        # alias proponer_remedio (grafía del enunciado) -> mismo runbook
        self.assertEqual(proponer_remedio(self._evento()).id, rb.id)
        self.assertTrue(rb.id.startswith("RB-"))
        self.assertEqual(rb.codigo_evento, OPS_CORRELADO)
        self.assertEqual(rb.action_class, "reiniciar_servicio")
        self.assertEqual(rb.estado, "propuesto")
        self.assertGreaterEqual(len(rb.pasos), 3)

    def test_evento_no_operacional_rechazado(self):
        with self.assertRaises(EventoNoOperacionalError):
            propooner_remedio({"codigo": "APP.BAD_REQUEST"})

    def test_ejecucion_con_aprobacion_firmada(self):
        h = self._harness()
        rb = propooner_remedio(self._evento())
        ap = firmar_aprobacion("reiniciar_servicio", "jefe_operaciones",
                               actor="agente_remediacion",
                               target=f"{rb.servicio}:{rb.id}")
        res = ejecutar_remedio(rb, ap, harness=h)
        self.assertTrue(res.ejecutado)
        self.assertEqual(res.reason_code, RT_OK)
        self.assertEqual(res.pasos_ejecutados, list(rb.pasos))
        self.assertEqual(rb.estado, "ejecutado")
        ok, detalle = h.auditoria.verificar_integridad()
        self.assertTrue(ok, detalle)
        with open(self.ruta("harness.jsonl"), encoding="utf-8") as fh:
            eventos = [json.loads(l) for l in fh if l.strip()]
        self.assertEqual(eventos[0]["tipo"], "accion_concedida")

    def test_ejecucion_sin_aprobacion_rechazada_y_auditada(self):
        h = self._harness()
        rb = propooner_remedio(self._evento())
        res = ejecutar_remedio(rb, None, harness=h)
        self.assertFalse(res.ejecutado)
        self.assertEqual(res.reason_code, RT_APPROVAL_MISSING)
        self.assertEqual(res.pasos_ejecutados, [])
        self.assertEqual(rb.estado, "rechazado")
        ok, detalle = h.auditoria.verificar_integridad()
        self.assertTrue(ok, detalle)
        with open(self.ruta("harness.jsonl"), encoding="utf-8") as fh:
            eventos = [json.loads(l) for l in fh if l.strip()]
        self.assertEqual(eventos[0]["tipo"], "accion_denegada")
        self.assertEqual(eventos[0]["reason_code"], RT_APPROVAL_MISSING)


# ---------------------------------------------------------- 7. recuperacion
class TestRecuperacion(BaseTmp):
    ESTADO_OK = {"modelo": "v3", "umbral": 0.35, "version": "0.1.0"}

    def test_rollback_y_verificacion_con_auditoria(self):
        aud = self.ruta("aud.jsonl")
        a = ActionHarness(aud)
        snap = crear_snapshot(dict(self.ESTADO_OK), etiqueta="corte_verde")
        corrupto = {"modelo": "v3", "umbral": 0.99, "version": "0.1.0"}
        res = recuperar(snap, estado_actual=corrupto, auditoria=a.auditoria)
        self.assertTrue(res.verificacion)
        self.assertTrue(res.rollback_aplicado)
        self.assertEqual(res.restaurado, self.ESTADO_OK)
        self.assertEqual(res.hash_esperado, res.hash_obtenido)
        self.assertEqual(res.evento_auditoria["tipo"], "recuperacion")
        self.assertTrue(res.integridad_auditoria[0], res.integridad_auditoria[1])

    def test_snapshot_manipulado_no_verifica(self):
        manipulado = Snapshot(id="SNAP-FALSO", hash_estado="f" * 64,
                              estado=dict(self.ESTADO_OK))
        res = recuperar(manipulado)
        self.assertFalse(res.verificacion)
        self.assertNotEqual(res.hash_esperado, res.hash_obtenido)
        self.assertIn("no coincide", res.detalle)

    def test_recuperacion_sin_auditoria(self):
        res = recuperar(dict(self.ESTADO_OK))
        self.assertTrue(res.verificacion)
        self.assertIsNone(res.integridad_auditoria)
        self.assertEqual(hash_estado(res.restaurado), res.hash_esperado)


# ------------------------------------------------------ 8. retroalimentacion
class TestRetroalimentacion(unittest.TestCase):
    FALLO_EVAL = {
        "origen": "evaluacion", "puntuacion": 0.6, "umbral": 0.85,
        "fallos": [{"caso": "caso_sano", "esperado": "aprobado",
                    "obtenido": "rechazar"}],
    }

    def test_feedback_desde_fallo_de_evaluacion(self):
        p = generar_feedback(self.FALLO_EVAL)
        self.assertEqual(p.origen, "evaluacion")
        self.assertEqual(p.estado, "pendiente_revision")
        for campo in (p.problema, p.causa, p.cambio_propuesto,
                      p.prueba_que_lo_verifica):
            self.assertTrue(campo and campo.strip())
        self.assertIn("caso_sano", p.problema)
        self.assertIn("caso_sano", p.prueba_que_lo_verifica)
        self.assertTrue(p.id.startswith("ADR-"))

    def test_feedback_desde_incidente(self):
        serie = [{"t": i, "latencia_ms": 600, "errores": 3}
                 for i in range(6)]
        ev = detectar(serie, servicio="svc_prestamos")
        p = generar_feedback(ev)
        self.assertEqual(p.origen, "incidente")
        self.assertIn(ev.codigo, p.problema)
        self.assertIn("test_deteccion_ops_correlated_degradation",
                      p.prueba_que_lo_verifica)

    def test_feedback_sin_fallo_rechazado(self):
        with self.assertRaises(ValueError):
            generar_feedback({})
        with self.assertRaises(ValueError):
            generar_feedback("no-dict")

    def test_cola_pendiente_no_aplica_sin_revision(self):
        cola = ColaFeedback()
        pid = cola.agregar(generar_feedback(self.FALLO_EVAL))
        self.assertEqual(len(cola.pendientes()), 1)
        with self.assertRaises(FeedbackNoAplicableError):
            cola.aplicar(pid)

    def test_revision_humana_habilita_la_aplicacion(self):
        cola = ColaFeedback()
        pid = cola.agregar(generar_feedback(self.FALLO_EVAL))
        with self.assertRaises(ValueError):        # aprobar sin revisor
            cola.revisar(pid, ESTADO_APROBADO, revisor=None)
        with self.assertRaises(ValueError):        # decisión inválida
            cola.revisar(pid, "tal_vez")
        cola.revisar(pid, ESTADO_APROBADO, revisor="tech_lead")
        res = cola.aplicar(pid)
        self.assertTrue(res["cambio_aplicado"])
        self.assertEqual(res["aplicado_por"], "tech_lead")
        self.assertEqual(cola.pendientes(), [])


if __name__ == "__main__":
    unittest.main()
