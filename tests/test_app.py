import json
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer

from backend.app import Platform
from backend.procurement.invoice import rut_dv
from tests.dte_factory import dte

TOKEN = "t-admin-de-prueba"
ADM = {"X-Admin-Token": TOKEN}


def platform(**kw):
    p = Platform(admin_token=TOKEN, **kw)
    p.load_seed()
    return p


def call(p, method, path, body=None, headers=None, raw=False):
    data = body if raw else (json.dumps(body).encode() if body is not None else b"")
    s, h, b = p.handle(method, path, headers or {}, data)
    return s, (json.loads(b) if b and h.get("Content-Type", "").startswith("application/json") else b), h


class ContratoPublicoTest(unittest.TestCase):
    def test_todas_las_rutas_get_del_contrato_responden(self):
        p = platform()
        for path in ("catalog", "categories", "promotions", "events", "availability"):
            s, d, _ = call(p, "GET", f"/api/v1/public/{path}")
            self.assertEqual(s, 200, path)
            self.assertEqual(d["revision"], 1)

    def test_catalogo_publico_no_expone_costo_stock_ni_receta(self):
        s, d, _ = call(platform(), "GET", "/api/v1/public/catalog")
        self.assertEqual(set(d["items"][0]), {"sku", "name", "category", "price_clp"})
        s, d, _ = call(platform(), "GET", "/api/v1/public/availability")
        self.assertEqual({i["status"] for i in d["items"]}, {"disponible", "agotado"})
        self.assertTrue(all(set(i) == {"sku", "status"} for i in d["items"]))

    def test_health(self):
        s, d, _ = call(platform(), "GET", "/health")
        self.assertEqual((s, d["status"], d["storage"]), (200, "ok", "memory"))


class PedidosTest(unittest.TestCase):
    ORDER = {"items": [{"sku": "DEMO-001", "qty": 2}, {"sku": "DEMO-003", "qty": 1}]}

    def test_pedido_aceptado_precio_del_servidor_y_seguimiento(self):
        p = platform()
        s, d, _ = call(p, "POST", "/api/v1/public/orders", self.ORDER, {"Idempotency-Key": "k1"})
        self.assertEqual((s, d["total_clp"], d["status"]), (202, 2 * 2500 + 3800, "RECIBIDO"))
        s2, d2, _ = call(p, "GET", f"/api/v1/public/orders/{d['token']}")
        self.assertEqual((s2, d2["token"]), (200, d["token"]))
        self.assertEqual(set(d2), {"token", "status", "total_clp"})

    def test_misma_clave_mismo_cuerpo_no_duplica_y_otro_cuerpo_es_409(self):
        p = platform()
        h = {"Idempotency-Key": "k1"}
        _, a, _ = call(p, "POST", "/api/v1/public/orders", self.ORDER, h)
        s, b, _ = call(p, "POST", "/api/v1/public/orders", self.ORDER, h)
        self.assertEqual((s, a["token"]), (200, b["token"]))
        self.assertEqual(len(p.orders.admin_list()), 1)
        s, _, _ = call(p, "POST", "/api/v1/public/orders", {"items": [{"sku": "DEMO-001", "qty": 1}]}, h)
        self.assertEqual(s, 409)

    def test_rechazos(self):
        p = platform()
        casos = [
            ({"items": [{"sku": "DEMO-004", "qty": 1}]}, "agotado"),
            ({"items": [{"sku": "NOEXISTE", "qty": 1}]}, "desconocido"),
            ({"items": [{"sku": "DEMO-001", "qty": 0}]}, "cantidad cero"),
            ({"items": [{"sku": "DEMO-001", "qty": True}]}, "bool"),
            ({"items": [{"sku": "DEMO-001", "qty": 1, "precio": 1}]}, "campo extra"),
            ({"items": []}, "vacio"),
            ({}, "sin items"),
        ]
        for body, why in casos:
            s, _, _ = call(p, "POST", "/api/v1/public/orders", body, {"Idempotency-Key": why})
            self.assertEqual(s, 422, why)
        s, _, _ = call(p, "POST", "/api/v1/public/orders", self.ORDER)
        self.assertEqual(s, 422)  # sin Idempotency-Key
        s, _, _ = call(p, "POST", "/api/v1/public/orders", b"{no json", {"Idempotency-Key": "x"}, raw=True)
        self.assertEqual(s, 400)
        self.assertEqual(p.orders.admin_list(), [])

    def test_token_desconocido_404_y_cuerpo_enorme_413(self):
        p = platform()
        self.assertEqual(call(p, "GET", "/api/v1/public/orders/abcdefgh12345678")[0], 404)
        self.assertEqual(call(p, "POST", "/api/v1/public/orders", b"x" * 70000, {"Idempotency-Key": "z"}, raw=True)[0], 413)


class AdminTest(unittest.TestCase):
    def test_sin_token_o_token_malo_es_403_y_sin_configurar_esta_deshabilitada(self):
        p = platform()
        for h in ({}, {"X-Admin-Token": "otro"}):
            self.assertEqual(call(p, "GET", "/api/v1/admin/pedidos", headers=h)[0], 403)
        sin = Platform(admin_token="")
        self.assertEqual(call(sin, "GET", "/api/v1/admin/pedidos", headers={"X-Admin-Token": ""})[0], 403)

    def test_cobro_liquida_y_repetir_la_clave_no_duplica(self):
        p = platform()
        _, o, _ = call(p, "POST", "/api/v1/public/orders", PedidosTest.ORDER, {"Idempotency-Key": "k"})
        tok = o["token"]
        s, d, _ = call(p, "POST", f"/api/v1/admin/pedidos/{tok}/pago", {"monto": 3000, "clave": "c1"}, ADM)
        self.assertEqual((s, d["saldo_clp"]), (200, 5800))
        call(p, "POST", f"/api/v1/admin/pedidos/{tok}/pago", {"monto": 3000, "clave": "c1"}, ADM)
        s, d, _ = call(p, "POST", f"/api/v1/admin/pedidos/{tok}/pago", {"monto": 5800, "clave": "c2"}, ADM)
        self.assertEqual((d["saldo_clp"], d["estado"]), (0, "LIQUIDADA"))
        self.assertEqual(call(p, "GET", f"/api/v1/public/orders/{tok}")[1]["status"], "LIQUIDADA")
        s, _, _ = call(p, "POST", f"/api/v1/admin/pedidos/{tok}/pago", {"monto": 1, "clave": "c3"}, ADM)
        self.assertEqual(s, 409)

    def test_factura_no_mueve_stock_hasta_confirmar_recepcion(self):
        p = platform()
        rut = f"77000001-{rut_dv(77000001)}"
        receptor = p.procurement.tenants["fadwa"]
        call(p, "POST", "/api/v1/admin/mapeos", {"proveedor_rut": rut, "sku_proveedor": "SKU-HAR-01", "insumo": "harina", "uom": "KG"}, ADM)
        xml = dte(emisor=rut, receptor=receptor).encode()
        s, d, _ = call(p, "POST", "/api/v1/admin/facturas", xml, ADM, raw=True)
        self.assertEqual((s, d["duplicada"], d["stock_cambiado"]), (200, False, False))
        self.assertEqual(call(p, "GET", "/api/v1/admin/inventario", headers=ADM)[1]["inventario"], {})
        s, r, _ = call(p, "POST", f"/api/v1/admin/facturas/{d['id']}/recepcion", {"lineas": {"1": "6"}, "responsable": "bodega1", "clave": "r1"}, ADM)
        self.assertEqual((s, r["aplicada"], r["pendiente"]), (200, True, {"1": "4"}))
        self.assertEqual(call(p, "GET", "/api/v1/admin/inventario", headers=ADM)[1]["inventario"], {"harina": "6"})
        self.assertTrue(call(p, "POST", "/api/v1/admin/facturas", xml, ADM, raw=True)[1]["duplicada"])

    def test_factura_de_otro_receptor_es_422(self):
        p = platform()
        s, _, _ = call(p, "POST", "/api/v1/admin/facturas", dte(receptor=f"76000009-{rut_dv(76000009)}").encode(), ADM, raw=True)
        self.assertEqual(s, 422)


class CatalogoYCorsTest(unittest.TestCase):
    def test_publicacion_invalida_conserva_la_revision_anterior(self):
        p = platform()
        s, _, _ = 0, 0, 0
        from backend.catalog.revision import InvalidRevision
        with self.assertRaises(InvalidRevision):
            p.catalog.publish([{"sku": "X", "name": "x", "category": "c", "price_clp": -5, "available": True}])
        self.assertEqual(p.catalog.revision, 1)
        self.assertEqual(len(call(p, "GET", "/api/v1/public/catalog")[1]["items"]), 4)

    def test_cors_solo_para_origen_configurado(self):
        p = platform(origins="https://landing.invalid")
        _, _, h = call(p, "GET", "/api/v1/public/catalog", headers={"Origin": "https://landing.invalid"})
        self.assertEqual(h.get("Access-Control-Allow-Origin"), "https://landing.invalid")
        _, _, h = call(p, "GET", "/api/v1/public/catalog", headers={"Origin": "https://otro.invalid"})
        self.assertNotIn("Access-Control-Allow-Origin", h)


class SocketTest(unittest.TestCase):
    def test_servidor_real_responde_health_y_carta(self):
        import backend.server as srv
        srv.PLATFORM = platform()
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            base = f"http://127.0.0.1:{httpd.server_address[1]}"
            self.assertEqual(json.load(urllib.request.urlopen(base + "/health"))["status"], "ok")
            self.assertEqual(len(json.load(urllib.request.urlopen(base + "/api/v1/public/catalog"))["items"]), 4)
            self.assertIn(b"Fadwa", urllib.request.urlopen(base + "/admin").read())
        finally:
            httpd.shutdown()


if __name__ == "__main__":
    unittest.main()
