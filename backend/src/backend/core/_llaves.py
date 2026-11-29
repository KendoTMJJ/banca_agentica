"""Llaves de capacidad para las transiciones críticas (módulo PRIVADO del núcleo).

- LLAVE_MOTOR: la tiene solo decision.decidir_operacion(). Sin ella, nada sale de 'propuesta'.
- LLAVE_PERSONA: la tienen solo decision.aprobar_operacion() / rechazar_operacion().
  Sin ella, nada sale de 'requiere_aprobacion'.

Dentro de un programa Python nada es imposible, pero así el camino seguro es el único
público: usar estas llaves fuera de decision.py es explícito, se ve en una revisión y lo
frena la prueba de arquitectura (tests/test_arquitectura.py). Ningún agente debe importar esto.
"""


class Llave:
    __slots__ = ("nombre",)

    def __init__(self, nombre: str) -> None:
        self.nombre = nombre

    def __repr__(self) -> str:
        return f"<llave {self.nombre}>"


LLAVE_MOTOR = Llave("motor")
LLAVE_PERSONA = Llave("persona")
