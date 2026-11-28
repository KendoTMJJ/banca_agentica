from typing import Protocol


class ErrorBeloNoDisponible(Exception):
    """Timeout o caída: NO significa que la operación falló (CONTRATOS §6)."""


class ClienteBelo(Protocol):
    def obtener_saldos(self) -> list[dict]: ...
    def mover_entre_cuentas(self, origen: str, destino: str, monto: str,
                            moneda: str, clave_idempotencia: str) -> dict: ...
    def simular_ingreso(self, cliente: str, monto: str, moneda: str,
                        descripcion: str = "") -> None: ...
    def reiniciar_demo(self) -> None: ...
