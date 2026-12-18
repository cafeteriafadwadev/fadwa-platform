import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
YAML = (ROOT / "contracts" / "public-api.yaml").read_text(encoding="utf-8")


class ContractShapeTest(unittest.TestCase):
    def test_rutas_publicas_propuestas(self):
        for path in (
            "/api/v1/public/catalog",
            "/api/v1/public/categories",
            "/api/v1/public/promotions",
            "/api/v1/public/events",
            "/api/v1/public/availability",
            "/api/v1/public/orders",
            "/api/v1/public/orders/{token}",
        ):
            self.assertIn(path, YAML)

    def test_no_expone_costo_ni_stock(self):
        lowered = YAML.lower()
        for banned in ("costo", "cost", "stock", "margen", "kardex", "receta", "rut", "proveedor", "supplier"):
            self.assertNotIn(banned, lowered)

    def test_pedido_publico_exige_clave_de_idempotencia(self):
        post = YAML.split("/api/v1/public/orders:")[1].split("/api/v1/public/orders/{token}")[0]
        self.assertIn("name: Idempotency-Key", post)
        self.assertIn("required: true", post)
        self.assertIn('"409"', post)

    def test_paquetes_sin_implementar_siguen_vacios(self):
        for pkg in ("pricing", "loyalty", "kitchen", "fiscal", "treasury", "reconciliation"):
            self.assertEqual(list((ROOT / "backend" / pkg).glob("*.py")), [], pkg)


if __name__ == "__main__":
    unittest.main()
