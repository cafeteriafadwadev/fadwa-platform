import threading
import unittest

from backend.integrations.outbox import (
    Consumer, Gateway, Store, charge_with_recovery, publish_pending, recover,
)
from backend.payments.account import (
    AccountStore, IncompatibleTransition, KeyConflict, VersionConflict,
)
from backend.tenancy.scope import Actor, Denied, Directory, Grant, ScopedStore, allowed


class Rf001PerimetroTest(unittest.TestCase):
    def test_cinco_sociedades_dos_unidades_y_sociedad_sin_pos_usa_compras(self):
        d = Directory()
        for i in range(1, 6):
            d.add_company(f"S{i}", f"Sociedad {i}")
        d.add_unit("S1", "herencia-hotel", has_pos=True)
        d.add_unit("S1", "herencia-cafe", has_pos=True)
        d.add_unit("S2", "oficina", has_pos=False)
        self.assertEqual(len(d.companies), 5)
        self.assertEqual(len(d.companies["S1"].units), 2)
        self.assertEqual(d.purchasing_route("S1"), "POS")
        self.assertEqual(d.purchasing_route("S2"), "COMPRAS")
        self.assertEqual(d.purchasing_route("S3"), "COMPRAS")  # sin unidades: sin POS
        with self.assertRaises(ValueError):
            d.add_company("S1", "otra")


def actor_de(company, role, branch="*"):
    return Actor("u", (Grant(company, branch, role),))


class Rf002AislamientoTest(unittest.TestCase):
    def setUp(self):
        self.s = ScopedStore()
        self.a, self.b = actor_de("A", "admin"), actor_de("B", "admin")
        self.ra = self.s.create(self.a, "A", "F-1", {"v": "a"})
        self.rb = self.s.create(self.b, "B", "F-1", {"v": "b"})

    def test_mismo_folio_en_dos_empresas_queda_separado(self):
        self.assertEqual(self.s.get_by_folio(self.a, "A", "F-1").data["v"], "a")
        self.assertEqual(self.s.get_by_folio(self.b, "B", "F-1").data["v"], "b")

    def test_id_directo_ajeno_es_denegado_igual_que_uno_inexistente(self):
        with self.assertRaises(Denied) as ajeno:
            self.s.get_by_id(self.a, self.rb.id)
        with self.assertRaises(Denied) as falso:
            self.s.get_by_id(self.a, "rec-999")
        self.assertEqual(str(ajeno.exception), str(falso.exception))

    def test_adjunto_y_exportacion_ajenos_se_niegan(self):
        self.s.attach(self.b, self.rb.id, "f.pdf", b"x")
        with self.assertRaises(Denied):
            self.s.get_attachment(self.a, self.rb.id, "f.pdf")
        with self.assertRaises(Denied):
            self.s.export(self.a, "B")
        self.assertEqual(self.s.export(self.a, "A"), [{"folio": "F-1", "v": "a"}])

    def test_folio_repetido_en_la_misma_empresa_se_rechaza(self):
        with self.assertRaises(ValueError):
            self.s.create(self.a, "A", "F-1", {})


class Rf060AutorizacionTest(unittest.TestCase):
    def test_matriz_por_empresa_sucursal_adjunto_y_exportacion(self):
        caja = actor_de("A", "caja", branch="s1")
        self.assertTrue(allowed(caja, "cobrar", "A", "s1"))
        self.assertFalse(allowed(caja, "cobrar", "A", "s2"))
        self.assertFalse(allowed(caja, "cobrar", "B", "s1"))
        self.assertFalse(allowed(caja, "exportar", "A", "s1"))
        self.assertFalse(allowed(caja, "cobrar", "A"))  # sucursal no da acciones de empresa
        self.assertTrue(allowed(actor_de("A", "auditor"), "exportar", "A"))
        self.assertFalse(allowed(actor_de("A", "auditor"), "adjunto", "A"))
        self.assertTrue(allowed(actor_de("A", "bodega"), "adjunto", "A"))
        self.assertFalse(allowed(actor_de("A", "rol-inventado"), "ver", "A"))
        self.assertFalse(allowed(Actor("sin-grants"), "ver", "A"))


class Rf003NucleoTransaccionalTest(unittest.TestCase):
    def test_dos_terminales_solo_una_transicion_compatible_y_saldo_reproducible(self):
        st = AccountStore()
        st.open("A", "c1", 10000)
        resultados = []

        def terminal(key):
            try:
                st.apply("A", "c1", 0, ("pago", 10000), key)
                resultados.append("ok")
            except (VersionConflict, IncompatibleTransition):
                resultados.append("rechazado")

        hilos = [threading.Thread(target=terminal, args=(f"k{i}",)) for i in range(8)]
        [h.start() for h in hilos]
        [h.join() for h in hilos]
        self.assertEqual(resultados.count("ok"), 1)
        acc = st.get("A", "c1")
        self.assertEqual((acc.balance, acc.state, acc.version), (0, "LIQUIDADA", 1))

    def test_pago_parcial_y_luego_resto_liquida(self):
        st = AccountStore()
        st.open("A", "c1", 10000)
        st.apply("A", "c1", 0, ("pago", 4000), "k1")
        acc = st.apply("A", "c1", 1, ("pago", 6000), "k2")
        self.assertEqual((acc.balance, acc.state), (0, "LIQUIDADA"))

    def test_version_vieja_y_sobrepago_se_rechazan(self):
        st = AccountStore()
        st.open("A", "c1", 10000)
        st.apply("A", "c1", 0, ("pago", 4000), "k1")
        with self.assertRaises(VersionConflict):
            st.apply("A", "c1", 0, ("pago", 1000), "k2")
        with self.assertRaises(IncompatibleTransition):
            st.apply("A", "c1", 1, ("pago", 7000), "k3")
        self.assertEqual(st.get("A", "c1").balance, 6000)

    def test_clave_repetida_no_duplica_y_con_otro_contenido_es_conflicto(self):
        st = AccountStore()
        st.open("A", "c1", 10000)
        st.apply("A", "c1", 0, ("pago", 4000), "k1")
        st.apply("A", "c1", 1, ("pago", 4000), "k1")  # repetición exacta, ya aplicada
        self.assertEqual(st.get("A", "c1").balance, 6000)
        with self.assertRaises(KeyConflict):
            st.apply("A", "c1", 1, ("pago", 5000), "k1")

    def test_cuenta_liquidada_o_anulada_no_acepta_mas(self):
        st = AccountStore()
        st.open("A", "c1", 100)
        st.open("A", "c2", 100)
        st.apply("A", "c1", 0, ("pago", 100), "k")
        with self.assertRaises(IncompatibleTransition):
            st.apply("A", "c1", 1, ("anulacion",), "k2")
        st.apply("A", "c2", 0, ("anulacion",), "k")
        with self.assertRaises(IncompatibleTransition):
            st.apply("A", "c2", 1, ("pago", 10), "k2")

    def test_cuenta_ajena_no_es_accesible(self):
        st = AccountStore()
        st.open("A", "c1", 100)
        with self.assertRaises(KeyError):
            st.apply("B", "c1", 0, ("pago", 10), "k")


class Rf004IntercambioConfiableTest(unittest.TestCase):
    def test_fallo_antes_de_confirmar_no_deja_efecto_parcial(self):
        s = Store()
        with self.assertRaises(RuntimeError):
            with s.transaction() as tx:
                tx.put("ventas", "v1", {"total": 100})
                tx.emit("venta.creada", {"id": "v1"})
                raise RuntimeError("falla antes de confirmar")
        self.assertEqual((s.tables, s.outbox), ({}, []))

    def test_fallo_despues_de_confirmar_y_antes_de_publicar_se_recupera_una_vez(self):
        s, c = Store(), Consumer()
        with s.transaction() as tx:
            tx.put("ventas", "v1", {"total": 100})
            tx.emit("venta.creada", {"id": "v1"})
        with self.assertRaises(ConnectionError):
            publish_pending(s, c, fail_after=0)
        self.assertEqual(c.applied, [])
        self.assertEqual(publish_pending(s, c), 1)
        self.assertEqual(publish_pending(s, c), 0)
        self.assertEqual(len(c.applied), 1)

    def test_consumidor_aplica_una_vez_aunque_se_entregue_dos(self):
        s, c = Store(), Consumer()
        with s.transaction() as tx:
            tx.emit("x", {"n": 1})
        ev = s.outbox[0]
        self.assertTrue(c.handle(ev))
        self.assertFalse(c.handle(ev))

    def test_fallo_tras_respuesta_externa_vincula_sin_repetir_el_efecto(self):
        s, gw, c = Store(), Gateway(), Consumer()
        with self.assertRaises(ConnectionError):
            charge_with_recovery(s, gw, "pago-1", 5000, crash_before_persist=True)
        self.assertEqual(s.tables["intents"]["pago-1"]["status"], "PENDIENTE")
        self.assertEqual(recover(s, gw), ["pago-1"])
        self.assertEqual(recover(s, gw), [])
        self.assertEqual(s.tables["intents"]["pago-1"]["status"], "CONFIRMADO")
        self.assertEqual(gw.effects, 1)
        publish_pending(s, c)
        self.assertEqual(len(c.applied), 1)

    def test_pago_incierto_sin_respuesta_sigue_pendiente(self):
        s, gw = Store(), Gateway()
        with s.transaction() as tx:
            tx.put("intents", "p2", {"amount": 10, "status": "PENDIENTE"})
        self.assertEqual(recover(s, gw), [])
        self.assertEqual(s.tables["intents"]["p2"]["status"], "PENDIENTE")


if __name__ == "__main__":
    unittest.main()
