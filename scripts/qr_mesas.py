"""Emite (o rota) los QR de mesa de la demo local y genera la hoja imprimible con QR + PIN (ADR-0020).

    python scripts/qr_mesas.py            # todas las mesas del local CENTRO
    python scripts/qr_mesas.py M2 M4      # solo esas

Cada ejecución ROTA el QR y el PIN de las mesas pedidas (los anteriores dejan de valer). La hoja queda en `docs/qr-mesas-demo.html`
(ignorada por git: contiene tokens y PIN válidos). Se ve en http://127.0.0.1:8090/qr-mesas-demo.html.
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
        tarjetas.append(f'<article><h2>{html.escape(q["nombre"])}</h2><p class="pide">Escanea para pedir desde tu mesa</p>'
                        f'<div class="qr">{svg}</div><p class="pin">PIN de la mesa <b>{q["pin"]}</b></p>'
                        f'<p class="u"><a href="{html.escape(url)}" target="_blank" rel="noopener">Abrir en este equipo</a></p></article>')
    return ("<!DOCTYPE html><html lang='es-CL'><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
            "<title>QR de mesas · demo</title><style>"
            "body{font:17px/1.5 system-ui;background:#f8f4eb;color:#362114;margin:0;padding:20px}h1{font-size:24px;margin:0 0 6px}"
            ".ayuda{background:#fffdf7;border:1px solid #dfd8ca;border-radius:8px;padding:12px 16px;margin:12px 0 20px;max-width:46rem}"
            ".ayuda ol{margin:6px 0 0;padding-left:1.2rem}"
            ".g{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:16px}"
            "article{background:#fffdf7;border:1px solid #dfd8ca;border-radius:8px;padding:16px;text-align:center;break-inside:avoid}"
            "h2{margin:0;font-size:26px}.pide{margin:2px 0 8px;color:#746557;font-size:14px}.qr svg{width:210px;height:210px}"
            ".pin{font-size:20px;margin:8px 0 4px}.pin b{font-size:30px;letter-spacing:.25em;margin-left:.3em}.u{font-size:13px;margin:0}"
            "@media print{body{background:#fff}.ayuda,.u{display:none}article{border:2px solid #000}}</style>"
            "<h1>QR y PIN de cada mesa</h1>"
            "<div class='ayuda'><b>Cómo se usa (demo)</b><ol>"
            "<li>Escanea el QR de una mesa con la cámara del celular (debe estar en la misma WiFi que este PC).</li>"
            "<li>Elige productos, escribe tu nombre y el <b>PIN de esa mesa</b>, y envía el pedido.</li>"
            "<li>En el local, el QR y el PIN se imprimen y se dejan en la mesa. Esta hoja se puede imprimir tal cual.</li>"
            "<li>Si emites otra vez los QR, los de esta hoja dejan de funcionar.</li></ol></div>"
            f"<div class='g'>{''.join(tarjetas)}</div></html>")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("mesas", nargs="*")
    ap.add_argument("--landing", default="http://127.0.0.1:8080")
    args = ap.parse_args()
    qrs = emitir_mesas(args.mesas or None)
    destino = Path(__file__).resolve().parents[1] / "docs" / "qr-mesas-demo.html"
    destino.write_text(hoja(qrs, args.landing), encoding="utf-8")
    for q in qrs:
        print(f"{q['nombre']}: PIN {q['pin']}  ->  {url_qr(q['token'], args.landing)}")
    print(f"\nHoja imprimible: {destino}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
