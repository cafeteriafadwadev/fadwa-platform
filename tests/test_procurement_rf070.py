import unittest
from decimal import Decimal

from backend.inventory.ledger import Ledger
from backend.procurement.invoice import InvoiceRejected, normalize_rut, rut_dv
from backend.procurement.reception import NotFound, ProcurementService, ReceptionBlocked
from tests.dte_factory import EMPRESA_A, EMPRESA_B, PROVEEDOR, dte, rut

D = Decimal


def service():
    ledger = Ledger()
    svc = ProcurementService(ledger, {"A": EMPRESA_A, "B": EMPRESA_B})
    svc.register_mapping("A", PROVEEDOR, "SKU-HAR-01", "harina", "KG")
    return svc, ledger


class CA0701Test(unittest.TestCase):
    """SDD-07 CA-07.01: factura anticipada de 10 unidades."""

    def test_factura_anticipada_no_mueve_stock_y_recepcion_parcial_suma_6(self):
        svc, ledger = service()
        res = svc.import_invoice("A", dte())
        self.assertFalse(res.duplicate)
        self.assertEqual(ledger.balance("A", "harina"), 0)
        self.assertTrue(svc.confirm_reception("A", res.invoice_id, {1: D(6)}, by="bodega1", key="r1"))
        self.assertEqual(ledger.balance("A", "harina"), 6)
        self.assertEqual(svc.pending_qty("A", res.invoice_id), {1: D(4)})

    def test_reimportar_mismo_rut_tipo_folio_no_duplica(self):
        svc, _ = service()
        first = svc.import_invoice("A", dte())
        again = svc.import_invoice("A", dte())
        self.assertTrue(again.duplicate)
        self.assertEqual(first.invoice_id, again.invoice_id)

    def test_linea_sin_mapeo_queda_pendiente_y_no_se_recibe(self):
        svc, ledger = service()
        xml = dte(lines=[(1, "SKU-HAR-01", "Harina", 2, "KG", 1000), (2, "SKU-NUEVO", "Sin mapa", 3, "UN", 500)])
        res = svc.import_invoice("A", xml)
        self.assertEqual(res.pending_mapping, (2,))
        with self.assertRaises(ReceptionBlocked):
            svc.confirm_reception("A", res.invoice_id, {2: D(3)}, by="bodega1", key="r1")
        self.assertEqual(ledger.balance("A", "harina"), 0)

    def test_rut_receptor_ajeno_se_bloquea(self):
        svc, _ = service()
        with self.assertRaises(InvoiceRejected):
            svc.import_invoice("A", dte(receptor=EMPRESA_B))


class ReglasDeRecepcionTest(unittest.TestCase):
    def test_confirmacion_repetida_con_misma_clave_no_duplica(self):
        svc, ledger = service()
        res = svc.import_invoice("A", dte())
        self.assertTrue(svc.confirm_reception("A", res.invoice_id, {1: D(6)}, "b", "k"))
        self.assertFalse(svc.confirm_reception("A", res.invoice_id, {1: D(6)}, "b", "k"))
        self.assertEqual(ledger.balance("A", "harina"), 6)

    def test_no_se_recibe_mas_de_lo_facturado(self):
        svc, ledger = service()
        res = svc.import_invoice("A", dte())
        svc.confirm_reception("A", res.invoice_id, {1: D(6)}, "b", "k1")
        with self.assertRaises(ReceptionBlocked):
            svc.confirm_reception("A", res.invoice_id, {1: D(5)}, "b", "k2")
        self.assertEqual(ledger.balance("A", "harina"), 6)

    def test_recepcion_exige_responsable(self):
        svc, _ = service()
        res = svc.import_invoice("A", dte())
        with self.assertRaises(ReceptionBlocked):
            svc.confirm_reception("A", res.invoice_id, {1: D(1)}, "", "k")

    def test_nota_de_credito_no_altera_stock(self):
        svc, ledger = service()
        res = svc.import_invoice("A", dte(tipo=61, folio=9))
        with self.assertRaises(ReceptionBlocked):
            svc.confirm_reception("A", res.invoice_id, {1: D(1)}, "b", "k")
        self.assertEqual(ledger.balance("A", "harina"), 0)

    def test_una_empresa_no_accede_a_documentos_de_otra(self):
        svc, ledger = service()
        svc.register_mapping("B", PROVEEDOR, "SKU-HAR-01", "harina", "KG")
        res = svc.import_invoice("A", dte())
        with self.assertRaises(NotFound):
            svc.confirm_reception("B", res.invoice_id, {1: D(1)}, "b", "k")
        with self.assertRaises(NotFound):
            svc.pending_qty("B", res.invoice_id)
        self.assertEqual(ledger.balance("B", "harina"), 0)

    def test_mismo_folio_en_dos_empresas_son_documentos_separados(self):
        svc, _ = service()
        a = svc.import_invoice("A", dte())
        b = svc.import_invoice("B", dte(receptor=EMPRESA_B))
        self.assertNotEqual(a.invoice_id, b.invoice_id)


class ValidacionDeDocumentoTest(unittest.TestCase):
    def test_xml_con_doctype_o_entidades_se_rechaza(self):
        svc, _ = service()
        evil = '<!DOCTYPE x [<!ENTITY a "aaaa">]>' + dte()
        with self.assertRaises(InvoiceRejected):
            svc.import_invoice("A", evil)

    def test_total_que_no_cuadra_se_rechaza(self):
        svc, _ = service()
        with self.assertRaises(InvoiceRejected):
            svc.import_invoice("A", dte(totals={"MntTotal": 1}))

    def test_iva_incorrecto_se_rechaza(self):
        svc, _ = service()
        with self.assertRaises(InvoiceRejected):
            svc.import_invoice("A", dte(totals={"IVA": 1, "MntTotal": 10001}))

    def test_tipo_no_soportado_y_moneda_distinta(self):
        svc, _ = service()
        with self.assertRaises(InvoiceRejected):
            svc.import_invoice("A", dte(tipo=52))
        with self.assertRaises(InvoiceRejected):
            svc.import_invoice("A", dte(totals={"Moneda": "USD"}))

    def test_cantidad_no_positiva_se_rechaza(self):
        svc, _ = service()
        with self.assertRaises(InvoiceRejected):
            svc.import_invoice("A", dte(lines=[(1, "SKU-HAR-01", "H", 0, "KG", 1000)]))

    def test_rut_con_digito_verificador_malo(self):
        self.assertEqual(normalize_rut(rut(76000001)), rut(76000001))
        with self.assertRaises(InvoiceRejected):
            normalize_rut("76000001-0" if rut_dv(76000001) != "0" else "76000001-1")

    def test_importar_sin_empresa_valida(self):
        svc, _ = service()
        with self.assertRaises(NotFound):
            svc.import_invoice("Z", dte())


if __name__ == "__main__":
    unittest.main()
