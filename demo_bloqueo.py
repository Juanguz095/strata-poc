# -*- coding: utf-8 -*-
"""Demostración en vivo del harness: bloqueo, aprobación correcta y rol equivocado."""
import os, tempfile
from harness import ActionHarness, firmar_aprobacion, ROLES_POR_ACCION

tmp = tempfile.mkdtemp()
h = ActionHarness(ruta_auditoria=os.path.join(tmp, "demo.jsonl"))

print("=== DEMO STRATA-SE · Harness de acciones ===")
print("Acciones y rol requerido:", ROLES_POR_ACCION, "\n")

# 1) Sin aprobación -> bloqueado
d1 = h.evaluar("contactar_cliente", actor="bot_cobranzas", target="ANON-A1B2C3", approval=None)
print("1) Sin aprobación      -> allow=%s | reason=%s" % (d1.allow, d1.reason_code))

# 2) Rol equivocado -> bloqueado
ap_malo = firmar_aprobacion("contactar_cliente", role_aprobador="jefe_riesgos",
                            actor="bot_cobranzas", target="ANON-A1B2C3")
d2 = h.evaluar("contactar_cliente", actor="bot_cobranzas", target="ANON-A1B2C3", approval=ap_malo)
print("2) Rol equivocado      -> allow=%s | reason=%s" % (d2.allow, d2.reason_code))

# 3) Aprobación correcta -> permitido con evidencia
ap_ok = firmar_aprobacion("contactar_cliente", role_aprobador="analista_credito",
                          actor="bot_cobranzas", target="ANON-A1B2C3")
d3 = h.evaluar("contactar_cliente", actor="bot_cobranzas", target="ANON-A1B2C3", approval=ap_ok)
print("3) Rol correcto        -> allow=%s | reason=%s | evidencia=%s" % (d3.allow, d3.reason_code, d3.evidence_ref))

# 4) Auditoría: 3 eventos, integridad verificada
ok, msg = h.auditoria.verificar_integridad()
print("\n4) Auditoría append-only: eventos=%d | integridad=%s (%s)" % (len(h.auditoria._leer()), ok, msg))
