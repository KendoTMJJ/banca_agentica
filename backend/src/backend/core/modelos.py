"""Modelos compartidos del sistema (CONTRATOS.md §2, §3, §5, §6 y §7).

Todo el equipo importa desde aquí: agentes, núcleo, API y pruebas.
Cambiar este archivo es cambiar un contrato: avisar al equipo.
"""

from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator, model_validator

DOS_DECIMALES = Decimal("0.01")


def ahora() -> datetime:
    return datetime.now(UTC)


def normalizar_monto(valor: Decimal) -> Decimal:
    return Decimal(valor).quantize(DOS_DECIMALES)


# ---------------------------------------------------------------- enumeraciones


class Moneda(StrEnum):
    ARS = "ARS"
    USD = "USD"
    USDC = "USDC"


class Agente(StrEnum):
    INGRESOS = "ingresos"
    PAGOS = "pagos"
    RIESGO = "riesgo"


class TipoOperacion(StrEnum):
    SEPARAR_IMPUESTOS = "separar_impuestos"
    AHORRO_RENDIMIENTO = "ahorro_rendimiento"
    CONVERSION = "conversion"
    PAGO = "pago"
    CONGELAR_TARJETA = "congelar_tarjeta"


class EstadoOperacion(StrEnum):
    PROPUESTA = "propuesta"
    BLOQUEADA = "bloqueada"
    REQUIERE_APROBACION = "requiere_aprobacion"
    APROBADA = "aprobada"
    RECHAZADA = "rechazada"
    EJECUTANDO = "ejecutando"
    EJECUTADA = "ejecutada"
    FALLIDA = "fallida"
    DESCONOCIDA = "desconocida"


class TipoDecision(StrEnum):
    AUTO = "auto"
    REQUIERE_APROBACION = "requiere_aprobacion"
    BLOQUEADA = "bloqueada"


class EstadoEjecucion(StrEnum):
    PENDIENTE = "pendiente"
    PROCESANDO = "procesando"
    COMPLETADA = "completada"
    FALLIDA = "fallida"
    DESCONOCIDA = "desconocida"


# Máquina de estados (CONTRATOS §3): desde -> hacia permitidos.
TRANSICIONES_VALIDAS: dict[EstadoOperacion, set[EstadoOperacion]] = {
    EstadoOperacion.PROPUESTA: {
        EstadoOperacion.BLOQUEADA,
        EstadoOperacion.REQUIERE_APROBACION,
        EstadoOperacion.APROBADA,
    },
    EstadoOperacion.REQUIERE_APROBACION: {EstadoOperacion.APROBADA, EstadoOperacion.RECHAZADA},
    EstadoOperacion.APROBADA: {EstadoOperacion.EJECUTANDO},
    EstadoOperacion.EJECUTANDO: {
        EstadoOperacion.EJECUTADA,
        EstadoOperacion.FALLIDA,
        EstadoOperacion.DESCONOCIDA,
    },
    EstadoOperacion.DESCONOCIDA: {EstadoOperacion.EJECUTADA, EstadoOperacion.FALLIDA},
}

ESTADOS_FINALES = {
    EstadoOperacion.BLOQUEADA,
    EstadoOperacion.RECHAZADA,
    EstadoOperacion.EJECUTADA,
    EstadoOperacion.FALLIDA,
}


def transicion_valida(desde: EstadoOperacion, hacia: EstadoOperacion) -> bool:
    return hacia in TRANSICIONES_VALIDAS.get(desde, set())


# ---------------------------------------------------------------- operación


class Operacion(BaseModel):
    """La ficha que viaja entre todas las piezas (CONTRATOS §2)."""

    id: str = Field(default_factory=lambda: str(uuid4()))
    clave_idempotencia: str = ""
    thread_id: str
    agente: Agente
    tipo: TipoOperacion
    monto: Decimal = Field(gt=0)
    moneda: Moneda
    moneda_destino: Moneda | None = None
    origen: str
    destino: str
    motivo: str
    estado: EstadoOperacion = EstadoOperacion.PROPUESTA
    decision: TipoDecision | None = None
    regla_aplicada: str | None = None
    explicacion: str | None = None
    resultado: dict | None = None
    creado_en: datetime = Field(default_factory=ahora)
    decidido_en: datetime | None = None
    ejecutado_en: datetime | None = None

    @field_validator("monto")
    @classmethod
    def _dos_decimales(cls, valor: Decimal) -> Decimal:
        return normalizar_monto(valor)

    def model_post_init(self, _contexto) -> None:
        # La clave se genera UNA sola vez, al crear la propuesta.
        if not self.clave_idempotencia:
            self.clave_idempotencia = f"{self.tipo.value}_{self.id}"

    def payload(self) -> dict:
        """Campos que definen la operación (para el hash de idempotencia)."""
        return {
            "tipo": self.tipo.value,
            "monto": str(normalizar_monto(self.monto)),  # "200" y "200.00" = mismo hash
            "moneda": self.moneda.value,
            "moneda_destino": self.moneda_destino.value if self.moneda_destino else None,
            "origen": self.origen,
            "destino": self.destino,
        }


# ---------------------------------------------------------------- motor de reglas


class Decision(BaseModel):
    """Lo que devuelve evaluar() (CONTRATOS §5 y §7)."""

    decision: TipoDecision
    regla_aplicada: str
    detalle: str


class MontoConMoneda(BaseModel):
    monto: Decimal = Field(gt=0)
    moneda: Moneda


class ReglasIngresos(BaseModel):
    porcentaje_impuestos: Decimal = Field(default=Decimal(20), ge=0, le=100)
    porcentaje_ahorro: Decimal = Field(default=Decimal(10), ge=0, le=100)
    destino_ahorro: str = "rendimiento_usdc"

    @model_validator(mode="after")
    def _no_mas_del_100(self):
        if self.porcentaje_impuestos + self.porcentaje_ahorro > 100:
            raise ValueError("Impuestos + ahorro no pueden superar el 100% del ingreso")
        return self


class ReglasPagos(BaseModel):
    limite_sin_aprobacion: MontoConMoneda = Field(
        default_factory=lambda: MontoConMoneda(monto=Decimal("50.00"), moneda=Moneda.USD)
    )
    presupuesto_mensual: MontoConMoneda = Field(
        default_factory=lambda: MontoConMoneda(monto=Decimal("800.00"), moneda=Moneda.USD)
    )
    comercios_permitidos: list[str] = Field(
        default_factory=lambda: ["alquiler", "internet", "streaming_plus", "adobe", "gimnasio"]
    )


class ReglasRiesgo(BaseModel):
    multiplicador_cobro_anomalo: Decimal = Field(default=Decimal(2), gt=1)
    accion: str = "congelar_y_avisar"


class Reglas(BaseModel):
    """Las reglas que define la persona (CONTRATOS §5). Los valores por defecto son los de la demo."""

    moneda_local: Moneda = Moneda.ARS
    ingresos: ReglasIngresos = Field(default_factory=ReglasIngresos)
    pagos: ReglasPagos = Field(default_factory=ReglasPagos)
    riesgo: ReglasRiesgo = Field(default_factory=ReglasRiesgo)


# ---------------------------------------------------------------- Belo, bitácora, idempotencia


class Saldo(BaseModel):
    cuenta: str
    moneda: Moneda
    disponible: Decimal


class EventoBitacora(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    operacion_id: str
    tipo: str  # ej. "propuesta_creada", "transicion", "ejecucion", "error"
    mensaje: str
    fecha: datetime = Field(default_factory=ahora)


class Reserva(BaseModel):
    """Fila de ejecuciones_operacion (CONTRATOS §6)."""

    operacion_id: str
    clave_idempotencia: str
    hash_payload: str
    estado: EstadoEjecucion
    referencia_externa: str | None = None
    resultado: dict | None = None


# ---------------------------------------------------------------- errores


class TransicionInvalida(Exception):
    """El estado actual no permite esa transición (HTTP 409)."""


class ClaveReutilizada(Exception):
    """Misma clave de idempotencia con un payload distinto."""


class OperacionNoEncontrada(Exception):
    """No existe una operación con ese id (HTTP 404)."""


class OperacionInvalida(Exception):
    """La operación no cumple las condiciones del núcleo (p. ej. no llega como propuesta)."""
