"""Modelos compartidos del sistema (CONTRATOS.md §2, §3, §5, §6 y §7).

Todo el equipo importa desde aquí: agentes, núcleo, API y pruebas.
Cambiar este archivo es cambiar un contrato: avisar al equipo.
"""

from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator, model_validator

DOS_DECIMALES = Decimal("0.01")


def ahora() -> datetime:
    return datetime.now(UTC)


def normalizar_monto(valor: Decimal) -> Decimal:
    """Formato canónico de un monto YA válido (p. ej. "200" → 200.00). No sirve para validar."""
    return Decimal(valor).quantize(DOS_DECIMALES)


def validar_monto(valor: Decimal) -> Decimal:
    """Montos que ENTRAN al sistema: positivos y con máximo 2 decimales. Nunca se redondean
    en silencio: "0.004" o "200.005" son un error, no 0.00 ni 200.00.
    """
    valor = Decimal(valor)
    if not valor.is_finite():
        raise ValueError("El monto debe ser un número")
    if valor != valor.quantize(DOS_DECIMALES):
        raise ValueError(f"El monto {valor} tiene más de 2 decimales")
    if valor <= 0:
        raise ValueError("El monto debe ser mayor que cero")
    return valor.quantize(DOS_DECIMALES)


def calcular_porcentaje(monto: Decimal, porcentaje: Decimal) -> Decimal:
    """Única forma de calcular un porcentaje de dinero: la usan el motor Y los agentes,
    así el agente propone exactamente lo que el motor espera (redondeo al centavo, mitad hacia arriba).
    """
    return (Decimal(monto) * Decimal(porcentaje) / Decimal(100)).quantize(DOS_DECIMALES, rounding=ROUND_HALF_UP)


# OBSOLETO (alias temporal): el ahorro va a la alcancía del mandato (ReglasIngresos.alcancia_ahorro).
# Se mantiene solo para que el código viejo siga importando; se quita cuando nadie lo use.
CUENTAS_AHORRO = {"rendimiento_usdc"}


# ---------------------------------------------------------------- enumeraciones


class Moneda(StrEnum):
    USD = "USD"
    USDC = "USDC"
    ARS = "ARS"  # Argentina · ARGt
    BRL = "BRL"  # Brasil · BRAt
    COP = "COP"  # Colombia · COLt
    PEN = "PEN"  # Perú · PERt
    MXN = "MXN"  # México · MEXt
    CLP = "CLP"  # Chile · CHLt
    BOB = "BOB"  # Bolivia · BOLt


MONEDAS_DOLAR = {Moneda.USD, Moneda.USDC}
MONEDAS_LOCALES = set(Moneda) - MONEDAS_DOLAR


def cuenta_operativa(moneda: Moneda | str) -> str:
    """Cuenta desde la que se opera en cada moneda: `cuenta_usd`, `cuenta_usdc`, `cuenta_ars`…

    Convención única para agentes, simulador y MCP de Belo (en Belo, USDC es una cuenta más).
    """
    return f"cuenta_{Moneda(moneda).value.lower()}"


class Agente(StrEnum):
    INGRESOS = "ingresos"
    PAGOS = "pagos"
    REPARTO = "reparto"  # reparte el sobrante del mes entre ahorro y liquidez (lo aprueba la persona)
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
    # Belo ejecuta en dos pasos y la persona aprueba en Belo: mientras tanto, la operación espera.
    ESPERANDO_CONFIRMACION = "esperando_confirmacion"  # se confirmó en Belo; falta que la persona apruebe allí
    ESPERANDO_PERSONA = "esperando_persona"  # el MCP no mueve plata a alcancías: la persona la tiene que mover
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
        EstadoOperacion.ESPERANDO_CONFIRMACION,  # Belo pidió la aprobación de la persona
        EstadoOperacion.ESPERANDO_PERSONA,  # instrucción para mover dinero a una alcancía
        EstadoOperacion.EJECUTADA,
        EstadoOperacion.FALLIDA,
        EstadoOperacion.DESCONOCIDA,  # Belo no respondió al confirmar
    },
    # Las resuelve el verificador al leer Belo: completada → ejecutada; rechazada o vencida → fallida.
    EstadoOperacion.ESPERANDO_CONFIRMACION: {EstadoOperacion.EJECUTADA, EstadoOperacion.FALLIDA},
    EstadoOperacion.ESPERANDO_PERSONA: {EstadoOperacion.EJECUTADA, EstadoOperacion.FALLIDA},
    # Timeout al confirmar: si Belo dice que espera la aprobación de la persona, se vuelve a esperar.
    EstadoOperacion.DESCONOCIDA: {
        EstadoOperacion.ESPERANDO_CONFIRMACION,
        EstadoOperacion.EJECUTADA,
        EstadoOperacion.FALLIDA,
    },
}

ESTADOS_FINALES = {
    EstadoOperacion.BLOQUEADA,
    EstadoOperacion.RECHAZADA,
    EstadoOperacion.EJECUTADA,
    EstadoOperacion.FALLIDA,
}


def transicion_valida(desde: EstadoOperacion, hacia: EstadoOperacion) -> bool:
    return hacia in TRANSICIONES_VALIDAS.get(desde, set())


# Tipos que se hacen UNA vez por ingreso: su clave sale del ingreso, no de un id aleatorio.
# Así, si dos corridas crean "los impuestos de este ingreso" a la vez, la base de datos
# rechaza la segunda (UNIQUE sobre clave_idempotencia) en un solo paso atómico.
TIPOS_POR_INGRESO = {"separar_impuestos", "ahorro_rendimiento", "conversion"}


def clave_de_intencion(tipo: str, op_id: str, ingreso_id: str | None = None, destino: str | None = None) -> str:
    """Clave que identifica "la misma intención".

    - Conversión de un ingreso: <tipo>_<ingreso_id> (una por ingreso).
    - Obligaciones y bolsillos de un ingreso: <tipo>_<ingreso_id>_<alcancía> (una por apartado).
    - Todo lo demás (pagos, congelar tarjeta): <tipo>_<id> (una por propuesta).
    """
    tipo = getattr(tipo, "value", tipo)
    if tipo in TIPOS_POR_INGRESO and ingreso_id:
        if tipo in ("ahorro_rendimiento", "separar_impuestos") and destino:
            return f"{tipo}_{ingreso_id}_{destino}"
        return f"{tipo}_{ingreso_id}"
    return f"{tipo}_{op_id}"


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
    ingreso_id: str | None = None  # impuestos y ahorro: de qué ingreso registrado salen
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
    def _monto_valido(cls, valor: Decimal) -> Decimal:
        return validar_monto(valor)

    def model_post_init(self, _contexto) -> None:
        # La clave se genera UNA sola vez, al crear la propuesta.
        if not self.clave_idempotencia:
            self.clave_idempotencia = clave_de_intencion(
                self.tipo, self.id, self.ingreso_id, self.destino)

    def payload(self) -> dict:
        """Campos que definen la operación (para el hash de idempotencia)."""
        return {
            "tipo": self.tipo.value,
            # "200" y "200.00" = mismo hash
            "monto": str(normalizar_monto(self.monto)),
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

    @field_validator("monto")
    @classmethod
    def _monto_valido(cls, valor: Decimal) -> Decimal:
        return validar_monto(valor)


# Campos del mandato que ya no existen. Las reglas guardadas antes los traen: se descartan al cargar.
# - destino_ahorro: antes de las alcancías (era rendimiento_usdc).
# - ahorro_minimo / ahorro_maximo / porcentaje_ahorro: antes del reparto del sobrante. El ahorro
#   ya no es un porcentaje del cobro: lo propone el agente de reparto y lo aprueba la persona.
CAMPOS_OBSOLETOS_INGRESOS = frozenset({"destino_ahorro", "ahorro_minimo", "ahorro_maximo", "porcentaje_ahorro"})


MAX_BOLSILLOS = 6


def _slug(texto: str) -> str:
    """'Viaje a Cartagena' → 'viaje-a-cartagena' (id estable de un bolsillo)."""
    import unicodedata
    plano = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return "-".join("".join(c if c.isalnum() else " " for c in plano.lower()).split())[:40] or "bolsillo"


class Bolsillo(BaseModel):
    """Una meta de la persona ("Viaje a Cartagena", "Invertir", "Fondo de emergencia"), ligada a una
    alcancía de Belo. En cada cobro, el agente de reparto recomienda cuánto poner en cada bolsillo
    con lo que sobra después de los gastos fijos; la persona decide."""

    id: str = Field(default="", max_length=40)
    nombre: str = Field(min_length=1, max_length=40)
    alcancia: str = Field(min_length=1, max_length=64)   # id de la alcancía de Belo
    meta_monto: Decimal | None = Field(default=None, gt=0)
    meta_moneda: Moneda | None = None                     # None: la moneda de la alcancía
    meta_fecha: date | None = None
    importancia: Literal["alta", "media", "baja"] = "media"

    @field_validator("nombre", "alcancia")
    @classmethod
    def _sin_espacios(cls, valor: str) -> str:
        valor = " ".join(valor.split())
        if not valor:
            raise ValueError("No puede quedar vacío")
        return valor

    @field_validator("meta_monto")
    @classmethod
    def _meta_valida(cls, valor: Decimal | None) -> Decimal | None:
        return validar_monto(valor) if valor is not None else None

    @model_validator(mode="after")
    def _con_id(self):
        if not self.id:
            self.id = _slug(self.nombre)
        return self


MAX_OBLIGACIONES = 4


class Obligacion(BaseModel):
    """Un apartado obligatorio: un porcentaje exacto de cada cobro que va a una alcancía de Belo
    (impuestos, la cuota de un crédito…). Se aparta antes que todo y la IA nunca decide este número.
    Solo existe si la persona lo agrega: quien no paga impuestos aparte, no tiene ninguno."""

    id: str = Field(default="", max_length=40)
    nombre: str = Field(min_length=1, max_length=40)
    porcentaje: Decimal = Field(gt=0, le=100)
    alcancia: str = Field(min_length=1, max_length=64)   # id de la alcancía de Belo

    @field_validator("nombre", "alcancia")
    @classmethod
    def _sin_espacios(cls, valor: str) -> str:
        valor = " ".join(valor.split())
        if not valor:
            raise ValueError("No puede quedar vacío")
        return valor

    @model_validator(mode="after")
    def _con_id(self):
        if not self.id:
            self.id = _slug(self.nombre)
        return self


def _numerar_ids(apartados) -> None:
    """Ids únicos dentro de una lista (dos con el mismo nombre se numeran)."""
    vistos: set[str] = set()
    for x in apartados:
        base, n = x.id, 2
        while x.id in vistos:
            x.id, n = f"{base}-{n}", n + 1
        vistos.add(x.id)


class ReglasIngresos(BaseModel):
    """Los apartados de cada cobro. Los decide la persona; nada viene fijo.

    - Obligaciones (impuestos, una cuota…): porcentaje exacto, se apartan primero, siempre.
    - Bolsillos (un viaje, invertir…): sin porcentaje. Después de las obligaciones y los gastos
      fijos, el agente de reparto recomienda cuánto de lo que sobra va a cada uno (mirando metas,
      importancia y cómo viene el mes) y la persona lo aprueba, lo ajusta o lo rechaza.

    Cada apartado va a su propia alcancía de Belo. La plata la mueve la persona: el MCP no puede.
    """

    obligaciones: list[Obligacion] = Field(default_factory=list, max_length=MAX_OBLIGACIONES)
    bolsillos: list[Bolsillo] = Field(default_factory=list, max_length=MAX_BOLSILLOS)

    @model_validator(mode="before")
    @classmethod
    def _formato_anterior(cls, datos):
        """Reglas guardadas antes (nadie pierde lo que configuró):
        - ``porcentaje_impuestos`` + ``alcancia_impuestos`` pasan a una obligación "Impuestos";
        - la vieja ``alcancia_ahorro`` pasa a un bolsillo "Ahorro";
        - se descartan campos que ya no existen."""
        if not isinstance(datos, dict):
            return datos
        datos = {k: v for k, v in datos.items() if k not in CAMPOS_OBSOLETOS_INGRESOS}
        tenia_impuestos = "porcentaje_impuestos" in datos or "alcancia_impuestos" in datos
        porcentaje = datos.pop("porcentaje_impuestos", 20)
        alcancia = datos.pop("alcancia_impuestos", "1")
        if "obligaciones" not in datos and tenia_impuestos:
            try:
                numero = Decimal(str(porcentaje))
            except ArithmeticError:
                raise ValueError("El porcentaje de impuestos no es un número") from None
            if not Decimal(0) <= numero <= Decimal(100):
                raise ValueError("El porcentaje de impuestos va de 0 a 100")
            datos["obligaciones"] = [{"id": "impuestos", "nombre": "Impuestos", "porcentaje": numero,
                                      "alcancia": alcancia}] if numero > 0 else []
        vieja = datos.pop("alcancia_ahorro", None)
        if "bolsillos" not in datos and vieja:
            datos["bolsillos"] = [{"id": "ahorro", "nombre": "Ahorro", "alcancia": vieja}]
        return datos

    # ---- lecturas que usa el núcleo

    @property
    def porcentaje_impuestos(self) -> Decimal:
        """Suma de los porcentajes de todas las obligaciones (lo que se aparta primero de cada cobro)."""
        return sum((o.porcentaje for o in self.obligaciones), Decimal(0))

    @property
    def alcancia_impuestos(self) -> str | None:
        """OBSOLETO: la alcancía de la primera obligación."""
        return self.obligaciones[0].alcancia if self.obligaciones else None

    def apartado_obligatorio(self, monto: Decimal) -> Decimal:
        """Lo que las obligaciones apartan de un cobro: cada una redondeada como su operación."""
        return sum((calcular_porcentaje(monto, o.porcentaje) for o in self.obligaciones), Decimal(0))

    def obligacion_de_alcancia(self, alcancia: str) -> "Obligacion | None":
        return next((o for o in self.obligaciones if o.alcancia == alcancia), None)

    @property
    def alcancia_ahorro(self) -> str | None:
        """OBSOLETO: la alcancía del primer bolsillo, para el código que todavía la lee."""
        return self.bolsillos[0].alcancia if self.bolsillos else None

    @property
    def destino_ahorro(self) -> str | None:
        """OBSOLETO (alias de ``alcancia_ahorro``)."""
        return self.alcancia_ahorro

    def bolsillo_de_alcancia(self, alcancia: str) -> "Bolsillo | None":
        return next((b for b in self.bolsillos if b.alcancia == alcancia), None)

    @model_validator(mode="after")
    def _alcancias_distintas(self):
        alcancias = [o.alcancia for o in self.obligaciones] + [b.alcancia for b in self.bolsillos]
        if len(alcancias) != len(set(alcancias)):
            raise ValueError("Cada apartado va a su propia alcancía: no se puede repetir una")
        if self.porcentaje_impuestos > 100:
            raise ValueError("Entre todas las obligaciones no pueden pasar el 100% de un cobro")
        _numerar_ids(self.obligaciones)
        _numerar_ids(self.bolsillos)
        return self


def reglas_ingresos_de_la_demo() -> "ReglasIngresos":
    """Los apartados con los que arranca la demo del simulador (sus alcancías 1 y 2)."""
    return ReglasIngresos(
        obligaciones=[Obligacion(id="impuestos", nombre="Impuestos", porcentaje=Decimal(20), alcancia="1")],
        bolsillos=[Bolsillo(id="ahorro", nombre="Ahorro", alcancia="2")],
    )


class TipoDestino(StrEnum):
    """A qué se puede transferir en Belo (los mismos que ``belo.cliente.TIPOS_DE_DESTINO``)."""

    ALIAS = "ALIAS"
    CBU = "CBU"
    CVU = "CVU"
    BELOTAG = "BELOTAG"
    EMAIL = "EMAIL"


class DestinoPago(BaseModel):
    """A dónde se transfiere un gasto fijo en Belo. Lo elige la persona (desde sus contactos)."""

    direccion: str = Field(min_length=1, max_length=100)
    tipo: TipoDestino

    @field_validator("direccion")
    @classmethod
    def _sin_espacios(cls, valor: str) -> str:
        valor = valor.strip()
        if not valor:
            raise ValueError("La dirección del destino no puede estar vacía")
        return valor


class GastoFijo(BaseModel):
    """Un pago mensual que la persona autoriza al agente (CONTRATOS §9)."""

    comercio: str
    monto: Decimal = Field(gt=0)
    moneda: Moneda
    # 1 = lo primero si no alcanza (lo usa el planificador)
    prioridad: int = Field(default=3, ge=1, le=5)
    # Sin destino, el agente de pagos no lo propone y el ejecutor no lo paga (avisan).
    destino: DestinoPago | None = None

    @field_validator("monto")
    @classmethod
    def _monto_valido(cls, valor: Decimal) -> Decimal:
        return validar_monto(valor)


def _gastos_fijos_demo() -> list[GastoFijo]:
    """Los de la demo, con destinos ficticios (datos 100% inventados)."""

    def destino(direccion: str, tipo: TipoDestino) -> DestinoPago:
        return DestinoPago(direccion=direccion, tipo=tipo)

    return [
        GastoFijo(comercio="alquiler", monto=Decimal(350000), moneda=Moneda.ARS, prioridad=1,
                  destino=destino("depto.palermo.alquiler", TipoDestino.ALIAS)),
        GastoFijo(comercio="internet", monto=Decimal(25000), moneda=Moneda.ARS, prioridad=1,
                  destino=destino("fibra.hogar.internet", TipoDestino.ALIAS)),
        GastoFijo(comercio="streaming_plus", monto=Decimal("9.99"), moneda=Moneda.USD, prioridad=4,
                  destino=destino("cobros@streamingplus.example", TipoDestino.EMAIL)),
        GastoFijo(comercio="adobe", monto=Decimal("22.99"), moneda=Moneda.USD, prioridad=2,
                  destino=destino("facturacion@adobe.example", TipoDestino.EMAIL)),
        GastoFijo(comercio="gimnasio", monto=Decimal(30000), moneda=Moneda.ARS, prioridad=5,
                  destino=destino("gimnasio.barrio.cuota", TipoDestino.ALIAS)),
    ]


class ReglasPagos(BaseModel):
    limite_sin_aprobacion: MontoConMoneda = Field(
        default_factory=lambda: MontoConMoneda(
            monto=Decimal("50.00"), moneda=Moneda.USD)
    )
    presupuesto_mensual: MontoConMoneda = Field(
        default_factory=lambda: MontoConMoneda(
            monto=Decimal("800.00"), moneda=Moneda.USD)
    )
    comercios_permitidos: list[str] = Field(
        default_factory=lambda: ["alquiler", "internet",
                                 "streaming_plus", "adobe", "gimnasio"]
    )
    gastos_fijos: list[GastoFijo] = Field(default_factory=_gastos_fijos_demo)

    @model_validator(mode="after")
    def _gastos_de_comercios_permitidos(self):
        comercios = [g.comercio for g in self.gastos_fijos]
        fuera = sorted(set(comercios) - set(self.comercios_permitidos))
        if fuera:
            raise ValueError(
                f"Gastos fijos de comercios no permitidos: {fuera}")
        if len(comercios) != len(set(comercios)):
            raise ValueError("Cada comercio puede tener un solo gasto fijo")
        return self

    def gasto_fijo(self, comercio: str) -> GastoFijo | None:
        return next((g for g in self.gastos_fijos if g.comercio == comercio), None)


class ReglasRiesgo(BaseModel):
    multiplicador_cobro_anomalo: Decimal = Field(default=Decimal(2), gt=1)
    accion: str = "congelar_y_avisar"


class ReglasSeguridad(BaseModel):
    """Límites que el agente no puede cruzar solo, decida lo que decida el plan.

    - saldo_minimo: colchón por moneda. Nada automático deja una cuenta de esa moneda debajo.
    - tope_diario_automatico: anti-drenaje. Suma de PAGOS a terceros aprobados
      automáticamente en el día (hora de Argentina). Los movimientos entre cuentas propias no cuentan.
    No aplican a congelar_tarjeta (protege, no mueve dinero).
    """

    saldo_minimo: list[MontoConMoneda] = Field(
        default_factory=lambda: [MontoConMoneda(
            monto=Decimal(100), moneda=Moneda.USD)]
    )
    tope_diario_automatico: MontoConMoneda = Field(
        default_factory=lambda: MontoConMoneda(
            monto=Decimal(300), moneda=Moneda.USD)
    )

    @model_validator(mode="after")
    def _un_colchon_por_moneda(self):
        monedas = [m.moneda for m in self.saldo_minimo]
        if len(monedas) != len(set(monedas)):
            raise ValueError("Un solo saldo mínimo por moneda")
        return self

    def colchon(self, moneda: Moneda) -> Decimal | None:
        return next((m.monto for m in self.saldo_minimo if m.moneda == moneda), None)


class Reglas(BaseModel):
    """Las reglas que define la persona (CONTRATOS §5). Los valores por defecto son los de la demo."""

    moneda_local: Moneda = Moneda.ARS
    ingresos: ReglasIngresos = Field(default_factory=ReglasIngresos)
    pagos: ReglasPagos = Field(default_factory=ReglasPagos)
    riesgo: ReglasRiesgo = Field(default_factory=ReglasRiesgo)
    seguridad: ReglasSeguridad = Field(default_factory=ReglasSeguridad)

    @model_validator(mode="after")
    def _monedas_coherentes(self):
        """Un mandato maneja dos monedas: dólares (USD/USDC) y SU moneda local.

        Así el motor siempre tiene la cotización que necesita (USD → moneda local) y
        nunca mezcla, por ejemplo, gastos en pesos argentinos con un mandato en Colombia.
        """
        if self.moneda_local not in MONEDAS_LOCALES:
            raise ValueError(
                f"La moneda local debe ser una de: {sorted(MONEDAS_LOCALES)}")
        permitidas = MONEDAS_DOLAR | {self.moneda_local}
        usadas = {
            "gastos fijos": {g.moneda for g in self.pagos.gastos_fijos},
            "límite sin aprobación": {self.pagos.limite_sin_aprobacion.moneda},
            "presupuesto mensual": {self.pagos.presupuesto_mensual.moneda},
            "colchón": {m.moneda for m in self.seguridad.saldo_minimo},
            "tope diario": {self.seguridad.tope_diario_automatico.moneda},
        }
        for donde, monedas in usadas.items():
            ajenas = sorted(monedas - permitidas)
            if ajenas:
                raise ValueError(
                    f"{donde}: {ajenas} no es USD ni tu moneda local ({self.moneda_local})")
        return self


# ---------------------------------------------------------------- ingresos


class Ingreso(BaseModel):
    """Un ingreso registrado por el NÚCLEO cuando llega el evento.

    Impuestos y ahorro se calculan sobre este registro (por su id), nunca sobre
    un monto que envíe el agente.
    """

    id: str = Field(default_factory=lambda: str(uuid4()))
    monto: Decimal = Field(gt=0)
    moneda: Moneda
    cliente: str
    descripcion: str = ""  # dato externo: nunca se usa en cálculos
    referencia_externa: str | None = None  # id de la transacción en Belo: un depósito = un ingreso
    creado_en: datetime = Field(default_factory=ahora)

    @field_validator("monto")
    @classmethod
    def _monto_valido(cls, valor: Decimal) -> Decimal:
        return validar_monto(valor)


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
