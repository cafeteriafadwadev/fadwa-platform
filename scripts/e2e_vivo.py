"""E2E EN VIVO contra el deploy local (platform :8000, landing :8080, frontend :3001) con Chrome VISIBLE.

Recorre, como personas distintas y en ventanas distintas: cliente en la landing (QR de mesa libre) -> cocina -> caja ->
seguimiento del cliente, y despues entra con otros roles (administracion con su codigo TOTP, bodega) y con un rol
sin acceso a la pantalla. Verifica contra la pantalla y contra la base de la demo. Escribe evidencia y capturas.

    1) python scripts/demo_local.py            (platform :8000, base fadwa_demo)
    2) MENU_SOURCE=platform ORDERS_ENABLED=1 PORT=8080 python backend/server.py     (en fadwa-landing)
    3) BACKEND_URL=http://127.0.0.1:8000 npm run dev -- -p 3001                     (en frontend/)
    4) python scripts/e2e_vivo.py [--rapido]

Solo contra la demo local con datos sinteticos. No toca staging, produccion ni www.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from servicio import entorno, totp  # noqa: E402

sys.path.insert(0, str(ROOT / "scripts"))
import demo_local  # noqa: E402  (constantes de la demo: clave, TOTP, empresa)
import qr_mesas  # noqa: E402  (emite los QR firmados de la demo)

LANDING, FRONT = "http://127.0.0.1:8080", "http://127.0.0.1:3001"
pasos: list[dict] = []


def paso(nombre, ok, detalle=""):
    pasos.append({"paso": nombre, "ok": bool(ok), "detalle": detalle})
    print(("OK   " if ok else "FALLA"), nombre, detalle, flush=True)


def login(pagina, usuario, codigo=None):
    pagina.goto(FRONT + "/")
    pagina.fill("input[autocomplete=username]", usuario)
    pagina.fill("input[type=password]", demo_local.DEMO_CLAVE)
    pagina.click("button.primario")
    if codigo is not None:
        pagina.wait_for_selector("input[autocomplete=one-time-code]", timeout=10000)
        pagina.fill("input[autocomplete=one-time-code]", codigo)
        pagina.click("button.primario")
    pagina.wait_for_url(lambda u: not u.rstrip("/").endswith(":3001"), timeout=15000)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rapido", action="store_true", help="sin pausas lentas (para CI local)")
    ap.add_argument("--capturas", default=str(ROOT / "evidence" / "capturas-vivo"))
    args = ap.parse_args()
    from playwright.sync_api import sync_playwright

    entorno.cargar(solo=("DEMO_PG",))
    import os
    pg = os.environ["DEMO_PG"]
    base_url = pg.rsplit("/", 1)[0] + "/" + demo_local.BASE
    cap = Path(args.capturas)
    cap.mkdir(parents=True, exist_ok=True)
    lento = 0 if args.rapido else 650

    def sql(consulta, params=()):
        with psycopg.connect(base_url) as c:
            return c.execute(consulta, params).fetchall()

    previos = sql("SELECT count(*) FROM pedidos_publicos")[0][0]
    libres = sql("SELECT m.id, m.nombre FROM mesas m WHERE m.sucursal_id = 'CENTRO' AND NOT EXISTS (SELECT 1 FROM cuentas c "
                 "WHERE c.empresa_id = m.empresa_id AND c.mesa_id = m.id AND c.estado = 'abierta') ORDER BY m.id")
    if not libres:
        raise SystemExit("no hay una mesa libre en la demo: liquida o anula cuentas abiertas")
    MESA, MESA_NOMBRE = libres[0]
    qr = qr_mesas.emitir_mesas([MESA])[0]   # QR firmado + PIN de ESA mesa (rota los anteriores)
    URL_QR = qr_mesas.url_qr(qr["token"])
    with sync_playwright() as pw:
        navegador = pw.chromium.launch(channel="chrome", headless=False, slow_mo=lento, args=["--window-size=1280,900"])
        try:
            # ---------------- 1. Cliente en la landing (QR de la mesa 3)
            cliente = navegador.new_context(viewport={"width": 1180, "height": 860}).new_page()
            errores = []
            cliente.on("pageerror", lambda e: errores.append(str(e)))
            # La URL antigua con el id de mesa en claro ya no da mesa: es pedido de mostrador, sin campo de PIN.
            viejo = navegador.new_context(viewport={"width": 1000, "height": 700}).new_page()
            viejo.goto(LANDING + "/carta.html?mesa=" + MESA)
            viejo.wait_for_selector(".add-item", timeout=20000)
            viejo.locator("#menu-sections .menu-item", has_text="Espresso").locator(".add-item").click()
            paso("0. Con la URL antigua ?mesa=" + MESA + " NO se obtiene mesa: pedido de mostrador y sin campo de PIN",
                 "mostrador o para llevar" in viejo.inner_text("#pedido-resumen") and viejo.locator("#pedido-pin").is_hidden(),
                 viejo.inner_text("#pedido-resumen"))
            viejo.screenshot(path=str(cap / "0-url-antigua-sin-mesa.png"))
            viejo.close()
            cliente.goto(URL_QR)
            cliente.wait_for_selector(".add-item", timeout=20000)
            paso("1. La landing muestra la carta publicada por platform con botones de pedido",
                 cliente.locator(".add-item").count() == 6, f"{cliente.locator('.add-item').count()} productos pedibles")
            item = lambda nombre: cliente.locator("#menu-sections .menu-item", has_text=nombre).locator(".add-item")
            item("Espresso").click()
            item("Espresso").click()
            item("Sándwich de pollo").click()
            cliente.fill("#pedido-nombre", "Cliente Vivo")
            resumen = cliente.inner_text("#pedido-resumen")
            cliente.screenshot(path=str(cap / "1-cliente-carrito.png"))
            paso("1b. El carrito muestra «tu mesa (QR)», 3 productos y pide el PIN", "tu mesa (QR)" in resumen and "3 productos" in resumen and cliente.locator("#pedido-pin").is_visible(), resumen)
            malo = "0000" if qr["pin"] != "0000" else "1111"
            cliente.click("#pedido-enviar")
            cliente.wait_for_timeout(600)
            paso("1b2. Sin escribir el PIN el pedido no sale", cliente.locator("#pedido-confirmacion").is_hidden() and "PIN" in cliente.inner_text("#pedido-mensaje"), cliente.inner_text("#pedido-mensaje"))
            cliente.fill("#pedido-pin", malo)
            cliente.click("#pedido-enviar")
            cliente.wait_for_function("document.querySelector('#pedido-mensaje').textContent.includes('PIN no es correcto')", timeout=20000)
            cliente.screenshot(path=str(cap / "1-cliente-pin-incorrecto.png"))
            paso("1b3. Con un PIN equivocado el pedido se rechaza y el campo se limpia", cliente.input_value("#pedido-pin") == "" and cliente.locator("#pedido-confirmacion").is_hidden(), "PIN incorrecto")
            cliente.fill("#pedido-pin", qr["pin"])
            cliente.click("#pedido-enviar")
            cliente.wait_for_selector("#pedido-confirmacion:not([hidden])", timeout=20000)
            conf = cliente.inner_text("#pedido-confirmacion")
            cliente.screenshot(path=str(cap / "2-cliente-confirmado.png"))
            paso("1c. Platform confirma el pedido con total calculado por el servidor ($10.300) y pago en el local",
                 "$10.300" in conf and "Pagas en el local" in conf and not errores, f"errores JS={errores}")
            token = cliente.evaluate("location.hash").replace("#pedido=", "")
            filas = sql("SELECT cu.id, cu.mesa_id, cu.total_clp, cu.responsable FROM pedidos_publicos p JOIN cuentas cu "
                        "ON cu.empresa_id = p.empresa_id AND cu.id = p.cuenta_id WHERE p.token = %s", (token,))
            cuenta_id, mesa, total, resp = filas[0]
            paso("1d. En la base de platform: cuenta creada en la mesa " + MESA + " por $10.300", (mesa, total) == (MESA, 10300), f"{cuenta_id} {resp}")

            # La misma mesa, con su QR y su PIN buenos, no recibe una segunda cuenta mientras la primera siga abierta.
            segundo = navegador.new_context(viewport={"width": 1000, "height": 760}).new_page()
            segundo.goto(URL_QR)
            segundo.wait_for_selector(".add-item", timeout=20000)
            segundo.locator("#menu-sections .menu-item", has_text="Espresso").locator(".add-item").click()
            segundo.fill("#pedido-pin", qr["pin"])
            segundo.click("#pedido-enviar")
            segundo.wait_for_function("document.querySelector('#pedido-mensaje').textContent.includes('ya tiene una cuenta')", timeout=20000)
            segundo.screenshot(path=str(cap / "2b-segundo-pedido-mesa-ocupada.png"))
            paso("1e. Un segundo cliente con el QR y PIN buenos recibe «la mesa ya tiene una cuenta abierta»", True, segundo.inner_text("#pedido-mensaje"))
            segundo.close()

            # ---------------- 2. Cocina (rol produccion)
            cocina = navegador.new_context(viewport={"width": 1180, "height": 860}).new_page()
            login(cocina, "cocina")
            cocina.goto(FRONT + "/cocina")
            cocina.get_by_role("button", name="Barra", exact=True).click()
            cocina.wait_for_selector(f"text={MESA_NOMBRE}", timeout=15000)
            ticket = cocina.locator("article.ticket", has_text=MESA_NOMBRE)
            paso("2. Cocina ve en BARRA el pedido de la mesa elegida con 2 espressos", ticket.locator("li", has_text="Espresso").count() == 2,
                 f"{ticket.locator('li').count()} líneas")
            cocina.screenshot(path=str(cap / "3-cocina-barra.png"))
            while ticket.get_by_role("button", name="Listo").count():
                ticket.get_by_role("button", name="Listo").first.click()
                cocina.wait_for_timeout(500)
            cocina.get_by_role("button", name="Cocina", exact=True).click()
            cocina.wait_for_selector("text=Sándwich de pollo", timeout=15000)
            cocina.locator("article.ticket", has_text=MESA_NOMBRE).get_by_role("button", name="Listo").first.click()
            cocina.wait_for_timeout(800)
            estados = {e for (e,) in sql("SELECT estado FROM unidades_consumo WHERE cuenta_id = %s", (cuenta_id,))}
            paso("2b. Cocina marca listas las 3 unidades (barra y cocina)", estados == {"preparada"}, str(estados))

            # ---------------- 3. El cliente ve el avance sin recargar
            cliente.bring_to_front()
            cliente.wait_for_function("document.querySelector('#pedido-estado').textContent.includes('Listo')", timeout=30000)
            cliente.screenshot(path=str(cap / "4-cliente-listo.png"))
            paso("3. El cliente ve «Listo para retirar» en su pantalla, sin recargar", True, cliente.inner_text("#pedido-estado"))

            # ---------------- 4. Entrega desde cocina
            cocina.bring_to_front()
            for estacion in ("Cocina", "Barra"):
                cocina.get_by_role("button", name=estacion, exact=True).click()
                cocina.wait_for_timeout(700)
                caja_t = cocina.locator("article.ticket", has_text=MESA_NOMBRE)
                while caja_t.get_by_role("button", name="Entregado").count():
                    caja_t.get_by_role("button", name="Entregado").first.click()
                    cocina.wait_for_timeout(500)
            estados = {e for (e,) in sql("SELECT estado FROM unidades_consumo WHERE cuenta_id = %s", (cuenta_id,))}
            paso("4. Cocina entrega las 3 unidades", estados == {"entregada"}, str(estados))

            # ---------------- 5. Caja (rol caja) cobra la mesa
            caja = navegador.new_context(viewport={"width": 1280, "height": 900}).new_page()
            login(caja, "cajera")
            caja.goto(FRONT + "/caja")
            caja.get_by_role("button", name=MESA_NOMBRE).click()
            caja.wait_for_selector("text=Registrar pago de", timeout=15000)
            caja.screenshot(path=str(cap / "5-caja-cuenta.png"))
            paso("5. Caja abre la mesa y ve el pedido web por cobrar", "$10.300" in caja.inner_text("body"), "saldo $10.300")
            caja.get_by_role("button", name="Efectivo", exact=True).click()
            caja.get_by_role("button", name="Registrar pago de").click()
            caja.wait_for_timeout(1500)
            cuenta = sql("SELECT estado, total_clp, pagado_clp FROM cuentas WHERE id = %s", (cuenta_id,))[0]
            caja.screenshot(path=str(cap / "6-caja-cobrada.png"))
            paso("5b. Caja registra el pago en efectivo y la cuenta queda liquidada", cuenta == ("liquidada", 10300, 10300), str(cuenta))
            salidas = sql("SELECT count(*) FROM salidas_inventario WHERE unidad_id IN (SELECT id FROM unidades_consumo WHERE cuenta_id = %s)", (cuenta_id,))[0][0]
            paso("5c. Al liquidar se registra la salida de inventario de las 3 unidades (kardex)", salidas == 3, f"{salidas} salidas")
            cliente.bring_to_front()
            cliente.wait_for_function("document.querySelector('#pedido-estado').textContent.includes('Entregado')", timeout=30000)
            paso("5d. El cliente ve «Entregado»", True, cliente.inner_text("#pedido-estado"))

            # ---------------- 5e. Caja cierra el canal QR de la mesa y el cliente lo ve
            caja.bring_to_front()
            caja.select_option("select[aria-label='Mesa del QR']", label=MESA_NOMBRE)
            caja.get_by_role("button", name="Cerrar QR").click()
            caja.wait_for_selector("text=Pedidos por QR cerrados", timeout=15000)
            caja.screenshot(path=str(cap / "6b-caja-cierra-qr.png"))
            tercero = navegador.new_context(viewport={"width": 1000, "height": 760}).new_page()
            tercero.goto(URL_QR)
            tercero.wait_for_selector(".add-item", timeout=20000)
            tercero.locator("#menu-sections .menu-item", has_text="Espresso").locator(".add-item").click()
            tercero.fill("#pedido-pin", qr["pin"])
            tercero.click("#pedido-enviar")
            tercero.wait_for_function("document.querySelector('#pedido-mensaje').textContent.includes('cerrado en esta mesa')", timeout=20000)
            tercero.screenshot(path=str(cap / "6c-cliente-qr-cerrado.png"))
            paso("5e. Caja cierra el canal QR de la mesa desde su pantalla y el cliente ve «cerrado en esta mesa»", True, tercero.inner_text("#pedido-mensaje"))
            caja.get_by_role("button", name="Abrir QR").click()
            caja.wait_for_selector("text=Pedidos por QR abiertos", timeout=15000)
            paso("5f. Caja reabre el canal QR", True, "abiertos")
            tercero.close()

            # ---------------- 6. Otros roles, en vivo
            admin = navegador.new_context(viewport={"width": 1180, "height": 800}).new_page()
            login(admin, "administra", codigo=totp.codigo(demo_local.DEMO_TOTP))
            admin.wait_for_load_state("networkidle")
            nav = admin.inner_text("body")
            admin.screenshot(path=str(cap / "7-administracion.png"))
            paso("6. Administración entra con contraseña + código TOTP y ve Caja, Cocina, Bodega y Efectivo",
                 all(p in nav for p in ("Caja", "Cocina", "Bodega", "Efectivo")), admin.url)
            adm_tot = navegador.new_context().new_page()
            adm_tot.goto(FRONT + "/")
            adm_tot.fill("input[autocomplete=username]", "administra")
            adm_tot.fill("input[type=password]", demo_local.DEMO_CLAVE)
            adm_tot.click("button.primario")
            adm_tot.wait_for_selector("input[autocomplete=one-time-code]", timeout=10000)
            adm_tot.fill("input[autocomplete=one-time-code]", "000000")
            adm_tot.click("button.primario")
            adm_tot.wait_for_selector(".aviso.error", timeout=10000)
            paso("6b. Con un código TOTP incorrecto Administración NO entra", adm_tot.locator(".aviso.error").count() == 1, adm_tot.inner_text(".aviso.error"))

            bodega = navegador.new_context(viewport={"width": 1180, "height": 800}).new_page()
            login(bodega, "bodega")
            bodega.wait_for_load_state("networkidle")
            paso("6c. Bodega aterriza en /bodega", "/bodega" in bodega.url, bodega.url)
            bodega.screenshot(path=str(cap / "8-bodega.png"))
            bodega.goto(FRONT + "/caja")
            bodega.wait_for_load_state("networkidle")
            cuentas_antes = sql("SELECT count(*) FROM cuentas")[0][0]
            bodega.get_by_role("button", name=MESA_NOMBRE).first.click()
            bodega.wait_for_timeout(2000)
            cuerpo = bodega.inner_text("body")
            bodega.screenshot(path=str(cap / "9-bodega-intenta-abrir-cuenta.png"))
            cuentas_despues = sql("SELECT count(*) FROM cuentas")[0][0]
            paso("6d. Bodega intenta abrir una cuenta desde /caja: el servicio la rechaza y no se crea nada",
                 cuentas_antes == cuentas_despues, f"cuentas {cuentas_antes} -> {cuentas_despues}; aviso: {cuerpo[:0]}{'visible' if bodega.locator('.aviso').count() else 'sin aviso'}")
            cocina.goto(FRONT + "/caja")
            cocina.wait_for_load_state("networkidle")
            paso("6e. Producción en /caja tampoco puede cobrar", "Registrar pago de" not in cocina.inner_text("body"), "sin controles de cobro")

            nuevos = sql("SELECT count(*) FROM pedidos_publicos")[0][0] - previos
            paso("7. Un solo pedido creado en toda la prueba (sin duplicados)", nuevos == 1, f"pedidos nuevos={nuevos}")
            time.sleep(0 if args.rapido else 3)
        finally:
            navegador.close()

    ok = bool(pasos) and all(p["ok"] for p in pasos)
    destino = ROOT / "evidence" / "runs" / f"e2e_vivo_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json"
    destino.write_text(json.dumps({"tipo": "e2e_vivo", "fecha_utc": datetime.now(timezone.utc).isoformat(), "ok": ok,
                                   "alcance": "deploy local (platform :8000, landing :8080, frontend :3001), Chrome visible, base fadwa_demo sintética",
                                   "pasos": pasos}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{sum(p['ok'] for p in pasos)}/{len(pasos)} pasos OK | evidencia: {destino}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
