"""Genera el par de claves VAPID para las notificaciones al teléfono (Web Push).

Uso: python scripts/generar_vapid.py
Copie la línea VAPID_PRIVATE_KEY a la configuración del servidor (nunca al repositorio ni a un chat).
La clave pública se deriva sola y el servidor la entrega al teléfono.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from servicio.cafeteria.push import generar_claves  # noqa: E402

privada, publica = generar_claves()
print(f"VAPID_PRIVATE_KEY={privada}")
print(f"# clave pública (informativa): {publica}")
