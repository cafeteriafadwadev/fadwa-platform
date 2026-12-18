"""Catálogo de productos de la cafetería: búsqueda, ajuste de stock con motivo, inactivos y mantenedor
solo para Administración. HTTP contra PostgreSQL real, datos sintéticos.

Portado de Herencia (RF-002 etapa 0): se quitan cargos, reversos y concepto libre, que dependen de
reservas del hotel; en la cafetería el consumo va por pedidos (servicio/cafeteria).
"""
import os
import unittest
import uuid

import psycopg
from fastapi.testclient import TestClient

from servicio import seguridad
from servicio.tests.base_desechable import URL_SERVIDOR, BaseDesechable
from servicio.aplicacion import crear_app
from servicio import migracion
from servicio.configuracion import Configuracion

EMPRESA = "EMP-SINTETICA-001"
ADMIN = ("admin", "clave-admin-sintetica")


@unittest.skipUnless(URL_SERVIDOR, "define DATABASE_URL_TEST (servidor PostgreSQL) para estas pruebas")
class ProductosHallazgosTest(BaseDesechable, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.crear_base("prod")
        migracion.aplicar_migraciones(cls.url)
        cls.config = Configuracion(
            host="127.0.0.1", puerto=0, database_url=cls.url, cookie_segura=False,
            origen_front=None, admin_usuario=ADMIN[0], admin_clave=ADMIN[1],
        )
        cls.app = crear_app(configuracion=cls.config)

    @classmethod
    def tearDownClass(cls):
        cls.soltar_base()

    def setUp(self):
        with psycopg.connect(self.url) as conexion:
            conexion.execute(
                "TRUNCATE auditoria, claves_idempotencia, movimientos_stock, productos, sesiones, usuarios "
                "RESTART IDENTITY CASCADE"
            )
            seguridad.asegurar_admin_inicial(conexion, EMPRESA, ADMIN[0], ADMIN[1])
            conexion.commit()
        self.app.state.freno_logins = seguridad.FrenoDeLogins()
        self.admin = TestClient(self.app)
        self.assertEqual(self.admin.post("/sesion", json={"usuario": ADMIN[0], "clave": ADMIN[1]}).status_code, 200)
        r = self.admin.post("/usuarios", json={"nombre": "caja1", "rol": "caja", "clave": "clave-caja-1"},
                            headers=self.idem())
        self.assertEqual(r.status_code, 201, r.text)
        self.caja = TestClient(self.app)
        self.assertEqual(self.caja.post("/sesion", json={"usuario": "caja1", "clave": "clave-caja-1"}).status_code, 200)

    def idem(self):
        return {"Idempotency-Key": f"k-{uuid.uuid4().hex[:10]}"}

    def producto(self, nombre="Agua mineral", categoria="cafeteria", precio=2500, stock=None):
        cuerpo = {"nombre": nombre, "categoria": categoria, "precio_clp": precio}
        if stock is not None:
            cuerpo |= {"controla_stock": True, "stock": stock}
        r = self.admin.post("/productos", json=cuerpo, headers=self.idem())
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()["producto_id"]

    def stock(self, pid):
        return next(p for p in self.admin.get("/productos").json()["productos"] if p["producto_id"] == pid)["stock"]

    def test_busqueda_por_palabra_y_categoria(self):
        self.producto("Agua mineral sin gas", "cafeteria")
        self.producto("Bebida cola", "cafeteria")
        self.producto("Lavandería por prenda", "servicio", 3000)
        buscar = lambda **q: [p["nombre"] for p in self.caja.get("/productos", params=q).json()["productos"]]
        self.assertEqual(buscar(texto="agua"), ["Agua mineral sin gas"])
        self.assertEqual(buscar(texto="sin gas agua"), ["Agua mineral sin gas"])
        self.assertEqual(buscar(categoria="servicio"), ["Lavandería por prenda"])
        self.assertEqual(len(buscar()), 3)


    def test_ajuste_de_stock_con_motivo_y_nunca_negativo(self):
        pid = self.producto(stock=1)
        r = self.admin.post(f"/productos/{pid}/stock", json={"delta": 5, "motivo": "reposición"}, headers=self.idem())
        self.assertEqual((r.status_code, r.json()["stock"]), (200, 6))
        self.assertEqual(self.admin.post(f"/productos/{pid}/stock", json={"delta": -7, "motivo": "merma"},
                                         headers=self.idem()).status_code, 409)
        self.assertEqual(self.caja.post(f"/productos/{pid}/stock", json={"delta": 1, "motivo": "xxx"},
                                             headers=self.idem()).status_code, 403)

    def test_inactivo_no_se_lista(self):
        pid = self.producto()
        self.assertEqual(self.admin.put(f"/productos/{pid}", json={"activo": False}, headers=self.idem()).status_code, 200)
        self.assertEqual(self.caja.get("/productos").json()["productos"], [])
        self.assertEqual(len(self.admin.get("/productos", params={"inactivos": True}).json()["productos"]), 1)


    def test_mantenedor_solo_administracion_y_nombre_unico(self):
        r = self.caja.post("/productos", json={"nombre": "X producto", "categoria": "extra", "precio_clp": 10},
                                headers=self.idem())
        self.assertEqual(r.status_code, 403)
        self.producto("Agua mineral")
        r = self.admin.post("/productos", json={"nombre": "agua MINERAL", "categoria": "cafeteria", "precio_clp": 10},
                            headers=self.idem())
        self.assertEqual(r.status_code, 409)


if __name__ == "__main__":
    unittest.main()
