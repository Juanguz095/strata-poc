"""STRATA-SE PoC — Model Router con cadena de fallback.

route(tarea, constraints) -> proveedor elegible.
invoke(...) recorre la cadena: proveedor A (simulable caído) -> B -> local mock,
y registra qué proveedor atendió la llamada.
"""
from __future__ import annotations

from dataclasses import dataclass, field


class ProviderDownError(RuntimeError):
    """El proveedor remoto no responde."""


@dataclass
class Proveedor:
    nombre: str
    remoto: bool            # los remotos pueden caer
    capacidades: set[str]
    prioridad: int
    disponible: bool = True


@dataclass
class RouteResult:
    proveedor: str
    cadena: list[str]           # fallback_chain: orden de intento
    intentos_fallidos: list[str] = field(default_factory=list)
    respuesta: str = ""
    atendido_por: str = ""


PROVEEDORES: dict[str, Proveedor] = {
    "proveedor_a": Proveedor("proveedor_a", True, {"general", "vision", "texto"}, 1),
    "proveedor_b": Proveedor("proveedor_b", True, {"general", "texto"}, 2),
    "local_mock": Proveedor("local_mock", False, {"general"}, 3),
}


class ModelRouter:
    def __init__(self):
        self.proveedores = {n: Proveedor(p.nombre, p.remoto, set(p.capacidades),
                                         p.prioridad, p.disponible)
                            for n, p in PROVEEDORES.items()}
        self.registro_llamadas: list[dict] = []

    # --- control de caídas simuladas ---
    def caer(self, nombre: str) -> None:
        self.proveedores[nombre].disponible = False

    def levantar(self, nombre: str) -> None:
        self.proveedores[nombre].disponible = True

    # --- enrutamiento ---
    def route(self, tarea: str, constraints: dict | None = None) -> str:
        """Devuelve el mejor proveedor sano para la tarea."""
        cadena = self.fallback_chain(tarea, constraints)
        sanos = [n for n in cadena if self.proveedores[n].disponible]
        if not sanos:
            raise ProviderDownError(f"sin proveedor disponible para {tarea!r}")
        return sanos[0]

    def fallback_chain(self, tarea: str, constraints: dict | None = None) -> list[str]:
        """Orden de intento: A -> B -> local mock (elegibles por capacidad,
        incluidos los caídos, para que el intento y su fallo queden registrados)."""
        constraints = constraints or {}
        requeridas = set(constraints.get("capacidades", []))
        elegibles = [
            p for p in sorted(self.proveedores.values(), key=lambda p: p.prioridad)
            if requeridas <= p.capacidades
        ]
        return [p.nombre for p in elegibles]

    def _llamar(self, nombre: str, tarea: str) -> str:
        p = self.proveedores[nombre]
        if not p.disponible:
            raise ProviderDownError(f"{nombre} caído")
        if p.remoto:
            # simulación de red: el remoto responde si sigue disponible
            return f"[{nombre}] resultado de {tarea}"
        return f"[local_mock] resultado simulado de {tarea}"

    def invoke(self, tarea: str, constraints: dict | None = None) -> RouteResult:
        """Ejecuta respetando la cadena de fallback y registra quién atendió."""
        cadena = self.fallback_chain(tarea, constraints)
        if not cadena:
            raise RuntimeError(f"sin proveedor elegible para {tarea!r}")
        fallidos: list[str] = []
        for nombre in cadena:
            try:
                respuesta = self._llamar(nombre, tarea)
            except ProviderDownError:
                fallidos.append(nombre)
                continue
            resultado = RouteResult(proveedor=cadena[0], cadena=cadena,
                                    intentos_fallidos=fallidos,
                                    respuesta=respuesta, atendido_por=nombre)
            self.registro_llamadas.append({
                "tarea": tarea,
                "elegido": cadena[0],
                "intentos_fallidos": list(fallidos),
                "atendido_por": nombre,
            })
            return resultado
        raise ProviderDownError(f"cadena de fallback agotada para {tarea!r}")
