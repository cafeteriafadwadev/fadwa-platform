"""RF-001 (SDD-19 CA-19.01): cinco sociedades, dos unidades de Herencia; una sociedad sin POS usa Compras.

Con base: corren si DATABASE_URL_TEST apunta a un servidor PostgreSQL; crean una base temporal y la borran.
"""
import os
import unittest
import uuid
from urllib.parse import urlsplit, urlunsplit

import psycopg

from servicio import core_perimetro, documento
from servicio.perimetro import COMPRAS, POS, ruta_de_compras

URL_SERVIDOR = os.environ.get("DATABASE_URL_TEST")


def rut(cuerpo: int) -> str:
    return f"{cuerpo}-{documento.digito_verificador(cuerpo)}"


class ReglaDeComprasTest(unittest.TestCase):
    def test_pos_si_alguna_unidad_activa_tiene_pos_si_no_compras(self):
        self.assertEqual(ruta_de_compras([]), COMPRAS)
        self.assertEqual(ruta_de_compras([{"activa": True, "tiene_pos": False}]), COMPRAS)
        self.assertEqual(ruta_de_compras([{"activa": True, "tiene_pos": False}, {"activa": True, "tiene_pos": True}]), POS)
        self.assertEqual(ruta_de_compras([{"activa": False, "tiene_pos": True}]), COMPRAS)  # el POS de una unidad inactiva no cuenta

    def test_el_simulador_declara_cinco_sociedades_y_dos_unidades_de_herencia(self):
        self.assertEqual(len(core_perimetro.SOCIEDADES_SIMULADAS), 5)
        herencia = [s for s in core_perimetro.SOCIEDADES_SIMULADAS if s[0] == "EMP-SIM-HERENCIA"][0]
        self.assertEqual(len(herencia[3]), 2)
        for _, cuerpo, razon, _ in core_perimetro.SOCIEDADES_SIMULADAS:
            self.assertIn("simulad", razon)  # nada sintético puede confundirse con un dato real
            documento.normalizar_rut(f"{cuerpo}-{documento.digito_verificador(cuerpo)}")  # RUT con dígito válido

    def test_el_modo_por_defecto_es_simulado_y_un_valor_raro_no_activa_el_core(self):
        previo = os.environ.pop("PERIMETRO_MODO", None)
        try:
            self.assertEqual(core_perimetro.modo(), "simulado")
            os.environ["PERIMETRO_MODO"] = "producción-hotel"
            self.assertEqual(core_perimetro.modo(), "simulado")
            os.environ["PERIMETRO_MODO"] = "CORE"
            self.assertEqual(core_perimetro.modo(), "core")
        finally:
            os.environ.pop("PERIMETRO_MODO", None)
            if previo is not None:
                os.environ["PERIMETRO_MODO"] = previo


def _url_en(base: str, nombre: str) -> str:
    p = urlsplit(base)
    return urlunsplit((p.scheme, p.netloc, "/" + nombre, "", ""))


@unittest.skipUnless(URL_SERVIDOR, "define DATABASE_URL_TEST (servidor PostgreSQL) para estas pruebas")
class PerimetroHttpTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from fastapi.testclient import TestClient

        from servicio import seguridad
        from servicio.aplicacion import crear_app
        from servicio.configuracion import cargar_desde_entorno

        cls.nombre_db = f"fadwa_per_{uuid.uuid4().hex[:8]}_test"
        with psycopg.connect(_url_en(URL_SERVIDOR, "postgres"), autocommit=True) as admin:
            admin.execute(f'CREATE DATABASE "{cls.nombre_db}"')
        cls.url = _url_en(URL_SERVIDOR, cls.nombre_db)
        cls._env = {k: os.environ.get(k) for k in ("DATABASE_URL", "ADMIN_USUARIO", "ADMIN_CLAVE", "EMPRESA_ID",
                                                   "EMPRESA_NOMBRE", "EMPRESA_ES_SINTETICA", "PERIMETRO_MODO")}
        os.environ.pop("PERIMETRO_MODO", None)
        os.environ.update(DATABASE_URL=cls.url, ADMIN_USUARIO="admin", ADMIN_CLAVE="clave-de-prueba-larga-1",
                          EMPRESA_ID="EMP-SIM-FADWA", EMPRESA_NOMBRE="Fadwa test", EMPRESA_ES_SINTETICA="1")
        cls.app = crear_app(configuracion=cargar_desde_entorno())
        with psycopg.connect(cls.url) as c:
            seguridad.crear_usuario(c, "EMP-SIM-FADWA", "cajera", "caja", "clave-cajera-larga-1")
            seguridad.crear_usuario(c, "EMP-SIM-FADWA", "duena", "dueno", "clave-duena-larga-1")
            c.commit()

        def sesion(usuario, clave):
            cl = TestClient(cls.app)
            r = cl.post("/sesion", json={"usuario": usuario, "clave": clave})
            assert r.status_code == 200, r.text
            return cl

        cls.admin = sesion("admin", "clave-de-prueba-larga-1")
        cls.caja = sesion("cajera", "clave-cajera-larga-1")
        cls.dueno = sesion("duena", "clave-duena-larga-1")
        cls.anonimo = TestClient(cls.app)

    @classmethod
    def tearDownClass(cls):
        for k, v in cls._env.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        with psycopg.connect(_url_en(URL_SERVIDOR, "postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{cls.nombre_db}" WITH (FORCE)')

    def por_id(self, sociedades):
        return {s["id"]: s for s in sociedades}

    def test_01_sin_sembrar_el_perimetro_esta_vacio_y_se_declara_simulado(self):
        r = self.admin.get("/perimetro").json()
        self.assertEqual((r["modo"], r["integrado"], r["sociedades"]), ("simulado", False, []))
        self.assertEqual(self.admin.get("/readiness").json()["perimetro"], "simulado")

    def test_02_ca_19_01_cinco_sociedades_y_dos_unidades_de_herencia(self):
        r = self.admin.post("/perimetro/simulador/sembrar")
        self.assertEqual((r.status_code, r.json()), (200, {"sociedades_nuevas": 5, "unidades_nuevas": 5}))
        s = self.por_id(self.admin.get("/perimetro").json()["sociedades"])
        self.assertEqual(len(s), 5)
        self.assertEqual({u["nombre"] for u in s["EMP-SIM-HERENCIA"]["unidades"]}, {"Hotel (simulado)", "Cafetería (simulada)"})
        self.assertTrue(all(x["origen"] == "simulador" for x in s.values()))

    def test_03_una_sociedad_sin_pos_usa_compras(self):
        s = self.por_id(self.admin.get("/perimetro").json()["sociedades"])
        self.assertEqual(s["EMP-SIM-HERENCIA"]["ruta_compras"], POS)
        self.assertEqual(s["EMP-SIM-FADWA"]["ruta_compras"], POS)
        for sin_pos in ("EMP-SIM-INMOBILIARIA", "EMP-SIM-CONSTRUCTORA", "EMP-SIM-HOLDING"):
            self.assertEqual(s[sin_pos]["ruta_compras"], COMPRAS, sin_pos)
        self.assertEqual(s["EMP-SIM-HOLDING"]["unidades"], [])
        self.assertEqual({u["ruta_compras"] for u in s["EMP-SIM-INMOBILIARIA"]["unidades"]}, {COMPRAS})

    def test_04_sembrar_otra_vez_no_duplica(self):
        r = self.admin.post("/perimetro/simulador/sembrar").json()
        self.assertEqual(r, {"sociedades_nuevas": 0, "unidades_nuevas": 0})
        self.assertEqual(len(self.admin.get("/perimetro").json()["sociedades"]), 5)

    def test_05_alta_manual_y_la_ruta_cambia_al_agregar_una_unidad_con_pos(self):
        r = self.admin.post("/perimetro/sociedades", json={"id": "EMP-SIM-NUEVA", "rut": rut(77100099), "razon_social": "Nueva (simulada) SpA"})
        self.assertEqual(r.status_code, 201)
        ruta = lambda: self.por_id(self.admin.get("/perimetro").json()["sociedades"])["EMP-SIM-NUEVA"]["ruta_compras"]
        self.assertEqual(ruta(), COMPRAS)  # sin unidades
        self.assertEqual(self.admin.post("/perimetro/sociedades/EMP-SIM-NUEVA/unidades", json={"nombre": "Bodega", "tiene_pos": False}).status_code, 201)
        self.assertEqual(ruta(), COMPRAS)
        self.assertEqual(self.admin.post("/perimetro/sociedades/EMP-SIM-NUEVA/unidades", json={"nombre": "Local", "tiene_pos": True}).status_code, 201)
        self.assertEqual(ruta(), POS)

    def test_06_validaciones_y_conflictos(self):
        alta = lambda **c: self.admin.post("/perimetro/sociedades", json={"id": "EMP-SIM-X", "rut": rut(77100098), "razon_social": "X SpA", **c})
        self.assertEqual(alta(rut="76000001-0" if documento.digito_verificador(76000001) != "0" else "76000001-1").status_code, 422)
        self.assertEqual(alta(id="minuscula").status_code, 422)
        self.assertEqual(alta(razon_social=" ").status_code, 422)
        self.assertEqual(alta(id="EMP-SIM-FADWA").status_code, 409)  # id repetido
        self.assertEqual(alta(rut=rut(77100002)).status_code, 409)  # RUT repetido (el de Fadwa simulada)
        u = lambda sid, **c: self.admin.post(f"/perimetro/sociedades/{sid}/unidades", json={"nombre": "Local 2", "tiene_pos": True, **c})
        self.assertEqual(u("NO-EXISTE").status_code, 404)
        self.assertEqual(u("EMP-SIM-NUEVA", nombre="Local").status_code, 409)  # nombre repetido en la sociedad
        self.assertEqual(u("EMP-SIM-NUEVA", nombre="a").status_code, 422)
        self.assertEqual(u("EMP-SIM-NUEVA", tiene_pos="si").status_code, 422)

    def test_07_la_base_tambien_protege_los_datos(self):
        with psycopg.connect(self.url) as c:
            with self.assertRaises(psycopg.errors.CheckViolation):
                c.execute("INSERT INTO sociedades (id, rut, razon_social, origen) VALUES ('mal id', '1-9', 'X', 'simulador')")
            c.rollback()
            with self.assertRaises(psycopg.errors.CheckViolation):
                c.execute("INSERT INTO sociedades (id, rut, razon_social, origen) VALUES ('EMP-OK', '1-9', 'XX', 'hotel')")
            c.rollback()
            with self.assertRaises(psycopg.errors.ForeignKeyViolation):
                c.execute("INSERT INTO unidades (id, sociedad_id, nombre, origen) VALUES ('U1', 'NO-EXISTE', 'Algo', 'simulador')")

    def test_08_permisos_la_caja_solo_ve_su_sociedad_y_no_escribe(self):
        s = self.caja.get("/perimetro").json()["sociedades"]
        self.assertEqual([x["id"] for x in s], ["EMP-SIM-FADWA"])
        self.assertEqual(len(self.dueno.get("/perimetro").json()["sociedades"]), 6)  # el dueño ve el grupo
        for cliente in (self.caja, self.dueno):
            self.assertEqual(cliente.post("/perimetro/simulador/sembrar").status_code, 403)
            self.assertEqual(cliente.post("/perimetro/sociedades", json={"id": "EMP-SIM-Z", "rut": rut(77100097), "razon_social": "Z SpA"}).status_code, 403)
            self.assertEqual(cliente.post("/perimetro/sociedades/EMP-SIM-FADWA/unidades", json={"nombre": "Otra", "tiene_pos": True}).status_code, 403)
        self.assertEqual(self.anonimo.get("/perimetro").status_code, 401)
        self.assertEqual(self.anonimo.post("/perimetro/simulador/sembrar").status_code, 401)

    def test_09_con_el_core_real_sin_contrato_todo_responde_503(self):
        os.environ["PERIMETRO_MODO"] = "core"
        try:
            self.assertEqual(self.admin.get("/perimetro").status_code, 503)
            self.assertEqual(self.admin.post("/perimetro/simulador/sembrar").status_code, 503)
            self.assertEqual(self.admin.post("/perimetro/sociedades", json={"id": "EMP-CORE", "rut": rut(77100096), "razon_social": "Core SpA"}).status_code, 503)
            self.assertEqual(self.admin.post("/perimetro/sociedades/EMP-SIM-FADWA/unidades", json={"nombre": "Otra", "tiene_pos": True}).status_code, 503)
            e = self.admin.get("/perimetro/estado").json()
            self.assertEqual((e["modo"], e["integrado"]), ("core", False))
            self.assertIn("no configurado", e["detalle"])
        finally:
            os.environ.pop("PERIMETRO_MODO", None)

    def test_10_los_cambios_quedan_auditados(self):
        with psycopg.connect(self.url) as c:
            acciones = {x[0] for x in c.execute("SELECT accion FROM auditoria WHERE accion LIKE 'perimetro%'").fetchall()}
        self.assertEqual(acciones, {"perimetro_sembrar_simulador", "perimetro_sociedad_alta", "perimetro_unidad_alta"})


if __name__ == "__main__":
    unittest.main()
