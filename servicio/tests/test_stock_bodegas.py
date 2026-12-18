"""Stock compartido con bodegas y reporte de reposición (#358 de Herencia, RF-002 etapa 0).

Se quitan los ingresos por canal (#324) y el catálogo de roles del hotel (#323). La bodega `minibar` no
existe en la cafetería: el traslado se prueba entre `bodega_principal` y `cafeteria`.
"""
import os
import unittest
import uuid

import psycopg
from fastapi.testclient import TestClient

from servicio import seguridad
from servicio.aplicacion import crear_app
from servicio import migracion
from servicio.configuracion import Configuracion
from servicio.tests.base_desechable import URL_SERVIDOR, BaseDesechable

EMPRESA = "EMP-SINTETICA-001"
ADMIN = ("admin", "clave-admin-sintetica")


@unittest.skipUnless(URL_SERVIDOR, "define DATABASE_URL_TEST (servidor PostgreSQL) para estas pruebas")
class CanalRolesStockCoreTest(BaseDesechable, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.crear_base("stock")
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
                "TRUNCATE auditoria, claves_idempotencia, core_stock_bodega, movimientos_stock, "
                "importaciones_productos, productos, sesiones, usuarios RESTART IDENTITY CASCADE"
            )
            seguridad.asegurar_admin_inicial(conexion, EMPRESA, ADMIN[0], ADMIN[1])
            conexion.commit()
        self.app.state.freno_logins = seguridad.FrenoDeLogins()
        self.cliente = TestClient(self.app)
        self.assertEqual(self.cliente.post("/sesion", json={"usuario": ADMIN[0], "clave": ADMIN[1]}).status_code, 200)

    def idem(self):
        return {"Idempotency-Key": f"k-{uuid.uuid4().hex[:10]}"}

    def test_358_stock_core_bodegas_reposicion_y_transferencias(self):
        # 1. Bodegas compartidas disponibles desde /core/stock/bodegas.
        bods = self.cliente.get("/core/stock/bodegas")
        self.assertEqual(bods.status_code, 200, bods.text)
        cods = {b["codigo"] for b in bods.json()["bodegas"]}
        self.assertTrue({"bodega_principal", "cafeteria"}.issubset(cods))

        # 2. Crear productos con stock_minimo (uno sin stock, uno bajo mínimo, uno ok).
        p_cero = self.cliente.post(
            "/productos", headers=self.idem(),
            json={"nombre": "Agua sin gas", "categoria": "cafeteria", "precio_clp": 2000,
                  "controla_stock": True, "stock": 0, "stock_minimo": 5},
        )
        self.assertEqual(p_cero.status_code, 201, p_cero.text)

        p_bajo = self.cliente.post(
            "/productos", headers=self.idem(),
            json={"nombre": "Café espresso", "categoria": "cafeteria", "precio_clp": 3000,
                  "controla_stock": True, "stock": 3, "stock_minimo": 5},
        )
        self.assertEqual(p_bajo.status_code, 201, p_bajo.text)

        p_ok = self.cliente.post(
            "/productos", headers=self.idem(),
            json={"nombre": "Snack mix", "categoria": "extra", "precio_clp": 2500,
                  "controla_stock": True, "stock": 12, "stock_minimo": 4},
        )
        self.assertEqual(p_ok.status_code, 201, p_ok.text)
        p_ok_id = p_ok.json()["producto_id"]

        # 3. Reporte de reposición y filtro solo_alertas.
        rep = self.cliente.get("/core/stock/reposicion")
        self.assertEqual(rep.status_code, 200, rep.text)
        resumen = rep.json()["resumen"]
        self.assertEqual(resumen["productos_controlados"], 3)
        self.assertEqual(resumen["sin_stock"], 1)
        self.assertEqual(resumen["bajo_minimo"], 1)
        self.assertEqual(resumen["ok"], 1)

        alertas = self.cliente.get("/core/stock/reposicion?solo_alertas=true")
        self.assertEqual(alertas.status_code, 200)
        self.assertEqual(len(alertas.json()["items"]), 2)

        # 4. Transferencia entre bodegas (bodega_principal → cafeteria) sin alterar stock total.
        tr = self.cliente.post(
            "/core/stock/transferencias", headers=self.idem(),
            json={
                "producto_id": p_ok_id,
                "origen": "bodega_principal",
                "destino": "cafeteria",
                "cantidad": 4,
                "motivo": "Reposición de la barra",
            },
        )
        self.assertEqual(tr.status_code, 200, tr.text)
        self.assertEqual(tr.json()["stock"], 12)
        self.assertEqual(tr.json()["por_bodega"]["bodega_principal"], 8)
        self.assertEqual(tr.json()["por_bodega"]["cafeteria"], 4)

        # 5. Rechaza transferir más de lo disponible en la bodega origen.
        tr_mal = self.cliente.post(
            "/core/stock/transferencias", headers=self.idem(),
            json={
                "producto_id": p_ok_id,
                "origen": "cafeteria",
                "destino": "bodega_principal",
                "cantidad": 5,
                "motivo": "Exceso",
            },
        )
        self.assertEqual(tr_mal.status_code, 409)


if __name__ == "__main__":
    unittest.main()
