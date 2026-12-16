"""Emite (o rota) los QR de mesa de la demo local y genera la hoja imprimible con QR + PIN (ADR-0020).

    python scripts/qr_mesas.py            # todas las mesas del local CENTRO
    python scripts/qr_mesas.py M2 M4      # solo esas

Cada ejecución ROTA el QR y el PIN de las mesas pedidas (los anteriores dejan de valer). La hoja queda en la carpeta del
workspace como `qr-mesas-demo.html` (fuera de los repos; contiene tokens y PIN válidos, no se sube a git).
Solo contra la demo local. En producción emitir y rotar es una acción de administración o gerencia por la API.
"""
from __future__ import annotations

import argparse
import html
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
from servicio.public import mesa_qr  # noqa: E402
from servicio.totp_qr import uri_a_svg  # noqa: E402


def emitir_mesas(mesas: list[str] | None = None) -> list[dict]:
    entorno.cargar(solo=("DEMO_PG",))
    base = os.environ["DEMO_PG"].rsplit("/", 1)[0] + "/" + demo_local.BASE
    with psycopg.connect(base, autocommit=True) as c:
        gerente = c.execute("SELECT id FROM usuarios WHERE empresa_id = %s AND nombre = 'carta-demo'", (demo_local.EMP,)).fetchone()
        todas = [(i, n) for i, n in c.execute("SELECT id, nombre FROM mesas WHERE empresa_id = %s AND sucursal_id = 'CENTRO' ORDER BY id", (demo_local.EMP,))]
        elegidas = [(i, n) for i, n in todas if not mesas or i in mesas]
        if mesas and len(elegidas) != len(set(mesas)):
            raise SystemExit(f"mesa desconocida; las del local son: {', '.join(i for i, _ in todas)}")
        actor, nucleo = cargar_actor(c, gerente[0]), Nucleo(c)
        return [{**mesa_qr.emitir(nucleo, demo_local.QR_SECRET, actor, demo_local.EMP, "CENTRO", i), "nombre": n} for i, n in elegidas]


def url_qr(token: str, landing: str = "http://127.0.0.1:8080") -> str:
    return f"{landing}/carta.html?m={token}"


def hoja(qrs: list[dict], landing: str) -> str:
    tarjetas = []
    for q in qrs:
        url = url_qr(q["token"], landing)
        svg = uri_a_svg(url).decode("utf-8")
        tarjetas.append(f'<article><h2>{html.escape(q["nombre"])}</h2><div class="qr">{svg}</div>'
                        f'<p class="pin">PIN <b>{q["pin"]}</b></p><p class="u">{html.escape(url)}</p></article>')
    return ("<!DOCTYPE html><html lang='es-CL'><meta charset='utf-8'><title>QR de mesas · demo</title><style>"
            "body{font:16px system-ui;background:#f8f4eb;color:#362114;margin:20px}h1{font-size:22px}"
            ".g{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:16px}"
            "article{background:#fffdf7;border:1px solid #dfd8ca;border-radius:6px;padding:14px;text-align:center;break-inside:avoid}"
            "h2{margin:0 0 6px}.qr svg{width:200px;height:200px}.pin{font-size:22px;margin:6px 0}.pin b{letter-spacing:.2em}"
            ".u{font-size:10px;word-break:break-all;color:#746557}</style>"
            "<h1>QR de mesas · demo local (QR firmado + PIN de presencia)</h1>"
            "<p>En el local el QR se imprime en la mesa y el PIN va en la mesa (impreso o en un display). Cada vez que se emite, el QR y el PIN anteriores dejan de valer.</p>"
            f"<div class='g'>{''.join(tarjetas)}</div></html>")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("mesas", nargs="*")
    ap.add_argument("--landing", default="http://127.0.0.1:8080")
    args = ap.parse_args()
    qrs = emitir_mesas(args.mesas or None)
    destino = Path(__file__).resolve().parents[2] / "qr-mesas-demo.html"
    destino.write_text(hoja(qrs, args.landing), encoding="utf-8")
    for q in qrs:
        print(f"{q['nombre']}: PIN {q['pin']}  ->  {url_qr(q['token'], args.landing)}")
    print(f"\nHoja imprimible: {destino}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
