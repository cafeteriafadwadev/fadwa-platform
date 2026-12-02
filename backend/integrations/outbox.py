"""Intercambio confiable: transacción local con outbox y reconciliación (RF-004).

SDD-19 CA-19.04, SDD-06 CP-06.02. Un fallo antes de confirmar no deja efecto
parcial; uno después de confirmar y antes de publicar se recupera sin duplicar;
uno tras la respuesta externa y antes de persistirla se reconcilia sin repetir el
efecto. Todo en memoria; el proveedor es un simulador, no una integración real.
"""
from __future__ import annotations

import copy
from contextlib import contextmanager


class Store:
    """Tablas y outbox que se confirman juntas o no se confirman."""

    def __init__(self) -> None:
        self.tables: dict[str, dict] = {}
        self.outbox: list[dict] = []
        self._seq = 0

    @contextmanager
    def transaction(self):
        snap = (copy.deepcopy(self.tables), list(self.outbox), self._seq)
        tx = Tx(self)
        try:
            yield tx
        except BaseException:
            self.tables, self.outbox, self._seq = snap
            raise


class Tx:
    def __init__(self, store: Store) -> None:
        self.s = store

    def put(self, table: str, key: str, value) -> None:
        self.s.tables.setdefault(table, {})[key] = value

    def emit(self, topic: str, payload: dict) -> str:
        self.s._seq += 1
        ev = {"id": f"ev-{self.s._seq}", "topic": topic, "payload": payload, "published": False}
        self.s.outbox.append(ev)
        return ev["id"]


class Consumer:
    """Aplica cada evento una sola vez, aunque se publique varias."""

    def __init__(self) -> None:
        self.seen: set[str] = set()
        self.applied: list[dict] = []

    def handle(self, ev: dict) -> bool:
        if ev["id"] in self.seen:
            return False
        self.seen.add(ev["id"])
        self.applied.append(ev["payload"])
        return True


def publish_pending(store: Store, consumer: Consumer, fail_after: int | None = None) -> int:
    """Publica los eventos pendientes; marca publicado solo tras entregar."""
    n = 0
    for ev in store.outbox:
        if ev["published"]:
            continue
        if fail_after is not None and n >= fail_after:
            raise ConnectionError("corte simulado antes de marcar publicado")
        consumer.handle(ev)
        ev["published"] = True
        n += 1
    return n


class Gateway:
    """Proveedor simulado e idempotente por clave: repetir la clave no repite el efecto."""

    def __init__(self) -> None:
        self._results: dict[str, dict] = {}
        self.effects = 0

    def charge(self, key: str, amount: int) -> dict:
        if key not in self._results:
            self.effects += 1
            self._results[key] = {"key": key, "amount": amount, "status": "CONFIRMADO"}
        return self._results[key]

    def lookup(self, key: str) -> dict | None:
        return self._results.get(key)


def charge_with_recovery(store: Store, gw: Gateway, key: str, amount: int, crash_before_persist: bool = False):
    """Persiste la intención, llama al proveedor y persiste el resultado.

    Si se corta tras la respuesta y antes de persistirla, `recover` consulta al
    proveedor por la misma clave y vincula el resultado sin cobrar de nuevo.
    """
    with store.transaction() as tx:
        tx.put("intents", key, {"amount": amount, "status": "PENDIENTE"})
    res = gw.charge(key, amount)
    if crash_before_persist:
        raise ConnectionError("corte tras respuesta externa")
    _persist(store, key, amount, res)
    return res


def _persist(store: Store, key: str, amount: int, res: dict) -> None:
    with store.transaction() as tx:
        tx.put("intents", key, {"amount": amount, "status": res["status"]})
        tx.emit("pago.confirmado", {"key": key, "amount": amount})


def recover(store: Store, gw: Gateway) -> list[str]:
    done = []
    for key, intent in list(store.tables.get("intents", {}).items()):
        if intent["status"] != "PENDIENTE":
            continue
        res = gw.lookup(key)
        if res is not None:  # el proveedor ya respondió: vincular, no repetir
            _persist(store, key, intent["amount"], res)
            done.append(key)
    return done
