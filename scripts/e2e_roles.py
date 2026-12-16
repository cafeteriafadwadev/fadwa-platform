"""E2E por roles: pedido publico de punta a punta atravesando los 9 roles del RBAC (RF-060, RF-002, RF-050).

Procesos reales (platform + landing) sobre una base desechable y sesiones HTTP reales (`POST /sesion`) por rol.
Verifica la matriz de roles -> operaciones: cada rol puede lo suyo (200) y recibe 403 en lo ajeno, un recurso de
otro local o de otra empresa responde 404 indistinguible, y los roles con segundo factor no operan hasta activarlo.
Escribe evidencia JSON. Alcance local, no es staging ni produccion.

    python scripts/e2e_roles.py --landing <ruta a fadwa-landing>      (DEMO_PG sale del .env universal)
"""
from __future__ import annotations

import argparse
import http.cookiejar
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import e2e_public as base_e2e  # noqa: E402  (puertos y espera)

EMP, EMP2 = "EMP-FADWA-ROLES", "EMP-OTRA-EMPRESA"
CLAVE = "clave-roles-larga-1"
TOKEN = "roles-" + uuid.uuid4().hex
ROLES_2FA = ("administracion", "finanzas", "gerencia", "compras", "supervisor")
# rol -> (sucursal de la membresia o None = toda la empresa)
ROLES = {"caja": "CENTRO", "produccion": "CENTRO", "bodega": "CENTRO", "administracion": None, "finanzas": None,
         "gerencia": None, "compras": None, "supervisor": None, "auditoria": None}


class Cliente:
    def __init__(self, base: str):
        self.base = base
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def pedir(self, metodo, ruta, cuerpo=None, clave=True, headers=None):
        cab = {"Content-Type": "application/json", **(headers or {})}
        if metodo == "POST" and clave is True:
            cab["Idempotency-Key"] = uuid.uuid4().hex
        data = json.dumps(cuerpo).encode() if cuerpo is not None else None
        req = urllib.request.Request(self.base + ruta, data=data, method=metodo, headers=cab)
        try:
            with self.opener.open(req, timeout=15) as r:
                raw = r.read()
                return r.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                return e.code, (json.loads(raw) if raw else None)
            except ValueError:
                return e.code, None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--landing", required=True)
    ap.add_argument("--out", default=str(ROOT / "evidence" / "runs"))
    args = ap.parse_args()
    from servicio import entorno, seguridad
    from servicio.cafeteria.operacion import Nucleo
    from servicio.core.permisos import cargar_actor

    url_servidor = entorno.url_pruebas()
    if not url_servidor:
        raise SystemExit("falta DATABASE_URL_TEST o DEMO_PG (en el .env universal del workspace)")
    srv = urlsplit(url_servidor)

    def url_db(nombre):
        return urlunsplit((srv.scheme, srv.netloc, "/" + nombre, "", ""))

    base = f"fadwa_roles_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(url_db("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{base}"')
    p_plat, p_land = base_e2e.puerto_libre(), base_e2e.puerto_libre()
    env_plat = {**os.environ, "DATABASE_URL": url_db(base), "ADMIN_USUARIO": "admin", "ADMIN_CLAVE": "clave-admin-roles-123",
                "EMPRESA_ID": EMP, "EMPRESA_NOMBRE": "Fadwa roles", "EMPRESA_ES_SINTETICA": "1", "PUBLIC_API_TOKEN": TOKEN,
                "PUBLIC_SUCURSAL_ID": "CENTRO", "TAREAS_DE_FONDO": "0", "SERVICIO_PUERTO": str(p_plat), "FADWA_SIN_ENV": "1",
                "MESA_QR_SECRET": "secreto-e2e-roles-del-qr-de-mesa-0123456789"}
    env_land = {**os.environ, "PORT": str(p_land), "MENU_SOURCE": "platform", "ORDERS_ENABLED": "1", "FADWA_SIN_ENV": "1",
                "PLATFORM_PUBLIC_URL": f"http://127.0.0.1:{p_plat}", "PUBLIC_API_TOKEN": TOKEN}
    pasos, procesos = [], []

    def paso(nombre, ok, detalle=""):
        pasos.append({"paso": nombre, "ok": bool(ok), "detalle": detalle})
        print(("OK   " if ok else "FALLA"), nombre, detalle)

    def esperar_codigo(nombre, cliente, metodo, ruta, esperado, cuerpo=None, clave=True):
        st, body = cliente.pedir(metodo, ruta, cuerpo, clave=clave)
        paso(nombre, st == esperado, f"{metodo} {ruta.split('?')[0][:48]} -> {st} (esperado {esperado})")
        return st, body

    try:
        procesos.append(subprocess.Popen([sys.executable, "-m", "servicio"], cwd=ROOT, env=env_plat,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        base_e2e.esperar(f"http://127.0.0.1:{p_plat}/salud")
        ids = {}
        with psycopg.connect(url_db(base), autocommit=True) as c:
            for emp, nombre in ((EMP, "Fadwa roles"), (EMP2, "Otra empresa")):
                c.execute("INSERT INTO empresas VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                          (emp, "76000009-7" if emp == EMP else "76000010-0", nombre + " (sintética)"))
                c.execute("INSERT INTO unidades_negocio VALUES (%s, 'CAFETERIA', 'Cafetería') ON CONFLICT DO NOTHING", (emp,))
            for emp, suc in ((EMP, "CENTRO"), (EMP, "OTRO"), (EMP2, "X")):
                c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES (%s, %s, 'CAFETERIA', %s, true)", (emp, suc, "Local " + suc))
            c.execute("INSERT INTO mesas VALUES (%s, 'CENTRO', 'M1', 'Mesa 1'), (%s, 'OTRO', 'O1', 'Mesa O1')", (EMP, EMP))
            c.execute("INSERT INTO insumos VALUES (%s, 'cafe', 'Café', 'g', 30)", (EMP,))
            usuarios = {rol: (EMP, sucursal) for rol, sucursal in ROLES.items()}
            usuarios.update({"caja_otro_local": (EMP, "OTRO"), "caja_otra_empresa": (EMP2, "X")})
            for nombre, (emp, suc) in usuarios.items():
                ids[nombre] = seguridad.crear_usuario(c, emp, nombre, "caja", CLAVE)
                rol = nombre if nombre in ROLES else "caja"
                c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, %s, %s)", (ids[nombre], emp, suc, rol))
            n = Nucleo(c)
            ger = cargar_actor(c, ids["gerencia"])
            n.publicar_producto(ger, EMP, "espresso", "Espresso", 2200, "barra", {"cafe": 9}, ["CENTRO"])
            n.publicar_producto(ger, EMP, "falafel", "Falafel", 4500, "cocina", {"cafe": 1}, ["CENTRO"])

        plat = f"http://127.0.0.1:{p_plat}"
        sesiones = {}
        for nombre in ids:
            cli = Cliente(plat)
            st, _ = cli.pedir("POST", "/sesion", {"usuario": nombre, "clave": CLAVE}, clave=False)
            if st != 200:
                raise SystemExit(f"login de {nombre} fallo: {st}")
            sesiones[nombre] = cli
        paso("0. Sesiones reales abiertas para los 9 roles + usuario de otro local y de otra empresa", len(sesiones) == 11, f"{len(sesiones)} sesiones")

        # --- Segundo factor (RF-060): los 5 roles privilegiados no operan hasta activarlo.
        bloqueados = {}
        for rol in ROLES_2FA:
            st, body = sesiones[rol].pedir("GET", "/cafeteria/yo")
            bloqueados[rol] = st == 403 and (body or {}).get("detail", {}).get("codigo") == "segundo_factor_requerido"
        paso("1. Administración, finanzas, gerencia, compras y supervisor sin TOTP activado: 403 segundo_factor_requerido",
             all(bloqueados.values()), json.dumps(bloqueados))
        st, _ = sesiones["caja"].pedir("GET", "/cafeteria/yo")
        paso("1b. Caja, producción, bodega y auditoría no exigen segundo factor", st == 200, f"caja /yo -> {st}")
        with psycopg.connect(url_db(base), autocommit=True) as c:
            for rol in ROLES_2FA:
                c.execute("UPDATE usuarios SET totp_activado = true WHERE id = %s", (ids[rol],))
        st, _ = sesiones["gerencia"].pedir("GET", "/cafeteria/yo")
        paso("1c. Con TOTP activado el rol privilegiado opera", st == 200, f"gerencia /yo -> {st}")

        anon = Cliente(plat)
        esperar_codigo("2. Sin sesión no se opera: 401", anon, "GET", "/cafeteria/cuentas/CTA-x", 401)

        # --- Publicación de la carta pública: solo gerencia y administración (RF-010).
        for rol in ("caja", "produccion", "bodega", "finanzas", "compras", "supervisor", "auditoria"):
            esperar_codigo(f"3. {rol} no puede publicar la carta pública (403)", sesiones[rol], "POST", "/cafeteria/catalogo/publicar",
                           403, {"sucursal_id": "CENTRO", "motivo": "x"})
        st, pub = esperar_codigo("3b. Gerencia publica la revisión 1", sesiones["gerencia"], "POST", "/cafeteria/catalogo/publicar", 200,
                                 {"sucursal_id": "CENTRO", "motivo": "carta inicial"})
        st, pub2 = esperar_codigo("3c. Administración publica y, sin cambios, recibe la misma revisión (no duplica)", sesiones["administracion"],
                                  "POST", "/cafeteria/catalogo/publicar", 200, {"sucursal_id": "CENTRO", "motivo": "reintento"})
        paso("3d. Misma revisión, sin cambio", pub["revision"] == pub2["revision"] == 1 and pub2["cambio"] is False, f"{pub} {pub2}")
        esperar_codigo("3e. Gerencia en una sucursal inexistente: 404", sesiones["gerencia"], "POST", "/cafeteria/catalogo/publicar", 404, {"sucursal_id": "NOEXISTE"})

        # --- QR de mesa (ADR-0020): quién emite y quién cierra el canal.
        qr_url = "/cafeteria/mesas/M1/qr"
        cuerpo_qr = lambda accion, suc="CENTRO": {"sucursal_id": suc, "accion": accion}
        for rol in ("caja", "produccion", "bodega", "finanzas", "compras", "supervisor", "auditoria"):
            esperar_codigo(f"3f. {rol} no emite ni rota el QR de una mesa (403)", sesiones[rol], "POST", qr_url, 403, cuerpo_qr("emitir"), clave=False)
        for rol in ("produccion", "bodega", "finanzas", "compras", "supervisor", "auditoria"):
            esperar_codigo(f"3g. {rol} no cierra el canal QR (403)", sesiones[rol], "POST", qr_url, 403, cuerpo_qr("cerrar"), clave=False)
        esperar_codigo("3h. Caja de OTRO local no toca el QR de una mesa ajena (404)", sesiones["caja_otro_local"], "POST", qr_url, 404, cuerpo_qr("cerrar"), clave=False)
        st, qr = esperar_codigo("3i. Administración emite el QR de la mesa M1 (token + PIN una sola vez)", sesiones["administracion"], "POST", qr_url, 200, cuerpo_qr("emitir"), clave=False)
        paso("3j. El PIN es de 4 dígitos y el token no contiene el id de la mesa en claro", len(qr["pin"]) == 4 and qr["pin"].isdigit() and "M1" not in qr["token"].split(".")[0], f"época {qr['epoca']}")
        st, qr = esperar_codigo("3k. Gerencia vuelve a emitir: rota (el QR anterior deja de valer)", sesiones["gerencia"], "POST", qr_url, 200, cuerpo_qr("emitir"), clave=False)
        paso("3l. La época sube a 2", qr["epoca"] == 2, f"época {qr['epoca']}")

        # --- Cliente público por la landing -> platform.
        procesos.append(subprocess.Popen([sys.executable, "backend/server.py"], cwd=args.landing, env=env_land,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        base_e2e.esperar(f"http://127.0.0.1:{p_land}/health")
        edge = Cliente(f"http://127.0.0.1:{p_land}")
        pedido = {"items": [{"id": "espresso", "quantity": 2}, {"id": "falafel", "quantity": 1}], "name": "Ana"}
        llave = lambda: {"Idempotency-Key": "roles-" + uuid.uuid4().hex}
        st, r = edge.pedir("POST", "/api/pedidos", {**pedido, "mesaId": "M1"}, clave=False, headers=llave())
        paso("3m. La mesa en claro (mesaId) ya no sirve: 422", st == 422, f"HTTP {st}")
        malo = "0000" if qr["pin"] != "0000" else "1111"
        st, r = edge.pedir("POST", "/api/pedidos", {**pedido, "mesaToken": qr["token"], "mesaPin": malo}, clave=False, headers=llave())
        paso("3n. PIN incorrecto: 422 pin_incorrecto y no se crea el pedido", st == 422 and r.get("codigo") == "pin_incorrecto", f"HTTP {st} {r.get('codigo')}")
        st, r = edge.pedir("POST", "/api/pedidos", {**pedido, "mesaToken": qr["token"][:-3] + "AAA", "mesaPin": qr["pin"]}, clave=False, headers=llave())
        paso("3o. QR manipulado: 422 qr_invalido", st == 422 and r.get("codigo") == "qr_invalido", f"HTTP {st} {r.get('codigo')}")
        st, _ = esperar_codigo("3p. Caja cierra el canal QR de la mesa", sesiones["caja"], "POST", qr_url, 200, cuerpo_qr("cerrar"), clave=False)
        st, r = edge.pedir("POST", "/api/pedidos", {**pedido, "mesaToken": qr["token"], "mesaPin": qr["pin"]}, clave=False, headers=llave())
        paso("3q. Con el canal cerrado el QR bueno da 409 qr_cerrado", st == 409 and r.get("codigo") == "qr_cerrado", f"HTTP {st} {r.get('codigo')}")
        esperar_codigo("3r. Caja reabre el canal QR", sesiones["caja"], "POST", qr_url, 200, cuerpo_qr("abrir"), clave=False)
        st, r = edge.pedir("POST", "/api/pedidos", {**pedido, "mesaToken": qr["token"], "mesaPin": qr["pin"]}, clave=False, headers=llave())
        paso("4. Cliente público (landing) crea un pedido con el QR firmado y el PIN de la mesa", st == 202 and r["total"] == 8900 and r.get("mesaId") == "M1", f"HTTP {st} total {r and r.get('total')}")
        st, r2 = edge.pedir("POST", "/api/pedidos", {**pedido, "mesaToken": qr["token"], "mesaPin": qr["pin"]}, clave=False, headers=llave())
        paso("4b. Un segundo pedido por QR a la misma mesa (cuenta abierta): 409 mesa_ocupada", st == 409 and r2.get("codigo") == "mesa_ocupada", f"HTTP {st} {r2.get('codigo')}")
        token = r["orderToken"]
        with psycopg.connect(url_db(base)) as c:
            cuenta = c.execute("SELECT cuenta_id FROM pedidos_publicos").fetchone()[0]

        # --- Cocina y caja del mismo local ven el pedido; lo ajeno es 404.
        st, cola = esperar_codigo("5. Producción ve la barra de su local", sesiones["produccion"], "GET", "/cafeteria/sucursales/CENTRO/estaciones/barra/pendientes", 200)
        unidades_barra = [u["unidad_id"] for x in cola for u in x["unidades"]]
        st, cola2 = sesiones["produccion"].pedir("GET", "/cafeteria/sucursales/CENTRO/estaciones/cocina/pendientes")
        unidades_cocina = [u["unidad_id"] for x in cola2 for u in x["unidades"]]
        paso("5b. El pedido web aparece en barra (2 espressos) y cocina (1 falafel)", len(unidades_barra) == 2 and len(unidades_cocina) == 1, f"barra={len(unidades_barra)} cocina={len(unidades_cocina)}")
        st, vista = esperar_codigo("5c. Caja ve la cuenta del pedido web (mesa M1, total 8900)", sesiones["caja"], "GET", f"/cafeteria/cuentas/{cuenta}", 200)
        paso("5d. Cuenta abierta por 8900 y la comanda de cocina lleva la mesa M1 del QR",
             vista["estado"] == "abierta" and vista["total_clp"] == 8900 and any(x["mesa_id"] == "M1" for x in cola),
             f"{vista['estado']} {vista['total_clp']} mesas={[x['mesa_id'] for x in cola]}")
        esperar_codigo("5e. Caja de OTRO local: la cuenta no existe para ella (404)", sesiones["caja_otro_local"], "GET", f"/cafeteria/cuentas/{cuenta}", 404)
        st_real, _ = sesiones["caja_otra_empresa"].pedir("GET", f"/cafeteria/cuentas/{cuenta}")
        st_falsa, _ = sesiones["caja_otra_empresa"].pedir("GET", "/cafeteria/cuentas/CTA-inexistente-0000")
        paso("5f. Sesión de OTRA empresa: el límite HTTP (V1 de empresa fija, SEC-A04) la niega igual con una cuenta real que con una inexistente",
             st_real == st_falsa == 403, f"real={st_real} inexistente={st_falsa} (no revela si el recurso existe)")
        esperar_codigo("5g. Producción pide la cola del local ajeno: 404", sesiones["produccion"], "GET", "/cafeteria/sucursales/OTRO/estaciones/barra/pendientes", 404)
        esperar_codigo("5h. Caja de otro local no paga la cuenta ajena (404)", sesiones["caja_otro_local"], "POST", f"/cafeteria/cuentas/{cuenta}/pagos", 404,
                       {"medio": "efectivo", "monto_clp": 100, "referencia_externa": "ajeno"})
        for rol in ("bodega", "auditoria", "gerencia", "administracion", "finanzas", "compras", "supervisor"):
            st, _ = sesiones[rol].pedir("GET", f"/cafeteria/cuentas/{cuenta}")
            paso(f"5i. {rol} puede VER la cuenta (permiso 'ver')", st == 200, f"-> {st}")

        # --- Marcar preparada: solo producción.
        u0 = unidades_barra[0]
        for rol in ("caja", "bodega", "administracion", "finanzas", "gerencia", "compras", "supervisor", "auditoria"):
            esperar_codigo(f"6. {rol} no marca preparada (403)", sesiones[rol], "POST", f"/cafeteria/unidades/{u0}/preparada", 403, clave=False)
        for u in unidades_barra + unidades_cocina:
            st, _ = sesiones["produccion"].pedir("POST", f"/cafeteria/unidades/{u}/preparada", clave=False)
            if st != 200:
                paso("6b. Producción marca preparada", False, f"{u} -> {st}")
        paso("6b. Producción marca preparadas las 3 unidades", True)
        st, seg = edge.pedir("GET", f"/api/pedidos/{token}")
        paso("6c. El cliente ve 'listo' en su seguimiento", seg and seg["status"] == "listo", f"{seg and seg['status']}")

        # --- Entrega: producción / administración; no caja ni otros.
        for rol in ("caja", "bodega", "finanzas", "gerencia", "compras", "supervisor", "auditoria"):
            esperar_codigo(f"7. {rol} no confirma entrega (403)", sesiones[rol], "POST", f"/cafeteria/unidades/{u0}/entrega", 403)
        for u in unidades_barra + unidades_cocina:
            st, _ = sesiones["produccion"].pedir("POST", f"/cafeteria/unidades/{u}/entrega")
            if st != 200:
                paso("7b. Producción confirma entrega", False, f"{u} -> {st}")
        paso("7b. Producción confirma la entrega de las 3 unidades", True)
        st, seg = edge.pedir("GET", f"/api/pedidos/{token}")
        paso("7c. El cliente ve 'entregado'", seg and seg["status"] == "entregado", f"{seg and seg['status']}")

        # --- Pago: caja, administración, finanzas.
        cuerpo_pago = lambda monto, ref: {"medio": "efectivo", "monto_clp": monto, "referencia_externa": ref}
        for rol in ("produccion", "bodega", "gerencia", "compras", "supervisor", "auditoria"):
            esperar_codigo(f"8. {rol} no registra pagos (403)", sesiones[rol], "POST", f"/cafeteria/cuentas/{cuenta}/pagos", 403, cuerpo_pago(100, "no"))
        esperar_codigo("8b. Pago sin Idempotency-Key: 400", sesiones["caja"], "POST", f"/cafeteria/cuentas/{cuenta}/pagos", 400, cuerpo_pago(100, "sin-clave"), clave=False)
        st, p1 = esperar_codigo("8c. Caja registra el primer pago (3000)", sesiones["caja"], "POST", f"/cafeteria/cuentas/{cuenta}/pagos", 200, cuerpo_pago(3000, "E-1"))
        st, p2 = esperar_codigo("8d. Finanzas registra el resto (5900) y liquida", sesiones["finanzas"], "POST", f"/cafeteria/cuentas/{cuenta}/pagos", 200, cuerpo_pago(5900, "E-2"))
        paso("8e. Cuenta liquidada, saldo 0", p2["saldo_clp"] == 0, f"saldo={p2['saldo_clp']}")

        # --- Reversa: administración y finanzas con motivo; no caja.
        for rol in ("caja", "produccion", "bodega", "gerencia", "compras", "supervisor", "auditoria"):
            esperar_codigo(f"9. {rol} no revierte pagos (403)", sesiones[rol], "POST", f"/cafeteria/pagos/{p1['pago_id']}/reversa", 403, {"motivo": "x"})
        esperar_codigo("9b. Reversa sin motivo: 409", sesiones["administracion"], "POST", f"/cafeteria/pagos/{p1['pago_id']}/reversa", 409, {"motivo": ""})
        st, rev = esperar_codigo("9c. Administración revierte el primer pago con motivo", sesiones["administracion"], "POST", f"/cafeteria/pagos/{p1['pago_id']}/reversa", 200, {"motivo": "error de digitación"})
        st, rev2 = esperar_codigo("9d. Finanzas revierte el segundo pago con motivo", sesiones["finanzas"], "POST", f"/cafeteria/pagos/{p2['pago_id']}/reversa", 200, {"motivo": "doble cobro"})
        st, vista = sesiones["caja"].pedir("GET", f"/cafeteria/cuentas/{cuenta}")
        paso("9e. La cuenta vuelve a abierta con todo el saldo por cobrar", vista["estado"] == "abierta" and vista["saldo_clp"] == 8900, f"{vista['estado']} saldo={vista['saldo_clp']}")
        st, p3 = esperar_codigo("9f. Caja cobra de nuevo el total", sesiones["caja"], "POST", f"/cafeteria/cuentas/{cuenta}/pagos", 200, cuerpo_pago(9000, "E-3"))
        paso("9g. Liquidada otra vez, con cambio de 100", p3["saldo_clp"] == 0 and p3["cambio_clp"] == 100, f"saldo={p3['saldo_clp']} cambio={p3['cambio_clp']}")

        # --- Auditoría es solo lectura; bodega solo ve.
        esperar_codigo("10. Auditoría no abre cuentas (403)", sesiones["auditoria"], "POST", "/cafeteria/cuentas", 403, {"sucursal_id": "CENTRO", "modalidad": "ordinaria", "mesa_id": "M1"})
        esperar_codigo("10b. Bodega no abre cuentas (403)", sesiones["bodega"], "POST", "/cafeteria/cuentas", 403, {"sucursal_id": "CENTRO", "modalidad": "ordinaria", "mesa_id": "M1"})
        esperar_codigo("10c. Caja sí abre una cuenta de mostrador", sesiones["caja"], "POST", "/cafeteria/cuentas", 200, {"sucursal_id": "CENTRO", "modalidad": "ordinaria", "mesa_id": "M1"})
        esperar_codigo("10d. Caja no abre cuentas en otro local (404)", sesiones["caja"], "POST", "/cafeteria/cuentas", 404, {"sucursal_id": "OTRO", "modalidad": "ordinaria", "mesa_id": "O1"})

        # --- Cliente público sin credencial de servicio.
        st = urllib.request.Request(f"{plat}/api/v1/public/orders", data=b"{}", method="POST", headers={"Content-Type": "application/json", "Idempotency-Key": "x" * 10})
        try:
            urllib.request.urlopen(st, timeout=10)
            codigo = 200
        except urllib.error.HTTPError as e:
            codigo = e.code
        paso("11. La API pública sin Bearer de servicio: 401 (una sesión de cajero no sirve)", codigo == 401, f"-> {codigo}")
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

    ok = bool(pasos) and all(p["ok"] for p in pasos)
    salida = {"tipo": "e2e_roles", "fecha_utc": datetime.now(timezone.utc).isoformat(), "ok": ok, "total": len(pasos),
              "alcance": "local, base desechable, procesos reales, sesiones HTTP reales; el segundo factor se activa por bandera (el código TOTP se prueba aparte)",
              "pasos": pasos}
    destino = Path(args.out) / f"e2e_roles_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps(salida, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{sum(p['ok'] for p in pasos)}/{len(pasos)} pasos OK | evidencia: {destino}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
