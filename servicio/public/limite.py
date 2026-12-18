"""Control de tasa directo por IP y monitoreo de abuso para /api/v1/public (ADR-0020).

Defensa propia de platform independiente del borde de la landing:
- Limita ráfagas de lectura (catálogo/disponibilidad/estado) y de envío de pedidos por IP.
- Registra eventos de abuso de QR/tasa (qr_invalido, pin_incorrecto, mesa_bloqueada,
  mesa_ocupada, qr_cerrado, limite_tasa) sin exponer nunca tokens, PINs ni secretos.
- Emite alerta estructurada (`alerta_abuso_publico`, nivel ERROR) cuando una IP supera
  el umbral configurado dentro de la ventana deslizante.
"""
from __future__ import annotations

import logging
import math
import threading
import time
from collections import defaultdict, deque

from .. import observabilidad

DEFAULT_ORDERS_RATE_MAX = 60
DEFAULT_READ_RATE_MAX = 180
DEFAULT_ABUSE_ALERT_UMBRAL = 10
DEFAULT_ABUSE_ALERT_VENTANA_S = 300.0

_PESO_EVENTO = {
    "mesa_bloqueada": 3,
    "limite_tasa": 3,
    "qr_invalido": 1,
    "pin_incorrecto": 1,
    "mesa_ocupada": 1,
    "qr_cerrado": 1,
}


class VentanaTasa:
    """Ventana deslizante en memoria por clave (IP), segura entre hilos y acotada en memoria."""

    def __init__(self, maximo: int, segundos: float = 60.0, reloj=time.monotonic) -> None:
        self.maximo = maximo
        self.segundos = float(segundos)
        self.reloj = reloj
        self._eventos: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def permitir(self, clave: str) -> tuple[bool, int]:
        if self.maximo <= 0:
            return True, 0
        ahora = self.reloj()
        with self._lock:
            cola = self._eventos[clave]
            while cola and ahora - cola[0] >= self.segundos:
                cola.popleft()
            if len(cola) >= self.maximo:
                restante = max(1, math.ceil(self.segundos - (ahora - cola[0])))
                return False, restante
            cola.append(ahora)
            if len(self._eventos) > 10000:
                inactivas = [k for k, v in self._eventos.items() if not v or ahora - v[-1] >= self.segundos]
                for k in inactivas:
                    del self._eventos[k]
            return True, 0


class LimitadorPublico:
    """Presupuestos separados de lectura y escritura para la API pública."""

    def __init__(
        self,
        max_pedidos_min: int = DEFAULT_ORDERS_RATE_MAX,
        max_lecturas_min: int = DEFAULT_READ_RATE_MAX,
        ventana_s: float = 60.0,
        reloj=time.monotonic,
    ) -> None:
        self.pedidos = VentanaTasa(max_pedidos_min, ventana_s, reloj=reloj)
        self.lecturas = VentanaTasa(max_lecturas_min, ventana_s, reloj=reloj)

    def permitir_pedido(self, ip: str) -> tuple[bool, int]:
        return self.pedidos.permitir(ip)

    def permitir_lectura(self, ip: str) -> tuple[bool, int]:
        return self.lecturas.permitir(ip)


class MonitorAbusoPublico:
    """Registra rechazos de QR/tasa por IP y emite una alerta al cruzar el umbral."""

    def __init__(
        self,
        umbral: int = DEFAULT_ABUSE_ALERT_UMBRAL,
        ventana_s: float = DEFAULT_ABUSE_ALERT_VENTANA_S,
        reloj=time.monotonic,
    ) -> None:
        self.umbral = max(1, int(umbral))
        self.ventana_s = float(ventana_s)
        self.reloj = reloj
        self._marcas: dict[str, list[float]] = {}
        self._alertado_hasta: dict[str, float] = {}
        self._totales: dict[str, int] = defaultdict(int)
        self._lock = threading.Lock()

    def registrar(self, ip: str, codigo: str, sucursal: str = "-", ruta: str = "/api/v1/public/orders") -> dict:
        ahora = self.reloj()
        peso = _PESO_EVENTO.get(codigo, 1)
        observabilidad.evento_seguridad(
            "abuso_publico",
            nivel=logging.WARNING,
            ip=ip,
            codigo=codigo,
            sucursal=sucursal,
            ruta=ruta[:120],
        )
        alertado = False
        with self._lock:
            self._totales[codigo] += 1
            if len(self._marcas) > 4096:
                self._marcas = {
                    k: [t for t in v if ahora - t < self.ventana_s]
                    for k, v in self._marcas.items()
                }
                self._marcas = {k: v for k, v in self._marcas.items() if v}
                self._alertado_hasta = {k: t for k, t in self._alertado_hasta.items() if t > ahora}
            marcas = [t for t in self._marcas.get(ip, []) if ahora - t < self.ventana_s]
            marcas.extend([ahora] * peso)
            self._marcas[ip] = marcas
            puntaje = len(marcas)
            if puntaje >= self.umbral and self._alertado_hasta.get(ip, 0.0) <= ahora:
                self._alertado_hasta[ip] = ahora + self.ventana_s
                alertado = True
        if alertado:
            observabilidad.evento_seguridad(
                "alerta_abuso_publico",
                nivel=logging.ERROR,
                ip=ip,
                codigo=codigo,
                sucursal=sucursal,
                ruta=ruta[:120],
                puntaje=puntaje,
                umbral=self.umbral,
                ventana_s=int(self.ventana_s),
            )
        return {"ip": ip, "codigo": codigo, "puntaje": puntaje, "alertado": alertado}

    def resumen(self) -> dict[str, int]:
        with self._lock:
            return dict(self._totales)
