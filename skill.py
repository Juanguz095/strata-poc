"""STRATA-SE PoC — Reutilización de skills (Actividad 24).

Registro y carga de skills con **formato SKILL.md + función Python**:

* `## Entrada` / `## Salida` en el SKILL.md definen el contrato I/O;
* una skill sin contrato de entrada/salida se **rechaza**
  (`SkillSinContratoError`);
* la misma skill puede ser invocada desde 2 flujos distintos
  (`invocar_flujo`) produciendo resultados comparables, y cada llamada
  queda registrada.

Solo librería estándar; sin red real.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable


class SkillSinContratoError(ValueError):
    """La skill no declara contrato de entrada y salida."""


class SkillContratoError(ValueError):
    """Los datos no cumplen el contrato de la skill."""


class SkillDuplicadaError(ValueError):
    """Ya hay una skill registrada con ese nombre."""


@dataclass(frozen=True)
class Contrato:
    """Campos obligatorios de entrada y de salida."""
    entrada: tuple[str, ...]
    salida: tuple[str, ...]

    def validar_entrada(self, datos: dict) -> None:
        faltantes = [c for c in self.entrada if c not in datos]
        if faltantes:
            raise SkillContratoError(
                f"faltan campos de entrada: {', '.join(faltantes)}")

    def validar_salida(self, salida: dict) -> None:
        faltantes = [c for c in self.salida if c not in salida]
        if faltantes:
            raise SkillContratoError(
                f"la skill no cumplió su contrato de salida: {', '.join(faltantes)}")


@dataclass
class Skill:
    nombre: str
    contrato: Contrato
    funcion: Callable[[dict], dict]
    descripcion: str = ""
    origen: str = "registro"      # ruta del SKILL.md o "registro"


def parsear_skill_md(texto: str) -> tuple[str, str, list[str], list[str]]:
    """Extrae (nombre, descripción, entrada, salida) de un SKILL.md.

    Formato esperado::

        # Skill: resumen_expediente
        Descripción de la skill.
        ## Entrada
        - texto: str
        ## Salida
        - resumen: str
    """
    nombre = ""
    descripcion = ""
    entrada: list[str] = []
    salida: list[str] = []
    seccion = ""
    for linea in texto.splitlines():
        s = linea.strip()
        if not s:
            continue
        if s.startswith("##"):
            titulo = s.lstrip("#").strip().lower()
            if titulo.startswith("entrada"):
                seccion = "entrada"
            elif titulo.startswith("salida"):
                seccion = "salida"
            else:
                seccion = ""
            continue
        if s.startswith("#"):
            titulo = s.lstrip("#").strip()
            if not nombre:
                nombre = titulo.split(":", 1)[1].strip() if ":" in titulo else titulo
            seccion = ""
            continue
        if seccion in ("entrada", "salida"):
            item = s[1:].strip() if s[:1] in ("-", "*") else s
            campo = item.split(":", 1)[0].split()[0]
            (entrada if seccion == "entrada" else salida).append(campo)
        elif not descripcion:
            descripcion = s
    return nombre, descripcion, entrada, salida


class RegistroSkills:
    """Registro de skills: carga desde SKILL.md + invocación auditada."""

    def __init__(self):
        self.skills: dict[str, Skill] = {}
        self.llamadas: list[dict] = []

    # --- registro ---
    def registrar(self, skill: Skill) -> None:
        if not skill.nombre or not skill.nombre.strip():
            raise SkillSinContratoError("skill sin nombre")
        if not callable(skill.funcion):
            raise SkillSinContratoError("skill sin función asociada")
        if not skill.contrato.entrada or not skill.contrato.salida:
            raise SkillSinContratoError(
                f"skill {skill.nombre!r} sin contrato de entrada/salida")
        if skill.nombre in self.skills:
            raise SkillDuplicadaError(f"skill duplicada: {skill.nombre}")
        self.skills[skill.nombre] = skill

    def cargar_desde_md(self, ruta: str, funcion: Callable[[dict], dict]) -> Skill:
        """Carga una skill desde un SKILL.md y la registra con su función."""
        texto = Path(ruta).read_text(encoding="utf-8")
        nombre, descripcion, entrada, salida = parsear_skill_md(texto)
        if not nombre:
            nombre = Path(ruta).stem
        if not entrada or not salida:
            raise SkillSinContratoError(
                f"skill {nombre!r} sin contrato de entrada/salida en {ruta}")
        skill = Skill(nombre=nombre,
                      contrato=Contrato(tuple(entrada), tuple(salida)),
                      funcion=funcion, descripcion=descripcion, origen=ruta)
        self.registrar(skill)
        return skill

    # --- invocación ---
    def _obtener(self, nombre: str) -> Skill:
        if nombre not in self.skills:
            raise KeyError(f"skill desconocida: {nombre}")
        return self.skills[nombre]

    def _invocar(self, flujo: str | None, nombre: str, datos: dict) -> dict:
        skill = self._obtener(nombre)
        skill.contrato.validar_entrada(datos)
        salida = skill.funcion(dict(datos))
        if not isinstance(salida, dict):
            raise SkillContratoError(
                f"la skill {nombre!r} devolvió {type(salida).__name__}, no dict")
        skill.contrato.validar_salida(salida)
        self.llamadas.append({"flujo": flujo, "skill": nombre,
                              "campos_entrada": list(datos), "ok": True})
        return salida

    def invocar(self, nombre: str, datos: dict) -> dict:
        return self._invocar(None, nombre, datos)

    def invocar_flujo(self, flujo: str, nombre: str, datos: dict) -> dict:
        """Invoca la skill desde un flujo concreto (reutilización)."""
        return self._invocar(flujo, nombre, datos)
