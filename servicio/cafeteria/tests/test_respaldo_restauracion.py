"""RF-062 · SDD-06/SDD-19 (CP-06.05, CA-19.07) · ensayo automatizado de respaldo y restauración sobre PostgreSQL.

Crea una base con ventas liquidadas, salidas de kardex, turno y cierre diario; genera un respaldo lógico real
(`pg_dump`), restaura sobre una base vacía (`psql`) y concilia fila por fila y peso por peso ambos estados.
"""
from __future__ import annotations

import os
import shutil
import uuid
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest

from servicio.cafeteria import respaldo
from servicio.cafeteria.abastecimiento import Abastecimiento
from servicio.cafeteria.caja import Caja
from servicio.core.permisos import cargar_actor
from servicio.migracion import aplicar_migraciones

URL_SERVIDOR = os.environ.get("DATABASE_URL_TEST")
pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)"),
    pytest.mark.skipif(not (shutil.which("pg_dump") and shutil.which("psql")), reason="requiere pg_dump y psql"),
]


def _url(nombre: str) -> str:
    p = urlsplit(URL_SERVIDOR)
    return urlunsplit((p.scheme, p.netloc, "/" + nombre, "", ""))


@pytest.mark.rf("RF-062", "CP-06.05", "CA-19.07")
def test_cp_06_05_respaldo_y_restauracion_conservan_ventas_kardex_y_cierre_diario(tmp_path):
    origen = f"fadwa_bkp_src_{uuid.uuid4().hex[:8]}_test"
    destino = f"fadwa_bkp_dst_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{origen}"')
        admin.execute(f'CREATE DATABASE "{destino}"')
    try:
        aplicar_migraciones(_url(origen))
        emp, suc = "EMP-BKP", "SUC-BKP"
        with psycopg.connect(_url(origen), autocommit=True) as c:
            c.execute("INSERT INTO empresas (id, rut, razon_social) VALUES (%s, '76000019-4', 'Fadwa Respaldo')", (emp,))
            c.execute("INSERT INTO unidades_negocio VALUES (%s, 'CAFETERIA', 'Cafetería')", (emp,))
            c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES (%s, %s, 'CAFETERIA', 'Local BKP', true)", (emp, suc))
            c.execute("INSERT INTO mesas VALUES (%s, %s, 'M1', 'Mesa 1')", (emp, suc))
            c.execute("INSERT INTO insumos VALUES (%s, 'cafe', 'Café', 'g', 30)", (emp,))
            c.execute("UPDATE insumos SET se_guarda_en_bodega = false WHERE empresa_id = %s", (emp,))
            for uid, rol, s in (("u-ger", "gerencia", None), ("u-adm", "administracion", None), ("u-caja", "caja", suc), ("u-bod", "bodega", suc)):
                c.execute("INSERT INTO usuarios (id, empresa_id, nombre, rol, clave_hash) VALUES (%s, %s, %s, 'caja', 'x')", (uid, emp, uid))
                c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, %s, %s)", (uid, emp, s, rol))
            ger, adm, caja_a, bod = [cargar_actor(c, u) for u in ("u-ger", "u-adm", "u-caja", "u-bod")]
            from servicio import documento
            from servicio.cafeteria import lotes

            abast = Abastecimiento(c)
            rut_valido = f"76000001-{documento.digito_verificador(76000001)}"
            prv = abast.registrar_proveedor(adm, emp, rut_valido, "Tostador Sintético")["proveedor_id"]
            abast.registrar_recepcion(bod, emp, suc, prv, [{"insumo_id": "cafe", "recibida": 100, "costo_unitario_clp": 30}])
            cj = Caja(c)
            cj.publicar_producto(ger, emp, "espresso", "Espresso", 3000, "barra", {"cafe": 18}, [suc])
            turno = cj.abrir_turno(caja_a, emp, suc, 20000, clave=uuid.uuid4().hex)
            cta = cj.abrir_cuenta(caja_a, emp, suc, "ordinaria", mesa_id="M1", clave=uuid.uuid4().hex)["cuenta_id"]
            cj.agregar_lineas(caja_a, emp, cta, [{"producto_id": "espresso", "cantidad": 2}], clave=uuid.uuid4().hex)
            cj.registrar_pago(caja_a, emp, cta, "efectivo", 6000, f"ef-{uuid.uuid4().hex}", clave=uuid.uuid4().hex)
            cj.cerrar_turno(caja_a, emp, turno["turno_id"], {"20000": 1, "5000": 1, "1000": 1}, clave=uuid.uuid4().hex)
            cj.cerrar_dia(adm, emp, suc, lotes.hoy(), clave=uuid.uuid4().hex)

        foto_origen = respaldo.fotografiar_estado(_url(origen))
        assert foto_origen["cuentas_total_clp"] == 6000
        assert foto_origen["pagos_aplicado_clp"] == 6000
        assert foto_origen["salidas_count"] == 2
        assert foto_origen["cierres_diarios_count"] == 1

        archivo = tmp_path / "punto_control.sql"
        meta = respaldo.respaldar_sql(_url(origen), archivo)
        assert meta["bytes"] > 1000 and len(meta["sha256"]) == 64

        respaldo.restaurar_sql(_url(destino), archivo)
        foto_destino = respaldo.fotografiar_estado(_url(destino))
        assert foto_destino == foto_origen
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{origen}" WITH (FORCE)')
            admin.execute(f'DROP DATABASE IF EXISTS "{destino}" WITH (FORCE)')


def test_sanitizar_sql_compatible_pg16_quita_transaction_timeout():
    """pg_dump 17+ emite SET transaction_timeout; PG 16 lo rechaza."""
    crudo = (
        "SET transaction_timeout = 0;\n"
        "SET SESSION transaction_timeout = 0;\n"
        "SET client_encoding = 'UTF8';\n"
        "SELECT 1;\n"
    )
    limpio = respaldo.sanitizar_sql_compatible_pg16(crudo)
    assert "transaction_timeout" not in limpio
    assert "SET client_encoding = 'UTF8';" in limpio
    assert "SELECT 1;" in limpio


@pytest.mark.rf("RF-062", "CP-06.05")
def test_restaurar_tolera_dump_con_transaction_timeout_pg17(tmp_path):
    """Restore defensivo: dumps externos con SET transaction_timeout no abortan en PG 16."""
    origen = f"fadwa_bkp_to_src_{uuid.uuid4().hex[:8]}_test"
    destino = f"fadwa_bkp_to_dst_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{origen}"')
        admin.execute(f'CREATE DATABASE "{destino}"')
    try:
        aplicar_migraciones(_url(origen))
        with psycopg.connect(_url(origen), autocommit=True) as c:
            c.execute("INSERT INTO empresas (id, rut, razon_social) VALUES ('EMP-TO', '76000029-1', 'TO')")
        archivo = tmp_path / "dump_pg17.sql"
        meta = respaldo.respaldar_sql(_url(origen), archivo)
        # Simula un dump crudo de pg_dump 17+ (sin pasar por sanitizar de respaldar_sql).
        contaminado = tmp_path / "dump_pg17_crudo.sql"
        contaminado.write_text(
            "SET transaction_timeout = 0;\n" + archivo.read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        assert "SET transaction_timeout" in contaminado.read_text(encoding="utf-8")
        respaldo.restaurar_sql(_url(destino), contaminado)
        with psycopg.connect(_url(destino)) as c:
            assert c.execute("SELECT id FROM empresas WHERE id = 'EMP-TO'").fetchone()[0] == "EMP-TO"
        assert meta["bytes"] > 100
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{origen}" WITH (FORCE)')
            admin.execute(f'DROP DATABASE IF EXISTS "{destino}" WITH (FORCE)')
