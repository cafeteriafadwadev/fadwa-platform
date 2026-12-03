"""Fidelización parametrizable: esquema, cálculo y flujo borrador -> publicación -> consumo por servicios.

Las pruebas con base corren solo si DATABASE_URL_TEST apunta a un servidor PostgreSQL; crean una base
temporal propia (nombre terminado en _test) y la borran al terminar.
"""
import copy
import os
import unittest
import uuid
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit

import psycopg

from servicio import fidelizacion as f

R = f.REGLAS_INICIALES
URL_SERVIDOR = os.environ.get("DATABASE_URL_TEST")


def con(**cambios):
    r = copy.deepcopy(R)
    r.update(cambios)
    return r


def fecha(texto):  # 2026-12-07 es lunes; 2026-12-09 es miércoles (hora de Chile ≈ UTC-3)
    return datetime.fromisoformat(texto).replace(tzinfo=timezone.utc)


class CalculoTest(unittest.TestCase):
    """Mismos ejemplos que documenta el club (README del sistema de puntos)."""

    def test_plata_5000_en_dia_normal_son_58(self):
        c = f.calcular_puntos_compra(R, 5000, "plata", fecha("2026-12-09T15:00:00"))
        self.assertEqual((c["puntos"], c["factor_dia"]), (58, 1))  # 50 x 1,15 = 57,5 -> 58

    def test_oro_en_lunes_son_130(self):
        c = f.calcular_puntos_compra(R, 5000, "oro", fecha("2026-12-07T15:00:00"))
        self.assertEqual((c["puntos"], c["factor_dia"]), (130, 2))

    def test_el_dia_se_mide_en_hora_de_chile_no_en_utc(self):
        # lunes 07 a las 01:00 UTC todavía es domingo 06 en Chile: sin doble puntos
        self.assertEqual(f.calcular_puntos_compra(R, 5000, "bronce", fecha("2026-12-07T01:00:00"))["factor_dia"], 1)
        # martes 08 a las 01:00 UTC es lunes 07 en Chile: doble
        self.assertEqual(f.calcular_puntos_compra(R, 5000, "bronce", fecha("2026-12-08T01:00:00"))["factor_dia"], 2)

    def test_medio_hacia_arriba_y_monto_bajo_el_minimo_da_cero(self):
        self.assertEqual(f.calcular_puntos_compra(R, 99, "oro", fecha("2026-12-09T15:00:00"))["puntos"], 0)
        # 30 x 1,15 = 34,5 -> 35 (el redondeo bancario de Python daría 34)
        self.assertEqual(f.calcular_puntos_compra(R, 3000, "plata", fecha("2026-12-09T15:00:00"))["puntos"], 35)

    def test_cambiar_las_reglas_cambia_el_resultado_sin_tocar_codigo(self):
        r = con(clp_por_punto=50, doble_puntos={"dias_semana": [], "factor": 2})
        self.assertEqual(f.calcular_puntos_compra(f.validar_reglas(r), 5000, "bronce", fecha("2026-12-07T15:00:00"))["puntos"], 100)

    def test_rechaza_monto_y_nivel_invalidos(self):
        for monto, nivel in ((0, "oro"), (-5, "oro"), (2_000_000, "oro"), (1000, "diamante")):
            with self.assertRaises(ValueError):
                f.calcular_puntos_compra(R, monto, nivel, fecha("2026-12-09T15:00:00"))

    def test_nivel_por_gasto(self):
        self.assertEqual(f.nivel_por_gasto(R, 59_999)["clave"], "bronce")
        self.assertEqual(f.nivel_por_gasto(R, 60_000)["clave"], "plata")
        self.assertEqual(f.nivel_por_gasto(R, 500_000)["clave"], "oro")


class EsquemaTest(unittest.TestCase):
    def test_los_valores_iniciales_son_validos_y_se_normalizan(self):
        self.assertEqual(f.validar_reglas(R)["niveles"][1]["multiplicador"], 1.15)

    def test_la_huella_es_estable_y_cambia_con_el_contenido(self):
        self.assertEqual(f.huella(R), f.huella(copy.deepcopy(R)))
        self.assertNotEqual(f.huella(R), f.huella(con(clp_por_punto=101)))

    def assertInvalida(self, reglas, fragmento):
        with self.assertRaises(f.ReglasInvalidas) as cm:
            f.validar_reglas(reglas)
        self.assertTrue(any(fragmento in x for x in cm.exception.errores), cm.exception.errores)

    def test_campo_desconocido_o_faltante(self):
        self.assertInvalida({**copy.deepcopy(R), "multiplicadr": 3}, "campo desconocido")
        r = copy.deepcopy(R)
        del r["bonos"]
        self.assertInvalida(r, "bonos: falta")
        self.assertInvalida("texto", "debe ser un objeto")

    def test_niveles(self):
        def nivel(**c):
            r = copy.deepcopy(R)
            r["niveles"][1].update(c)
            return r
        self.assertInvalida(nivel(gasto_minimo=0), "mayor que el del nivel anterior")
        self.assertInvalida(nivel(multiplicador=0), "multiplicador")
        self.assertInvalida(nivel(multiplicador=1.155), "multiplicador")
        self.assertInvalida(nivel(multiplicador=True), "multiplicador")
        self.assertInvalida(nivel(clave="Plata!"), "clave")
        self.assertInvalida(nivel(clave="bronce"), "repetida")
        r = copy.deepcopy(R)
        r["niveles"][0]["gasto_minimo"] = 10
        self.assertInvalida(r, "partir en 0")
        self.assertInvalida(con(niveles=[]), "niveles")

    def test_cupones_deben_referir_niveles_existentes(self):
        r = copy.deepcopy(R)
        r["cupones"]["bebida_mensual"]["niveles"] = ["platino"]
        self.assertInvalida(r, "niveles existentes")

    def test_numeros_y_zona(self):
        self.assertInvalida(con(zona_horaria="Mordor/Orodruin"), "zona_horaria")
        self.assertInvalida(con(clp_por_punto=0), "clp_por_punto")
        self.assertInvalida(con(meses_expiracion_puntos=True), "meses_expiracion_puntos")
        self.assertInvalida(con(doble_puntos={"dias_semana": [1, 1], "factor": 2}), "dias_semana")
        self.assertInvalida(con(doble_puntos={"dias_semana": [7], "factor": 2}), "dias_semana")
        self.assertInvalida(con(descuento_promocion={"porcentaje": 101, "dias_vigencia": 5}), "porcentaje")

    def test_catalogo(self):
        r = copy.deepcopy(R)
        r["catalogo"].append(dict(r["catalogo"][0]))
        self.assertInvalida(r, "repetido")
        r = copy.deepcopy(R)
        r["catalogo"][0]["puntos"] = 0
        self.assertInvalida(r, "puntos")

    def test_informa_todos_los_errores_juntos(self):
        with self.assertRaises(f.ReglasInvalidas) as cm:
            f.validar_reglas(con(clp_por_punto=0, ticket_promedio=0, zona_horaria="x"))
        self.assertGreaterEqual(len(cm.exception.errores), 3)


def _url_en(base: str, nombre: str) -> str:
    p = urlsplit(base)
    return urlunsplit((p.scheme, p.netloc, "/" + nombre, "", ""))


@unittest.skipUnless(URL_SERVIDOR, "define DATABASE_URL_TEST (servidor PostgreSQL) para estas pruebas")
class FlujoHttpTest(unittest.TestCase):
    TOKEN = "t" * 40

    @classmethod
    def setUpClass(cls):
        from fastapi.testclient import TestClient

        from servicio.aplicacion import crear_app
        from servicio.configuracion import cargar_desde_entorno

        cls.nombre_db = f"fadwa_fid_{uuid.uuid4().hex[:8]}_test"
        with psycopg.connect(_url_en(URL_SERVIDOR, "postgres"), autocommit=True) as admin:
            admin.execute(f'CREATE DATABASE "{cls.nombre_db}"')
        cls.url = _url_en(URL_SERVIDOR, cls.nombre_db)
        cls._env = {k: os.environ.get(k) for k in ("DATABASE_URL", "ADMIN_USUARIO", "ADMIN_CLAVE", "EMPRESA_ID",
                                                   "EMPRESA_NOMBRE", "EMPRESA_ES_SINTETICA", "FIDELIZACION_TOKEN_SERVICIO")}
        os.environ.update(DATABASE_URL=cls.url, ADMIN_USUARIO="admin", ADMIN_CLAVE="clave-de-prueba-larga-1",
                          EMPRESA_ID="EMP-FADWA-TEST", EMPRESA_NOMBRE="Fadwa test", EMPRESA_ES_SINTETICA="1",
                          FIDELIZACION_TOKEN_SERVICIO=cls.TOKEN)
        cls.app = crear_app(configuracion=cargar_desde_entorno())
        cls.admin = TestClient(cls.app)
        r = cls.admin.post("/sesion", json={"usuario": "admin", "clave": "clave-de-prueba-larga-1"})
        assert r.status_code == 200, r.text
        from servicio import seguridad
        with psycopg.connect(cls.url) as c:
            seguridad.crear_usuario(c, "EMP-FADWA-TEST", "cajera", "caja", "clave-cajera-larga-1")
            seguridad.crear_usuario(c, "EMP-FADWA-TEST", "duena", "dueno", "clave-duena-larga-1")
            c.commit()
        cls.caja = TestClient(cls.app)
        r = cls.caja.post("/sesion", json={"usuario": "cajera", "clave": "clave-cajera-larga-1"})
        assert r.status_code == 200, r.text
        cls.dueno = TestClient(cls.app)
        r = cls.dueno.post("/sesion", json={"usuario": "duena", "clave": "clave-duena-larga-1"})
        assert r.status_code == 200, r.text

    @classmethod
    def tearDownClass(cls):
        for k, v in cls._env.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        with psycopg.connect(_url_en(URL_SERVIDOR, "postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{cls.nombre_db}" WITH (FORCE)')

    def publicar(self, nota=None, clave=None):
        return self.admin.post("/fidelizacion/borrador/publicar", json={"nota": nota},
                               headers={"Idempotency-Key": clave or uuid.uuid4().hex})

    def test_01_sin_publicar_no_hay_reglas_y_el_borrador_nace_de_los_valores_iniciales(self):
        self.assertEqual(self.admin.get("/fidelizacion/reglas").status_code, 404)
        b = self.admin.get("/fidelizacion/borrador").json()
        self.assertEqual((b["estado"], b["version"]), ("borrador", 1))
        self.assertEqual(b["reglas"]["bonos"]["cumpleanos"], 200)

    def test_02_el_servicio_no_recibe_nada_hasta_publicar(self):
        r = self.admin.get("/servicio/fidelizacion/reglas", headers={"X-Servicio-Token": self.TOKEN})
        self.assertEqual(r.status_code, 404)

    def test_03_borrador_invalido_es_422_con_todos_los_errores(self):
        r = self.admin.put("/fidelizacion/borrador", json=con(clp_por_punto=0, zona_horaria="x"))
        self.assertEqual(r.status_code, 422)
        self.assertGreaterEqual(len(r.json()["detail"]), 2)
        self.assertEqual(self.admin.get("/fidelizacion/borrador").json()["reglas"]["clp_por_punto"], 100)

    def test_04_editar_publicar_y_consumir_con_etag(self):
        # resuelve la contradicción documentada: el dueño decide 20 pts de cumpleaños y doble 1,5 -> factor entero 2
        r = copy.deepcopy(R)
        r["bonos"]["cumpleanos"] = 20
        self.assertEqual(self.admin.put("/fidelizacion/borrador", json=r).status_code, 200)
        k = uuid.uuid4().hex
        p = self.publicar("primera versión", k)
        self.assertEqual((p.status_code, p.json()["version"], p.json()["estado"]), (201, 1, "publicada"))
        self.assertEqual(self.publicar("primera versión", k).json()["huella"], p.json()["huella"])  # idempotente
        self.assertEqual(self.admin.get("/fidelizacion/reglas").json()["reglas"]["bonos"]["cumpleanos"], 20)
        s = self.admin.get("/servicio/fidelizacion/reglas", headers={"X-Servicio-Token": self.TOKEN})
        self.assertEqual(s.status_code, 200)
        self.assertEqual(s.json()["reglas"]["bonos"]["cumpleanos"], 20)
        etag = s.headers["etag"]
        self.assertEqual(etag, f'"{p.json()["huella"]}"')
        s2 = self.admin.get("/servicio/fidelizacion/reglas", headers={"X-Servicio-Token": self.TOKEN, "If-None-Match": etag})
        self.assertEqual(s2.status_code, 304)

    def test_05_el_acceso_de_servicio_exige_el_token_correcto(self):
        from fastapi.testclient import TestClient
        anonimo = TestClient(self.app)
        self.assertEqual(anonimo.get("/servicio/fidelizacion/reglas").status_code, 403)
        self.assertEqual(anonimo.get("/servicio/fidelizacion/reglas", headers={"X-Servicio-Token": "x" * 40}).status_code, 403)
        os.environ["FIDELIZACION_TOKEN_SERVICIO"] = "corto"
        try:
            self.assertEqual(anonimo.get("/servicio/fidelizacion/reglas", headers={"X-Servicio-Token": "corto"}).status_code, 503)
        finally:
            os.environ["FIDELIZACION_TOKEN_SERVICIO"] = self.TOKEN

    def test_06_nueva_version_archiva_la_anterior_y_no_pierde_niveles(self):
        b = self.admin.get("/fidelizacion/borrador").json()["reglas"]
        quitado = copy.deepcopy(b)
        quitado["niveles"] = [n for n in quitado["niveles"] if n["clave"] != "oro"]
        for cupon in quitado["cupones"].values():  # ningún cupón puede apuntar a un nivel que ya no existe
            cupon["niveles"] = [x for x in cupon["niveles"] if x != "oro"] or ["plata"]
        self.assertEqual(self.admin.put("/fidelizacion/borrador", json=quitado).status_code, 200)
        r = self.publicar()
        self.assertEqual(r.status_code, 409)
        self.assertIn("oro", r.json()["detail"])
        b["clp_por_punto"] = 200
        b["niveles"].append({"clave": "diamante", "nombre": "Diamante", "emoji": "💎", "gasto_minimo": 300000,
                             "multiplicador": 1.5, "beneficios": []})
        self.assertEqual(self.admin.put("/fidelizacion/borrador", json=b).status_code, 200)
        r = self.publicar("v2")
        self.assertEqual((r.status_code, r.json()["version"]), (201, 2))
        estados = {v["version"]: v["estado"] for v in self.admin.get("/fidelizacion/versiones").json()["versiones"]}
        self.assertEqual(estados[1], "archivada")
        self.assertEqual(estados[2], "publicada")
        self.assertEqual(self.admin.get("/fidelizacion/reglas").json()["reglas"]["clp_por_punto"], 200)

    def test_07_una_version_publicada_es_inmutable_incluso_por_sql(self):
        with psycopg.connect(self.url) as c:
            for sql in ("UPDATE fidelizacion_reglas SET reglas = '{}'::jsonb WHERE estado = 'publicada'",
                        "UPDATE fidelizacion_reglas SET reglas = '{}'::jsonb WHERE estado = 'archivada'",
                        "DELETE FROM fidelizacion_reglas WHERE estado = 'archivada'",
                        "UPDATE fidelizacion_reglas SET estado = 'publicada' WHERE estado = 'archivada'"):
                with self.assertRaises(psycopg.errors.RaiseException, msg=sql):
                    c.execute(sql)
                c.rollback()

    def test_08_simular_con_borrador_o_publicada_sin_registrar(self):
        pub = self.admin.post("/fidelizacion/simular", json={"monto": 5000, "nivel": "plata", "fecha": "2026-12-09T15:00:00Z"})
        self.assertEqual((pub.status_code, pub.json()["version"], pub.json()["puntos"]), (200, 2, 29))  # 5000/200=25 x1,15
        mal = self.admin.post("/fidelizacion/simular", json={"monto": 5000, "nivel": "nada"})
        self.assertEqual(mal.status_code, 422)

    def test_09_la_caja_puede_leer_pero_no_escribir(self):
        self.assertEqual(self.caja.get("/fidelizacion/reglas").status_code, 200)
        self.assertEqual(self.caja.get("/fidelizacion/versiones").status_code, 200)
        for metodo, ruta, cuerpo in (("get", "/fidelizacion/borrador", None), ("put", "/fidelizacion/borrador", R),
                                     ("post", "/fidelizacion/simular", {"monto": 1000, "nivel": "oro"})):
            r = getattr(self.caja, metodo)(ruta, **({"json": cuerpo} if cuerpo is not None else {}))
            self.assertEqual(r.status_code, 403, ruta)
        r = self.caja.post("/fidelizacion/borrador/publicar", json={}, headers={"Idempotency-Key": uuid.uuid4().hex})
        self.assertEqual(r.status_code, 403)

    def test_09b_el_dueno_lee_las_reglas_pero_no_escribe(self):
        # sus lecturas llegan con el rol elevado a admin_hotel (heredado del hotel): no debe quedar fuera
        self.assertEqual(self.dueno.get("/fidelizacion/reglas").status_code, 200)
        self.assertEqual(self.dueno.get("/fidelizacion/versiones").status_code, 200)
        self.assertEqual(self.dueno.put("/fidelizacion/borrador", json=R).status_code, 403)
        self.assertEqual(self.dueno.post("/fidelizacion/borrador/publicar", json={}, headers={"Idempotency-Key": uuid.uuid4().hex}).status_code, 403)

    def test_10_sin_sesion_no_hay_acceso_y_los_cambios_quedan_auditados(self):
        from fastapi.testclient import TestClient
        self.assertEqual(TestClient(self.app).get("/fidelizacion/reglas").status_code, 401)
        with psycopg.connect(self.url) as c:
            acciones = [x[0] for x in c.execute("SELECT accion FROM auditoria WHERE accion LIKE 'fidelizacion%'").fetchall()]
        self.assertIn("fidelizacion_publicar", acciones)
        self.assertIn("fidelizacion_borrador", acciones)


if __name__ == "__main__":
    unittest.main()
