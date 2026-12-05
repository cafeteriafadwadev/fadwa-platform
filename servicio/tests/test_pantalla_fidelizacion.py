"""La pantalla de reglas se sirve con una CSP estricta, sin scripts en línea y sin salirse de su carpeta."""
import re
import unittest

from fastapi.testclient import TestClient

from servicio.aplicacion import crear_app


class PantallaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = TestClient(crear_app())  # sin base: solo archivos estáticos

    def test_la_pantalla_se_sirve_con_csp_estricta(self):
        r = self.c.get("/admin/fidelizacion/")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.headers["content-type"].startswith("text/html"))
        csp = r.headers["content-security-policy"]
        for regla in ("default-src 'self'", "script-src 'self'", "style-src 'self'", "frame-ancestors 'none'", "object-src 'none'"):
            self.assertIn(regla, csp)
        self.assertNotIn("unsafe-inline", csp)
        self.assertEqual(r.headers["x-content-type-options"], "nosniff")

    def test_sin_barra_final_redirige(self):
        r = self.c.get("/admin/fidelizacion", follow_redirects=False)
        self.assertEqual((r.status_code, r.headers["location"]), (308, "/admin/fidelizacion/"))

    def test_el_html_no_tiene_scripts_ni_estilos_ni_manejadores_en_linea(self):
        html = self.c.get("/admin/fidelizacion/").text
        for etiqueta in re.findall(r"<script\b[^>]*>", html):
            self.assertIn("src=", etiqueta)
        self.assertNotRegex(html, r"<script[^>]*>(?!\s*</script>)\s*\S")  # sin código dentro
        self.assertNotRegex(html, r"\son[a-z]+\s*=")  # sin onclick=…
        self.assertNotIn("<style", html)
        self.assertNotIn("style=", html)

    def test_todo_lo_que_referencia_es_del_mismo_origen_y_existe(self):
        html = self.c.get("/admin/fidelizacion/").text
        for ruta in re.findall(r'(?:src|href)="([^"]+)"', html):
            self.assertFalse(ruta.startswith(("http:", "https:", "//")), ruta)
            self.assertEqual(self.c.get("/admin/fidelizacion/" + ruta).status_code, 200, ruta)

    def test_archivos_de_la_pantalla(self):
        casos = {"app.js": "text/javascript", "modelo.js": "text/javascript", "estilos.css": "text/css",
                 "logo-fadwa.png": "image/png", "fuentes/jost.woff2": "font/woff2",
                 "fuentes/cormorant-garamond.woff2": "font/woff2"}
        for nombre, tipo in casos.items():
            r = self.c.get("/admin/fidelizacion/" + nombre)
            self.assertEqual(r.status_code, 200, nombre)
            self.assertTrue(r.headers["content-type"].startswith(tipo), nombre)
        self.assertEqual(self.c.get("/admin/fidelizacion/app.js").headers["cache-control"], "no-cache")
        self.assertIn("max-age", self.c.get("/admin/fidelizacion/logo-fadwa.png").headers["cache-control"])

    def test_no_sale_de_su_carpeta_ni_sirve_ocultos_o_desconocidos(self):
        for malo in ("../aplicacion.py", "..%2Faplicacion.py", "%2e%2e/aplicacion.py", "fuentes/../../aplicacion.py",
                     ".oculto", "fuentes/.x", "no-existe.js", "fuentes/", "fuentes", "app.js/../../../README.md",
                     "..\\aplicacion.py", "/etc/passwd"):
            r = self.c.get("/admin/fidelizacion/" + malo)
            self.assertIn(r.status_code, (404, 307, 308), malo)
            self.assertNotIn(b"crear_app", r.content, malo)

    def test_solo_get(self):
        self.assertEqual(self.c.post("/admin/fidelizacion/").status_code, 405)

    def test_la_pantalla_solo_usa_rutas_de_api_que_existen(self):
        js = self.c.get("/admin/fidelizacion/app.js").text
        usadas = set(re.findall(r"api\('(?:GET|POST|PUT|DELETE)',\s*'(/[^']+)'", js))
        self.assertTrue(usadas >= {"/sesion", "/fidelizacion/borrador", "/fidelizacion/reglas", "/fidelizacion/versiones",
                                   "/fidelizacion/simular", "/fidelizacion/borrador/publicar"}, usadas)
        rutas = set(self.c.get("/openapi.json").json()["paths"])
        for u in usadas:
            self.assertIn(u, rutas, u)


if __name__ == "__main__":
    unittest.main()
