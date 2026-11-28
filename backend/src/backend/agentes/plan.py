"""Lo que el planificador ELIGE para un ingreso (la parte que usa el agente de ingresos).

El planificador (con LLM) solo elige; nunca calcula montos de dinero:

- ``porcentaje_ahorro``: cuánto ahorrar, dentro del rango del mandato.
- ``monto_conversion_usd``: cuánto convertir, como máximo el tope del núcleo.

El agente de ingresos valida cada elección contra el mandato, calcula los montos con
``calcular_porcentaje`` y, si una elección no sirve, usa el plan de respaldo. Los impuestos
no forman parte del plan: siempre salen del mandato.

``PlanIngreso`` ignora los campos que no conoce, así que el plan completo del planificador
(con ``orden_pagos``, ``resumen``…) se puede validar directamente con él.
"""

from decimal import Decimal

from pydantic import BaseModel, Field, field_validator

DOS_DECIMALES = Decimal("0.01")


class DecisionPlan(BaseModel):
    """Una elección del planificador y su razón (la verá Valentina en el ``motivo``).

    ``valor`` None = el planificador no eligió: se usa el respaldo.
    """

    valor: Decimal | None = None
    razon: str = Field(default="", max_length=200)

    @field_validator("valor", mode="before")
    @classmethod
    def _sin_float(cls, valor):
        if isinstance(valor, float):
            # ValueError (no TypeError): es la que Pydantic convierte en ValidationError.
            raise ValueError("el valor debe llegar como string o Decimal, nunca float")  # noqa: TRY004
        return valor

    @field_validator("valor")
    @classmethod
    def _valor_valido(cls, valor: Decimal | None) -> Decimal | None:
        if valor is None:
            return None
        if not valor.is_finite():
            raise ValueError("el valor debe ser un número")
        try:
            redondeado = valor.quantize(DOS_DECIMALES)
        except ArithmeticError:   # números enormes ("1e50")
            raise ValueError("el valor es demasiado grande") from None
        if valor != redondeado:
            raise ValueError(f"el valor {valor} tiene más de 2 decimales")
        if valor < 0:
            raise ValueError("el valor no puede ser negativo")
        return valor

    @field_validator("razon")
    @classmethod
    def _una_linea(cls, razon: str) -> str:
        # Sin saltos de línea ni espacios de más: se muestra tal cual en una frase.
        return " ".join(razon.split())


class PlanIngreso(BaseModel):
    porcentaje_ahorro: DecisionPlan = Field(default_factory=DecisionPlan)
    monto_conversion_usd: DecisionPlan = Field(default_factory=DecisionPlan)
