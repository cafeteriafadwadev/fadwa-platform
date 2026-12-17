"""E2E EN VIVO de la pantalla Carta y QR (RF-010, RF-050) contra la demo local, con Chrome VISIBLE.

    1) python scripts/demo_local.py      (con ORIGEN_LANDING=http://127.0.0.1:8080 para que el QR se dibuje)
    2) BACKEND_URL=http://127.0.0.1:8000 npm run dev -- -p 3002      (en frontend/)
    3) python scripts/e2e_carta.py [--front http://127.0.0.1:3002] [--rapido]

Entra como `gerente` (con su código TOTP) y como `cajera`. Cambia el precio del espresso y lo deja como estaba.
Verifica contra la pantalla y contra la base de la demo. Solo demo local con datos sintéticos.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import demo_local  # noqa: E402
from servicio import entorno, totp  # noqa: E402

pasos: list[dict] = []


def paso(nombre, ok, detalle=""):
    pasos.append({"paso": nombre, "ok": bool(ok), "detalle": detalle})
    print(("OK   " if ok else "FALLA"), nombre, detalle, flush=True)


def login(pagina, front, usuario, con_totp):
    pagina.goto(front + "/")
    pagina.fill("input[autocomplete=username]", usuario)
    pagina.fill("input[type=password]", demo_local.DEMO_CLAVE)
    pagina.click("button.primario")
    if con_totp:
        pagina.wait_for_selector("input[autocomplete=one-time-code]", timeout=10000)
        pagina.fill("input[autocomplete=one-time-code]", totp.codigo(demo_local.DEMO_TOTP))
        pagina.click("button.primario")
    pagina.wait_for_url(lambda u: u.rstrip("/") != front.rstrip("/"), timeout=15000)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--front", default="http://127.0.0.1:3002")
    ap.add_argument("--rapido", action="store_true")
    ap.add_argument("--capturas", default=str(ROOT / "evidence" / "capturas-carta"))
    args = ap.parse_args()
    from playwright.sync_api import sync_playwright

    entorno.cargar(solo=("DEMO_PG",))
    base_url = os.environ["DEMO_PG"].rsplit("/", 1)[0] + "/" + demo_local.BASE
    cap = Path(args.capturas)
    cap.mkdir(parents=True, exist_ok=True)

    def sql(consulta, params=()):
        with psycopg.connect(base_url) as c:
            return c.execute(consulta, params).fetchall()

    precio_inicial = sql("SELECT v.precio_clp FROM carta_sucursal c JOIN producto_versiones v ON v.empresa_id = c.empresa_id "
                         "AND v.producto_id = c.producto_id AND v.version = c.version WHERE c.sucursal_id = 'CENTRO' AND c.producto_id = 'espresso'")[0][0]
    nuevo = precio_inicial + 300
    rev_antes = sql("SELECT COALESCE(max(revision), 0) FROM catalogo_revisiones WHERE sucursal_id = 'CENTRO'")[0][0]

    with sync_playwright() as pw:
        nav = pw.chromium.launch(channel="chrome", headless=False, slow_mo=0 if args.rapido else 500, args=["--window-size=1280,950"])
        try:
            g = nav.new_context(viewport={"width": 1240, "height": 900}).new_page()
            errores = []
            g.on("pageerror", lambda e: errores.append(str(e)))
            g.on("dialog", lambda d: d.accept())  # confirmación al rotar un QR ya emitido
            login(g, args.front, "gerente", True)
            g.goto(args.front + "/carta")
            g.wait_for_selector("table.tabla", timeout=15000)
            paso("1. Gerente abre Carta y QR y ve la carta con los precios de caja y del público",
                 g.locator("table.tabla").first.locator("tbody tr").count() >= 1, f"{g.locator('table.tabla').first.locator('tbody tr').count()} productos")
            g.screenshot(path=str(cap / "1-carta.png"))

            fila = g.locator("table.tabla").first.locator("tbody tr", has_text="Espresso")
            campo = fila.locator("input")
            campo.fill("dos mil")
            paso("2. Un precio mal escrito se rechaza en pantalla y no se puede guardar",
                 fila.get_by_text("sin decimales").is_visible() and fila.get_by_role("button", name="Guardar").is_disabled())
            campo.fill(f"{nuevo:,}".replace(",", "."))
            fila.get_by_role("button", name="Guardar").click()
            g.wait_for_selector(".aviso.ok", timeout=10000)
            en_caja = sql("SELECT v.precio_clp FROM carta_sucursal c JOIN producto_versiones v ON v.empresa_id = c.empresa_id "
                          "AND v.producto_id = c.producto_id AND v.version = c.version WHERE c.sucursal_id = 'CENTRO' AND c.producto_id = 'espresso'")[0][0]
            publicado = sql("SELECT v.precio_clp FROM catalogo_revision_items i JOIN producto_versiones v ON v.empresa_id = i.empresa_id AND "
                            "v.producto_id = i.producto_id AND v.version = i.version WHERE i.sucursal_id = 'CENTRO' AND i.producto_id = 'espresso' "
                            "AND i.revision = (SELECT max(revision) FROM catalogo_revisiones WHERE sucursal_id = 'CENTRO')")[0][0]
            paso("3. Guardar el precio lo aplica en caja y NO en la carta pública hasta publicar",
                 en_caja == nuevo and publicado == precio_inicial and "con cambios" in g.inner_text("main"),
                 f"caja {en_caja}, público {publicado}")
            g.screenshot(path=str(cap / "2-precio-pendiente.png"))

            g.fill("input[placeholder^='Ej.']", "E2E carta")
            g.get_by_role("button", name="Publicar carta").click()
            g.wait_for_function("document.body.innerText.includes('Carta publicada')", timeout=10000)
            g.wait_for_function("document.querySelector('main').innerText.includes('al día con la de caja')", timeout=10000)
            rev_despues = sql("SELECT COALESCE(max(revision), 0) FROM catalogo_revisiones WHERE sucursal_id = 'CENTRO'")[0][0]
            paso("4. Publicar crea una revisión nueva y la pantalla queda al día", rev_despues == rev_antes + 1 and "al día" in g.inner_text("main"), f"revision {rev_antes} a {rev_despues}")
            g.get_by_role("button", name="Publicar carta").click()
            g.wait_for_function("document.body.innerText.includes('No había cambios')", timeout=10000)
            paso("5. Publicar de nuevo sin cambios no duplica la revisión",
                 sql("SELECT max(revision) FROM catalogo_revisiones WHERE sucursal_id = 'CENTRO'")[0][0] == rev_despues)

            # QR
            filas_mesa = g.locator("section", has_text="QR de mesas").locator("tbody tr")
            m = filas_mesa.first
            nombre_mesa = m.locator("td").first.inner_text()
            m.get_by_role("button", name="Emitir").click()
            g.wait_for_selector("text=QR nuevo", timeout=10000)
            pin = g.locator("p strong").first.inner_text()
            paso("6. Emitir QR muestra el código dibujado y un PIN de 4 dígitos, una sola vez",
                 g.locator("img[alt^='Código QR']").count() == 1 and pin.isdigit() and len(pin) == 4, f"{nombre_mesa}, PIN {pin}")
            g.screenshot(path=str(cap / "3-qr-emitido.png"))
            g.reload()
            g.wait_for_selector("table.tabla", timeout=15000)
            paso("7. Al recargar, ni el QR ni el PIN vuelven a verse", g.locator("img[alt^='Código QR']").count() == 0 and g.locator("p strong").count() == 0)
            m = g.locator("section", has_text="QR de mesas").locator("tbody tr").first
            m.get_by_role("button", name="Cerrar pedidos").click()
            g.wait_for_function("document.body.innerText.includes('pedidos por QR cerrados')", timeout=10000)
            g.wait_for_function("document.querySelector('section:nth-of-type(2) tbody tr').innerText.includes('Cerrado')", timeout=10000)
            paso("8. Cerrar pedidos deja la mesa «Cerrado»", "Cerrado" in m.inner_text())
            m.get_by_role("button", name="Abrir pedidos").click()
            g.wait_for_function("document.body.innerText.includes('pedidos por QR abiertos')", timeout=10000)
            g.wait_for_function("document.querySelector('section:nth-of-type(2) tbody tr').innerText.includes('Abierto')", timeout=10000)
            paso("9. Abrir pedidos la deja «Abierto»", "Abierto" in m.inner_text())
            g.screenshot(path=str(cap / "4-qr-canal.png"))

            # Caja: no ve la pantalla en el menú y el servicio le niega los cambios
            c = nav.new_context(viewport={"width": 1100, "height": 800}).new_page()
            login(c, args.front, "cajera", False)
            paso("10. Caja no tiene «Carta y QR» en su menú", c.get_by_role("link", name="Carta y QR").count() == 0)
            c.goto(args.front + "/carta")
            c.wait_for_timeout(2500)
            paso("11. Si caja abre /carta a mano, ve el aviso y ningún control de precios ni de emitir",
                 "administración y gerencia" in c.inner_text("body") and c.get_by_role("button", name="Publicar carta").count() == 0)
            c.screenshot(path=str(cap / "5-caja-sin-acceso.png"))
            paso("12. Sin errores de JavaScript en la pantalla del gerente", not errores, "; ".join(errores)[:200])
        finally:
            # Dejar la demo como estaba: precio original y carta publicada con él.
            try:
                from servicio.cafeteria.operacion import Nucleo
                from servicio.core.permisos import cargar_actor
                with psycopg.connect(base_url, autocommit=True) as db:
                    ger = db.execute("SELECT id FROM usuarios WHERE empresa_id = %s AND nombre = 'carta-demo'", (demo_local.EMP,)).fetchone()[0]
                    n, a = Nucleo(db), cargar_actor(db, ger)
                    n.cambiar_precio(a, demo_local.EMP, "CENTRO", "espresso", precio_inicial, "restaura E2E")
                    n.publicar_catalogo_publico(a, demo_local.EMP, "CENTRO", "restaura E2E")
            finally:
                nav.close()

    ok = all(p["ok"] for p in pasos)
    sello = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    destino = ROOT / "evidence" / "runs" / f"e2e_carta_{sello}.json"
    destino.write_text(json.dumps({"ejecutado": sello, "ok": ok, "pasos": pasos}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n{sum(p['ok'] for p in pasos)}/{len(pasos)} pasos OK -> {destino}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
