"""E2E real landing -> platform -> nucleo (RF-010, RF-050). Sin simuladores.

Levanta platform (uvicorn propio via `python -m servicio`) sobre una base DESECHABLE y el borde
landing como procesos reales, y recorre el flujo por HTTP. Escribe evidencia JSON.

    DATABASE_URL_TEST=postgresql://.../postgres python scripts/e2e_public.py --landing <ruta repo landing>

No usa la base de demo ni toca produccion/www. Puertos locales efimeros.
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
EMP = "EMP-FADWA-E2E"
TOKEN = "e2e-" + uuid.uuid4().hex


def puerto_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def http(method, url, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=10) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        raw = e.read()
        return e.code, (json.loads(raw) if raw else None)


def esperar(url, intentos=60):
    for _ in range(intentos):
        try:
            urllib.request.urlopen(url, timeout=1).read()
            return
        except urllib.error.HTTPError:
            return
        except Exception:
            time.sleep(0.5)
    raise RuntimeError(f"no levanto {url}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--landing", required=True)
    ap.add_argument("--out", default=str(ROOT / "evidence" / "runs"))
    ap.add_argument("--captura", help="carpeta para capturas de pantalla; activa los pasos con navegador real (Playwright + Chrome)")
    args = ap.parse_args()
    from servicio import entorno
    url_servidor = entorno.url_pruebas()
    if not url_servidor:
        raise SystemExit("falta DATABASE_URL_TEST o DEMO_PG (en el .env universal del workspace)")
    servidor = urlsplit(url_servidor)

    def url_db(nombre):
        return urlunsplit((servidor.scheme, servidor.netloc, "/" + nombre, "", ""))

    base = f"fadwa_e2e_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(url_db("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{base}"')
    p_platform, p_landing = puerto_libre(), puerto_libre()
    env_platform = {**os.environ, "DATABASE_URL": url_db(base), "ADMIN_USUARIO": "admin",
                    "ADMIN_CLAVE": "clave-e2e-larga-123", "EMPRESA_ID": EMP, "EMPRESA_NOMBRE": "Fadwa E2E",
                    "EMPRESA_ES_SINTETICA": "1", "PUBLIC_API_TOKEN": TOKEN, "PUBLIC_SUCURSAL_ID": "CENTRO",
                    "TAREAS_DE_FONDO": "0", "SERVICIO_PUERTO": str(p_platform)}
    env_landing = {**os.environ, "PORT": str(p_landing), "MENU_SOURCE": "platform", "ORDERS_ENABLED": "1",
                   "PLATFORM_PUBLIC_URL": f"http://127.0.0.1:{p_platform}", "PUBLIC_API_TOKEN": TOKEN}
    pasos, procesos = [], []

    def paso(nombre, ok, detalle=""):
        pasos.append({"paso": nombre, "ok": bool(ok), "detalle": detalle})
        print(("OK   " if ok else "FALLA"), nombre, detalle)

    try:
        procesos.append(subprocess.Popen([sys.executable, "-m", "servicio"], cwd=ROOT, env=env_platform,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        esperar(f"http://127.0.0.1:{p_platform}/salud")
        from servicio import seguridad
        from servicio.cafeteria.operacion import Nucleo
        from servicio.core.permisos import cargar_actor
        with psycopg.connect(url_db(base), autocommit=True) as c:
            c.execute("INSERT INTO empresas VALUES (%s, '76000009-7', 'Fadwa E2E (sintética)') ON CONFLICT DO NOTHING", (EMP,))
            c.execute("INSERT INTO unidades_negocio VALUES (%s, 'CAFETERIA', 'Cafetería Fadwa') ON CONFLICT DO NOTHING", (EMP,))
            c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES (%s, 'CENTRO', 'CAFETERIA', 'Local Centro', true) ON CONFLICT DO NOTHING", (EMP,))
            c.execute("INSERT INTO insumos VALUES (%s, 'cafe', 'Café', 'g', 30) ON CONFLICT DO NOTHING", (EMP,))
            ger = seguridad.crear_usuario(c, EMP, "gerente-e2e", "gerencia", "clave-e2e-larga-456")
            c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, NULL, 'gerencia')", (ger, EMP))
            coc = seguridad.crear_usuario(c, EMP, "cocina-e2e", "produccion", "clave-e2e-larga-789")
            c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, 'CENTRO', 'produccion')", (coc, EMP))
            caj = seguridad.crear_usuario(c, EMP, "caja-e2e", "caja", "clave-e2e-larga-790")
            c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, 'CENTRO', 'caja')", (caj, EMP))
            n = Nucleo(c)
            actor = cargar_actor(c, ger)
            n.publicar_producto(actor, EMP, "espresso", "Espresso", 2200, "barra", {"cafe": 9}, ["CENTRO"])
        procesos.append(subprocess.Popen([sys.executable, "backend/server.py"], cwd=args.landing, env=env_landing,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        esperar(f"http://127.0.0.1:{p_landing}/health")
        edge = f"http://127.0.0.1:{p_landing}"

        st, cfg = http("GET", edge + "/api/config")
        paso("0. El borde informa pedidos habilitados solo con ambos flags", st == 200 and cfg == {"ordersEnabled": True}, f"{cfg}")
        with urllib.request.urlopen(edge + "/carta.html", timeout=10) as r:
            html = r.read().decode("utf-8")
        paso("0b. La carta servida trae el panel de pedido oculto y sin botones de pedido estaticos",
             'id="pedido-panel"' in html and "add-item" not in html, "panel presente, oculto hasta que JS lo active")

        st, menu = http("GET", edge + "/api/menu")
        paso("1. Sin revisión publicada, la landing no muestra carta", st == 200 and menu["categories"] == [], f"HTTP {st}")
        st, r = http("POST", edge + "/api/pedidos", {"items": [{"id": "espresso", "quantity": 1}]}, {"Idempotency-Key": "e2e-sin-carta"})
        paso("2. Pedido sin carta publicada se rechaza (422)", st == 422, f"HTTP {st}")

        with psycopg.connect(url_db(base), autocommit=True) as c:
            pub = Nucleo(c).publicar_catalogo_publico(cargar_actor(c, ger), EMP, "CENTRO", "e2e")
        st, menu = http("GET", edge + "/api/menu")
        items = [i for cat in menu["categories"] for i in cat["items"]]
        paso("3. Publicada la revisión 1, la landing muestra solo eso", st == 200 and menu["source"] == "platform-public-catalog"
             and items and items[0]["price"] == 2200, f"revisión {pub['revision']}")

        with psycopg.connect(url_db(base), autocommit=True) as c:
            Nucleo(c).publicar_producto(cargar_actor(c, ger), EMP, "espresso", "Espresso", 3000, "barra", {"cafe": 9}, ["CENTRO"])
        st, menu = http("GET", edge + "/api/menu")
        precio = [i for cat in menu["categories"] for i in cat["items"]][0]["price"]
        paso("4. Subir precio en platform no sale a la landing sin publicar", precio == 2200, f"landing ve {precio}")

        clave, cuerpo = "e2e-" + uuid.uuid4().hex, {"items": [{"id": "espresso", "quantity": 2}], "name": "Ana"}
        st1, r1 = http("POST", edge + "/api/pedidos", cuerpo, {"Idempotency-Key": clave})
        st2, r2 = http("POST", edge + "/api/pedidos", cuerpo, {"Idempotency-Key": clave})
        paso("5. Pedido aceptado y reintento con la misma clave no duplica", st1 == 202 and st2 == 202 and r1 == r2 and r1["total"] == 4400,
             f"HTTP {st1}/{st2} total {r1 and r1.get('total')} (precio de la revisión, no 3000)")
        st3, _ = http("POST", edge + "/api/pedidos", {"items": [{"id": "espresso", "quantity": 3}]}, {"Idempotency-Key": clave})
        paso("6. Misma clave con otro cuerpo da 409", st3 == 409, f"HTTP {st3}")

        with psycopg.connect(url_db(base)) as c:
            cuentas = c.execute("SELECT count(*) FROM pedidos_publicos").fetchone()[0]
            comanda = c.execute("SELECT count(*), sum((SELECT count(*) FROM comanda_eventos e WHERE e.comanda_id = co.id)) "
                                "FROM comandas co WHERE estacion = 'barra'").fetchone()
        paso("7. Una sola cuenta y una comanda de barra con 2 unidades en el núcleo real", cuentas == 1 and comanda == (1, 2), f"pedidos={cuentas} comandas/eventos={comanda}")

        with psycopg.connect(url_db(base), autocommit=True) as c:
            nucleo = Nucleo(c)
            cocina, caja = cargar_actor(c, coc), cargar_actor(c, caj)
            cola = nucleo.pendientes_estacion(cocina, EMP, "CENTRO", "barra")
            pedido = [x for x in cola if x["responsable"] == "Pedido web Ana"]
            unidades = [u for x in pedido for u in x["unidades"]]
            paso("7b. La pantalla de cocina (barra) muestra el pedido web con sus 2 espressos",
                 len(pedido) == 1 and len(unidades) == 2 and all(u["producto"] == "Espresso" and u["estado"] == "enviada" for u in unidades),
                 f"comandas={len(pedido)} unidades={len(unidades)}")
            with psycopg.connect(url_db(base)) as lector:
                cuenta_id = lector.execute("SELECT cuenta_id FROM pedidos_publicos").fetchone()[0]
            vista = nucleo.ver_cuenta(caja, EMP, cuenta_id)
            paso("7c. Caja ve la cuenta abierta con el total de la revision y saldo por cobrar",
                 vista["estado"] == "abierta" and vista["total_clp"] == 4400 and vista["saldo_clp"] == 4400,
                 f"estado={vista['estado']} total={vista['total_clp']} saldo={vista['saldo_clp']}")

        st, seg = http("GET", edge + f"/api/pedidos/{r1['orderToken']}")
        paso("8. Seguimiento por token opaco", st == 200 and seg["status"] == "en_preparacion", f"HTTP {st} {seg and seg.get('status')}")
        with psycopg.connect(url_db(base), autocommit=True) as c:
            for unidad in unidades:
                Nucleo(c).marcar_preparada(cargar_actor(c, coc), EMP, unidad["unidad_id"])
        st, seg = http("GET", edge + f"/api/pedidos/{r1['orderToken']}")
        paso("9. Cocina marca preparada con el comando real y el cliente ve 'listo'", seg and seg["status"] == "listo", f"{seg and seg.get('status')}")

        if args.captura:
            from playwright.sync_api import sync_playwright
            carpeta = Path(args.captura)
            carpeta.mkdir(parents=True, exist_ok=True)
            with sync_playwright() as pw:
                navegador = pw.chromium.launch(channel="chrome", headless=True)
                try:
                    pagina = navegador.new_page(viewport={"width": 1280, "height": 900})
                    errores = []
                    pagina.on("pageerror", lambda e: errores.append(str(e)))
                    pagina.goto(edge + "/carta.html")
                    pagina.wait_for_selector(".add-item", timeout=15000)
                    botones = pagina.locator(".add-item")
                    pagina.locator("#menu-sections .menu-item", has_text="Espresso").locator(".add-item").click()
                    pagina.locator("#menu-sections .menu-item", has_text="Espresso").locator(".add-item").click()
                    pagina.fill("#pedido-nombre", "Browser")
                    visible = pagina.locator("#pedido-panel").is_visible()
                    resumen = pagina.inner_text("#pedido-resumen")
                    pagina.screenshot(path=str(carpeta / "pedido-1-carrito.png"))
                    pagina.click("#pedido-enviar")
                    pagina.wait_for_selector("#pedido-confirmacion:not([hidden])", timeout=15000)
                    texto = pagina.inner_text("#pedido-confirmacion")
                    hash_url = pagina.evaluate("location.hash")
                    pagina.wait_for_function("document.querySelector('#pedido-estado').textContent.includes('preparaci')", timeout=15000)
                    pagina.screenshot(path=str(carpeta / "pedido-2-confirmado.png"))
                    almacenado = pagina.evaluate("localStorage.length + sessionStorage.length")
                    paso("11. Navegador real: carrito, envío y confirmación con total de platform y token en la URL",
                         visible and "2 productos" in resumen and "$4.400" in texto and hash_url.startswith("#pedido=") and not errores,
                         f"{resumen} | total en pantalla $4.400 | errores JS={errores}")
                    paso("11b. El pedido no queda guardado en el navegador (sin localStorage/sessionStorage)", almacenado == 0, f"entradas={almacenado}")
                    pagina.click("#pedido-nuevo")
                    pagina.locator("#menu-sections .menu-item", has_text="Espresso").locator(".add-item").click()
                    procesos[0].terminate()
                    procesos[0].wait(timeout=10)
                    pagina.click("#pedido-enviar")
                    pagina.wait_for_function("document.querySelector('#pedido-mensaje').textContent.includes('no se guard')", timeout=20000)
                    mensaje = pagina.inner_text("#pedido-mensaje")
                    pagina.screenshot(path=str(carpeta / "pedido-3-platform-caida.png"))
                    paso("11c. Con platform caída el navegador muestra 503 claro y no confirma ningún pedido",
                         "no se guardó nada" in mensaje and pagina.locator("#pedido-confirmacion").is_hidden(), mensaje)
                    movil = navegador.new_page(viewport={"width": 390, "height": 844})
                    movil.goto(edge + "/carta.html")
                    movil.screenshot(path=str(carpeta / "carta-movil.png"))
                finally:
                    navegador.close()

        procesos[0].terminate()
        procesos[0].wait(timeout=10)
        st, caido = http("POST", edge + "/api/pedidos", {"items": [{"id": "espresso", "quantity": 1}]}, {"Idempotency-Key": "e2e-caido-" + uuid.uuid4().hex})
        paso("10. Platform caída: 503 y la landing no inventa pedido", st == 503 and "orderToken" not in (caido or {}), f"HTTP {st}")
    finally:
        for p in procesos:
            if p.poll() is None:
                p.terminate()
        for p in procesos:
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()
        with psycopg.connect(url_db("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{base}" WITH (FORCE)')

    ok = all(p["ok"] for p in pasos) and len(pasos) == (17 if args.captura else 14)
    salida = {"tipo": "e2e_landing_platform", "fecha_utc": datetime.now(timezone.utc).isoformat(), "ok": ok,
              "alcance": "local, base desechable, procesos reales; no es staging ni produccion", "pasos": pasos}
    destino = Path(args.out) / f"e2e_public_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps(salida, ensure_ascii=False, indent=2), encoding="utf-8")
    print("evidencia:", destino, "OK" if ok else "CON FALLAS")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
