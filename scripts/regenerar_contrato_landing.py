"""Regenera la copia fijada del contrato y los fixtures de landing desde un platform REAL (RF-010, RF-050).

Levanta platform como proceso sobre una base desechable, publica una revision, hace pedidos y captura las
respuestas HTTP reales (catalog, categories, availability, 304, 401, orders 202/409/422, seguimiento).
Escribe en <landing>/contracts/: platform-public-api.json y fixtures/*.json. Solo se sanean los valores
volatiles (token de pedido, fecha) y queda anotado en cada fixture.

    DATABASE_URL_TEST=postgresql://.../postgres python scripts/regenerar_contrato_landing.py --landing <ruta>
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import e2e_public as e2e  # noqa: E402  (reutiliza arranque, puertos y espera)

TOKEN_FIJO = "T" * 32
SECRETO_QR = "secreto-de-contrato-del-qr-de-mesa-0123456789"
TOKEN_QR_FIJO = "QR-FIJO-" + "x" * 24
FECHA_FIJA = "2026-01-01T00:00:00+00:00"


def llamar(method, url, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=10) as r:
            raw = r.read()
            return r.status, {k.lower(): v for k, v in r.headers.items()}, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        raw = e.read()
        return e.code, {k.lower(): v for k, v in e.headers.items()}, (json.loads(raw) if raw else None)


def sanear(cuerpo):
    if isinstance(cuerpo, dict):
        cuerpo = dict(cuerpo)
        if "orderToken" in cuerpo:
            cuerpo["orderToken"] = TOKEN_FIJO
        if "createdAt" in cuerpo:
            cuerpo["createdAt"] = FECHA_FIJA
    return cuerpo


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--landing", required=True)
    args = ap.parse_args()
    destino = Path(args.landing) / "contracts"
    (destino / "fixtures").mkdir(parents=True, exist_ok=True)
    from servicio import entorno
    url_servidor = entorno.url_pruebas()
    if not url_servidor:
        raise SystemExit("falta DATABASE_URL_TEST o DEMO_PG (en el .env universal del workspace)")
    servidor = urlsplit(url_servidor)

    def url_db(nombre):
        return urlunsplit((servidor.scheme, servidor.netloc, "/" + nombre, "", ""))

    base = f"fadwa_contrato_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(url_db("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{base}"')
    puerto, token = e2e.puerto_libre(), "contrato-" + uuid.uuid4().hex
    emp = e2e.EMP
    env = {**os.environ, "DATABASE_URL": url_db(base), "ADMIN_USUARIO": "admin", "ADMIN_CLAVE": "clave-contrato-123",
           "EMPRESA_ID": emp, "EMPRESA_NOMBRE": "Fadwa contrato", "EMPRESA_ES_SINTETICA": "1",
           "PUBLIC_API_TOKEN": token, "PUBLIC_SUCURSAL_ID": "CENTRO", "TAREAS_DE_FONDO": "0", "SERVICIO_PUERTO": str(puerto),
           "MESA_QR_SECRET": SECRETO_QR, "FADWA_SIN_ENV": "1"}
    proceso = subprocess.Popen([sys.executable, "-m", "servicio"], cwd=ROOT, env=env,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        e2e.esperar(f"http://127.0.0.1:{puerto}/salud")
        from servicio import seguridad
        from servicio.cafeteria.operacion import Nucleo
        from servicio.core.permisos import cargar_actor
        with psycopg.connect(url_db(base), autocommit=True) as c:
            c.execute("INSERT INTO empresas VALUES (%s, '76000009-7', 'Fadwa contrato (sintética)') ON CONFLICT DO NOTHING", (emp,))
            c.execute("INSERT INTO unidades_negocio VALUES (%s, 'CAFETERIA', 'Cafetería Fadwa') ON CONFLICT DO NOTHING", (emp,))
            c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES (%s, 'CENTRO', 'CAFETERIA', 'Local Centro', true) ON CONFLICT DO NOTHING", (emp,))
            c.execute("INSERT INTO insumos VALUES (%s, 'cafe', 'Café', 'g', 30) ON CONFLICT DO NOTHING", (emp,))
            c.execute("INSERT INTO mesas VALUES (%s, 'CENTRO', 'M1', 'Mesa 1'), (%s, 'CENTRO', 'M2', 'Mesa 2') ON CONFLICT DO NOTHING", (emp, emp))
            ger = seguridad.crear_usuario(c, emp, "gerente-contrato", "gerencia", "clave-contrato-456")
            c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, NULL, 'gerencia')", (ger, emp))
            n, actor = Nucleo(c), cargar_actor(c, ger)
            n.publicar_producto(actor, emp, "espresso", "Espresso", 2200, "barra", {"cafe": 9}, ["CENTRO"])
            n.publicar_producto(actor, emp, "turco", "Café turco", 2500, "barra", {"cafe": 9}, ["CENTRO"])
            n.publicar_producto(actor, emp, "falafel", "Falafel", 4500, "cocina", {"cafe": 1}, ["CENTRO"])
            n.publicar_producto(actor, emp, "agotado", "Postre agotado", 3000, "vitrina", {"cafe": 1}, ["CENTRO"])
            from servicio.public import mesa_qr
            qr1 = mesa_qr.emitir(n, SECRETO_QR, actor, emp, "CENTRO", "M1")
            qr2 = mesa_qr.emitir(n, SECRETO_QR, actor, emp, "CENTRO", "M2")
            n.publicar_catalogo_publico(actor, emp, "CENTRO", "contrato")
            c.execute("UPDATE carta_sucursal SET disponible = false WHERE producto_id = 'agotado'")
            n.publicar_producto(actor, emp, "nuevo", "Producto sin publicar", 1000, "barra", {"cafe": 1}, ["CENTRO"])

        base_url = f"http://127.0.0.1:{puerto}/api/v1/public"
        auth = {"Authorization": f"Bearer {token}"}
        capturas = {}

        def capturar(nombre, status, cuerpo, **extra):
            capturas[nombre] = {"status": status, "body": sanear(cuerpo), **extra}

        st, h, b = llamar("GET", base_url + "/catalog", headers=auth)
        capturar("catalog", st, b, etag_presente=bool(h.get("etag")))
        st2, _, b2 = llamar("GET", base_url + "/catalog", headers={**auth, "If-None-Match": h["etag"]})
        capturar("catalog_304", st2, b2)
        st, _, b = llamar("GET", base_url + "/categories", headers=auth)
        capturar("categories", st, b)
        st, _, b = llamar("GET", base_url + "/availability", headers=auth)
        capturar("availability", st, b)
        st, _, b = llamar("GET", base_url + "/catalog")
        capturar("catalog_401", st, b)
        cuerpo = {"items": [{"id": "espresso", "quantity": 2}, {"id": "falafel", "quantity": 1}], "name": "Ana"}
        clave = "contrato-" + uuid.uuid4().hex
        st, _, b = llamar("POST", base_url + "/orders", cuerpo, {**auth, "Idempotency-Key": clave})
        capturar("order_202", st, b)
        if "orderToken" not in (b or {}):
            raise SystemExit(f"pedido real fallo: HTTP {st} {b}")
        orden = b["orderToken"]
        st, _, b = llamar("POST", base_url + "/orders", {"items": [{"id": "espresso", "quantity": 3}]}, {**auth, "Idempotency-Key": clave})
        capturar("order_409", st, b)
        st, _, b = llamar("POST", base_url + "/orders", {"items": [{"id": "agotado", "quantity": 1}]}, {**auth, "Idempotency-Key": "c-" + uuid.uuid4().hex})
        capturar("order_422", st, b)
        st, _, b = llamar("POST", base_url + "/orders", {"items": [{"id": "espresso", "quantity": 1}], "email": "a@b.cl"}, {**auth, "Idempotency-Key": "c-" + uuid.uuid4().hex})
        capturar("order_422_pii", st, b)
        # --- QR de mesa firmado y PIN (ADR-0020)
        item = {"items": [{"id": "espresso", "quantity": 1}]}
        k = lambda: {**auth, "Idempotency-Key": "c-" + uuid.uuid4().hex}
        st, _, b = llamar("POST", base_url + "/orders", {**item, "mesaToken": qr1["token"], "mesaPin": qr1["pin"]}, k())
        capturar("order_202_mesa", st, b)
        st, _, b = llamar("POST", base_url + "/orders", {**item, "mesaToken": qr1["token"], "mesaPin": qr1["pin"]}, k())
        capturar("order_409_mesa_ocupada", st, b)
        st, _, b = llamar("POST", base_url + "/orders", {**item, "mesaToken": qr2["token"][:-3] + "AAA", "mesaPin": qr2["pin"]}, k())
        capturar("order_422_qr_invalido", st, b)
        malo = "0000" if qr2["pin"] != "0000" else "1111"
        st, _, b = llamar("POST", base_url + "/orders", {**item, "mesaToken": qr2["token"], "mesaPin": malo}, k())
        capturar("order_422_pin_incorrecto", st, b)
        for _ in range(4):
            st, _, b = llamar("POST", base_url + "/orders", {**item, "mesaToken": qr2["token"], "mesaPin": malo}, k())
        capturar("order_429_mesa_bloqueada", st, b)
        st, _, b = llamar("POST", base_url + "/orders", {**item, "mesaId": "M1"}, k())
        capturar("order_422_mesa_en_claro", st, b)
        st, _, b = llamar("GET", base_url + f"/orders/{orden}", headers=auth)
        capturar("order_status", st, b)
        st, _, b = llamar("GET", base_url + "/orders/inventado", headers=auth)
        capturar("order_404", st, b)

        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
        spec = yaml.safe_load((ROOT / "contracts" / "public-api.yaml").read_text(encoding="utf-8"))
        spec["x-pinned"] = {"source": "fadwa-platform contracts/public-api.yaml", "platformCommit": sha,
                            "version": spec["info"]["version"]}
        (destino / "platform-public-api.json").write_text(
            json.dumps(spec, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
        for nombre, captura in capturas.items():
            captura["origen"] = "respuesta HTTP real de platform; solo se sanearon orderToken y createdAt"
            (destino / "fixtures" / f"{nombre}.json").write_text(
                json.dumps(captura, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
        print(f"contrato {spec['info']['version']} @ {sha}; fixtures: {', '.join(capturas)}")
        return 0
    finally:
        proceso.terminate()
        try:
            proceso.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proceso.kill()
        with psycopg.connect(url_db("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{base}" WITH (FORCE)')


if __name__ == "__main__":
    sys.exit(main())
