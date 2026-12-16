"""Cambia el precio de un producto en la demo local y, opcionalmente, publica la carta pública (prueba manual de RF-010).

    python scripts/demo_cambiar_precio.py espresso 2500            # solo cambia el precio operativo (caja/cocina)
    python scripts/demo_cambiar_precio.py espresso 2500 --publicar # además publica la revisión que ve la landing

No hay pantalla para esto todavía: es el rol de gerencia (usuario `carta-demo`). Solo funciona contra la demo local.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import demo_local  # noqa: E402
from servicio import entorno  # noqa: E402
from servicio.cafeteria.operacion import Nucleo  # noqa: E402
from servicio.core.permisos import cargar_actor  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("producto")
    ap.add_argument("precio", type=int)
    ap.add_argument("--publicar", action="store_true")
    args = ap.parse_args()
    entorno.cargar(solo=("DEMO_PG",))
    base = os.environ["DEMO_PG"].rsplit("/", 1)[0] + "/" + demo_local.BASE
    carta = {c[0]: c for c in demo_local.CARTA}
    if args.producto not in carta:
        raise SystemExit(f"producto desconocido; usa uno de: {', '.join(carta)}")
    _, nombre, _, estacion, receta = carta[args.producto]
    with psycopg.connect(base, autocommit=True) as c:
        gerente = c.execute("SELECT id FROM usuarios WHERE empresa_id = %s AND nombre = 'carta-demo'", (demo_local.EMP,)).fetchone()
        actor, n = cargar_actor(c, gerente[0]), Nucleo(c)
        v = n.publicar_producto(actor, demo_local.EMP, args.producto, nombre, args.precio, estacion, receta, ["CENTRO"])
        print(f"{nombre}: precio operativo ${args.precio} (versión {v['version']}). Caja y cocina ya lo usan; la landing todavía NO.")
        if args.publicar:
            r = n.publicar_catalogo_publico(actor, demo_local.EMP, "CENTRO", "cambio de precio manual")
            print(f"Carta pública publicada: revisión {r['revision']}. La landing la muestra en su próximo refresco (hasta 30 s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
