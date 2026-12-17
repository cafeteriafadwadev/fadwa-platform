"""Demo local de caja y cocina con datos SINTÉTICOS (nunca productivos).

Uso:
    DEMO_PG=postgresql://usuario:clave@127.0.0.1:5432/postgres python scripts/demo_local.py

Crea (si no existe) la base `fadwa_demo` en ese servidor, aplica migraciones,
carga una sucursal con mesas y carta de ejemplo y deja el servicio en
http://127.0.0.1:8000. El front se levanta aparte con
`BACKEND_URL=http://127.0.0.1:8000 npm run dev` en `frontend/`.

Usuarios de demo (clave DEMO_CLAVE): cajera, cocina, bodega, administra, compras y gerente. `administra` usa
verificación en dos pasos con el secreto sintético DEMO_TOTP: el código del momento se obtiene con
`python -c "from servicio import totp; print(totp.codigo('<DEMO_TOTP>'))"`.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

EMP = "EMP-FADWA-DEMO"
BASE = os.environ.get("DEMO_BASE", "fadwa_demo")  # otra base = otra demo aislada (p. ej. para capturas del manual)
PUERTO = int(os.environ.get("DEMO_PORT", "8000"))
# Clave y secreto TOTP de la demo: salen del .env universal (DEMO_CLAVE, DEMO_TOTP); estos valores solo son el respaldo
# sintético si el .env no los define. Son de la base local de demo, nunca reales.
from servicio import entorno as _entorno  # noqa: E402

_entorno.cargar(solo=("DEMO_CLAVE", "DEMO_TOTP"))
DEMO_CLAVE = os.environ.get("DEMO_CLAVE") or "demo-local-fadwa-sintetica"
DEMO_TOTP = os.environ.get("DEMO_TOTP") or "KRSXG5CEMVWW6RTBMR3WCVDFON2A2345"
# Secreto de firma de los QR de mesa (ADR-0020): MESA_QR_SECRET del .env o, solo en la demo, uno derivado de DEMO_CLAVE
# (estable entre reinicios para que los QR impresos sigan valiendo). En producción se define MESA_QR_SECRET de verdad.
import hashlib as _hashlib  # noqa: E402

QR_SECRET = os.environ.get("MESA_QR_SECRET") or _hashlib.sha256(("fadwa-demo-qr|" + DEMO_CLAVE).encode()).hexdigest()

CARTA = [  # (id, nombre, precio, estación, receta en unidades del insumo)
    ("espresso", "Espresso", 2200, "barra", {"cafe": 9}),
    ("capuccino", "Capuccino", 3200, "barra", {"cafe": 9, "leche": 150}),
    ("jugo", "Jugo natural", 3500, "barra", {"fruta": 300}),
    ("sandwich", "Sándwich de pollo", 5900, "cocina", {"pan": 1, "pollo": 120}),
    ("tostadas", "Tostadas con palta", 4200, "cocina", {"pan": 2, "palta": 80}),
    ("pie", "Pie de limón", 3300, "vitrina", {"pie": 1}),
]
INSUMOS = [("cafe", "Café en grano", "g"), ("leche", "Leche", "ml"), ("fruta", "Fruta", "g"), ("pan", "Pan", "u"),
           ("pollo", "Pollo", "g"), ("palta", "Palta", "g"), ("pie", "Pie de limón", "porcion")]


def _url(servidor: str, nombre: str) -> str:
    p = urlsplit(servidor)
    return urlunsplit((p.scheme, p.netloc, "/" + nombre, "", ""))


def main() -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from servicio import entorno

    entorno.cargar()  # .env universal del workspace (DEMO_*, DEMO_PG); no pisa variables reales
    servidor = os.environ.get("DEMO_PG")
    if not servidor:
        sys.exit("Define DEMO_PG con la URL de un PostgreSQL local (no productivo).")
    host = urlsplit(servidor).hostname
    if host not in ("127.0.0.1", "localhost", "::1"):
        sys.exit("La demo solo corre contra un PostgreSQL local.")
    with psycopg.connect(_url(servidor, "postgres"), autocommit=True) as admin:
        if not admin.execute("SELECT 1 FROM pg_database WHERE datname = %s", (BASE,)).fetchone():
            admin.execute(f'CREATE DATABASE "{BASE}"')

    os.environ.setdefault("MESA_QR_SECRET", QR_SECRET)
    os.environ.update(DATABASE_URL=_url(servidor, BASE), ADMIN_USUARIO="admin-demo", ADMIN_CLAVE=DEMO_CLAVE + "-admin",
                      EMPRESA_ID=EMP, EMPRESA_NOMBRE="Fadwa demo", EMPRESA_ES_SINTETICA="1")
    from fastapi.testclient import TestClient
    import uvicorn

    from servicio import seguridad
    from servicio.aplicacion import crear_app
    from servicio.cafeteria.operacion import Nucleo
    from servicio.configuracion import cargar_desde_entorno
    from servicio.core.permisos import cargar_actor

    app = crear_app(configuracion=cargar_desde_entorno())
    TestClient(app).get("/salud")  # aplica migraciones

    with psycopg.connect(_url(servidor, BASE), autocommit=True) as c:
        if not c.execute("SELECT 1 FROM empresas WHERE id = %s", (EMP,)).fetchone():
            with c.transaction():  # todo o nada
                c.execute("INSERT INTO empresas VALUES (%s, '76000009-7', 'Fadwa demo (sintética)')", (EMP,))
                c.execute("INSERT INTO unidades_negocio VALUES (%s, 'CAFETERIA', 'Cafetería Fadwa')", (EMP,))
                c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES "
                          "(%s, 'CENTRO', 'CAFETERIA', 'Local Centro', true)", (EMP,))
                for i in range(1, 9):
                    c.execute("INSERT INTO mesas VALUES (%s, 'CENTRO', %s, %s)", (EMP, f"M{i}", f"Mesa {i}"))
                for insumo, nombre, unidad in INSUMOS:
                    c.execute("INSERT INTO insumos VALUES (%s, %s, %s, %s, 30)", (EMP, insumo, nombre, unidad))
                ids = {}
                for usuario, rol in (("cajera", "caja"), ("cocina", "produccion"), ("carta-demo", "gerencia")):
                    ids[usuario] = seguridad.crear_usuario(c, EMP, usuario, "caja", DEMO_CLAVE)
                    c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, %s, %s)",
                              (ids[usuario], EMP, None if rol == "gerencia" else "CENTRO", rol))
                gerente = cargar_actor(c, ids["carta-demo"])
                for pid, nombre, precio, estacion, receta in CARTA:
                    Nucleo(c).publicar_producto(gerente, EMP, pid, nombre, precio, estacion, receta, ["CENTRO"])
            print("Datos de demo cargados.")
        if not c.execute("SELECT 1 FROM membresias WHERE empresa_id = %s AND rol = 'bodega'", (EMP,)).fetchone():
            with c.transaction():  # Incremento 2: bodega y un proveedor sintético
                bodega = seguridad.crear_usuario(c, EMP, "bodega", "caja", DEMO_CLAVE)
                c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, 'CENTRO', 'bodega')",
                          (bodega, EMP))
                c.execute("INSERT INTO proveedores (empresa_id, id, rut, razon_social) VALUES "
                          "(%s, 'PRV-DEMO', '76.543.210-3', 'Distribuidora Sintética')", (EMP,))
            print("Datos de bodega cargados.")
        if not c.execute("SELECT 1 FROM membresias WHERE empresa_id = %s AND rol = 'administracion'", (EMP,)).fetchone():
            with c.transaction():  # administración con dos pasos (sus pantallas lo exigen)
                admin = seguridad.crear_usuario(c, EMP, "administra", "caja", DEMO_CLAVE)
                c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, NULL, 'administracion')",
                          (admin, EMP))
                c.execute("UPDATE usuarios SET totp_secreto = %s, totp_activado = true WHERE id = %s", (DEMO_TOTP, admin))
            print("Usuario de administración cargado.")
        if not c.execute("SELECT 1 FROM membresias WHERE empresa_id = %s AND rol = 'compras'", (EMP,)).fetchone():
            with c.transaction():  # encargado de compras (ficticio), también con dos pasos
                compras = seguridad.crear_usuario(c, EMP, "compras", "caja", DEMO_CLAVE)
                c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, NULL, 'compras')",
                          (compras, EMP))
                c.execute("UPDATE usuarios SET totp_secreto = %s, totp_activado = true WHERE id = %s", (DEMO_TOTP, compras))
            print("Usuario de compras cargado.")
        if not c.execute("SELECT 1 FROM usuarios WHERE empresa_id = %s AND nombre = 'gerente'", (EMP,)).fetchone():
            with c.transaction():  # gerencia ficticia (reabre días cerrados), con dos pasos
                gerente = seguridad.crear_usuario(c, EMP, "gerente", "caja", DEMO_CLAVE)
                c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, NULL, 'gerencia')",
                          (gerente, EMP))
                c.execute("UPDATE usuarios SET totp_secreto = %s, totp_activado = true WHERE id = %s", (DEMO_TOTP, gerente))
            print("Usuario de gerencia cargado.")
        if not c.execute("SELECT 1 FROM usuarios WHERE empresa_id = %s AND nombre = 'supervisora'", (EMP,)).fetchone():
            with c.transaction():  # supervisora ficticia del local (RF-071): corrige importes y cantidades, con dos pasos
                sup = seguridad.crear_usuario(c, EMP, "supervisora", "caja", DEMO_CLAVE)
                c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, 'CENTRO', 'supervisor')",
                          (sup, EMP))
                c.execute("UPDATE usuarios SET totp_secreto = %s, totp_activado = true WHERE id = %s", (DEMO_TOTP, sup))
            print("Usuario de supervisión cargado.")
        if not c.execute("SELECT 1 FROM precios_mercado WHERE empresa_id = %s", (EMP,)).fetchone():
            # RF-075: estudio de mercado de Chillán (precios públicos de góndola, specs/referencias), solo para los insumos de la demo.
            import csv

            from servicio.cafeteria.precios import Precios
            equivalencias = {"leche entera": "leche", "cafe en grano": "cafe", "pechuga pollo deshuesada": "pollo", "palta hass": "palta"}
            estudio = Path(__file__).resolve().parent.parent / "specs" / "referencias" / "precios-mercado-chillan-2026-12-02.csv"
            with estudio.open(encoding="utf-8") as archivo:
                filas = [{**f, "insumo_id": equivalencias[f["insumo"]]} for f in csv.DictReader(archivo) if f["insumo"] in equivalencias]
            gerente = c.execute("SELECT id FROM usuarios WHERE empresa_id = %s AND nombre = 'gerente'", (EMP,)).fetchone()
            if gerente:
                r = Precios(c).importar_referencias(cargar_actor(c, gerente[0]), EMP, "CENTRO", filas)
                print(f"Precios de mercado de Chillán cargados: {r['cargadas']}.")
    with psycopg.connect(_url(servidor, BASE), autocommit=True) as c:
        # RF-010: la landing solo ve una revisión publicada. Idempotente: sin cambios devuelve la misma revisión.
        gerente_carta = c.execute("SELECT id FROM usuarios WHERE empresa_id = %s AND nombre = 'carta-demo'", (EMP,)).fetchone()
        if gerente_carta:
            r = Nucleo(c).publicar_catalogo_publico(cargar_actor(c, gerente_carta[0]), EMP, "CENTRO", "demo local")
            print(f"Carta pública: revisión {r['revision']} ({'nueva' if r['cambio'] else 'sin cambios'}).")
    print(f"Servicio en http://127.0.0.1:{PUERTO} · usuarios: cajera, cocina, bodega, administra, compras, gerente, supervisora")
    uvicorn.run(app, host="127.0.0.1", port=PUERTO)


if __name__ == "__main__":
    main()
