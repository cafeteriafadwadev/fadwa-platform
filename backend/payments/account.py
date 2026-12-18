"""Cuenta con núcleo transaccional (RF-003, SDD-19 CA-19.03, SDD-06 CP-06.01).

Dos terminales modifican la misma cuenta: solo pasan transiciones compatibles,
la versión impide pisarse y el saldo se reproduce desde los eventos. En memoria,
sin cobro real. No cubre salida de inventario por unidad (RF-012).
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field

ABIERTA, LIQUIDADA, ANULADA = "ABIERTA", "LIQUIDADA", "ANULADA"


class VersionConflict(RuntimeError):
    pass


class IncompatibleTransition(RuntimeError):
    pass


class KeyConflict(RuntimeError):
    """Misma clave de idempotencia con contenido distinto."""


@dataclass
class Account:
    id: str
    tenant: str
    total: int
    version: int = 0
    state: str = ABIERTA
    events: list[tuple] = field(default_factory=list)  # ("pago", monto) | ("anulacion",)

    def replay(self) -> tuple[int, str]:
        """Saldo y estado reproducidos solo desde los eventos."""
        paid, state = 0, ABIERTA
        for ev in self.events:
            if ev[0] == "pago":
                paid += ev[1]
                state = LIQUIDADA if paid >= self.total else ABIERTA
            elif ev[0] == "anulacion":
                state = ANULADA
        return self.total - paid, state

    @property
    def balance(self) -> int:
        return self.replay()[0]


class AccountStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._accounts: dict[str, Account] = {}
        self._keys: dict[tuple[str, str], tuple] = {}

    def open(self, tenant: str, acc_id: str, total: int) -> Account:
        with self._lock:
            acc = Account(acc_id, tenant, total)
            self._accounts[acc_id] = acc
            return acc

    def get(self, tenant: str, acc_id: str) -> Account:
        acc = self._accounts.get(acc_id)
        if acc is None or acc.tenant != tenant:
            raise KeyError(acc_id)
        return acc

    def apply(self, tenant: str, acc_id: str, expected_version: int, command: tuple, key: str) -> Account:
        """Aplica un comando de forma atómica. command = ("pago", monto) | ("anulacion",)."""
        with self._lock:
            acc = self.get(tenant, acc_id)
            k = (acc_id, key)
            if k in self._keys:
                if self._keys[k] != command:
                    raise KeyConflict("Clave reutilizada con otro contenido")
                return acc  # repetición exacta: sin segundo efecto
            if acc.version != expected_version:
                raise VersionConflict(f"version {acc.version} != {expected_version}")
            state = acc.replay()[1]
            if command[0] == "pago":
                if state != ABIERTA or command[1] <= 0 or command[1] > acc.balance:
                    raise IncompatibleTransition(f"pago {command[1]} no compatible con {state}/{acc.balance}")
            elif command[0] == "anulacion":
                if state != ABIERTA or acc.events:
                    raise IncompatibleTransition("solo se anula una cuenta abierta sin pagos")
            else:
                raise IncompatibleTransition(f"comando {command[0]}")
            acc.events.append(command)
            acc.version += 1
            acc.state = acc.replay()[1]
            self._keys[k] = command
            return acc
