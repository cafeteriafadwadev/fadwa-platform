"""Incremento 2 · API de bodega y abastecimiento sobre la aplicación real (sesión, ámbito,
idempotencia y decisiones protegidas por estado). Datos sintéticos."""
from __future__ import annotations

import os
import uuid
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest

URL_SERVIDOR = os.environ.get("DATABASE_URL_TEST")
pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")]

EMP = "EMP-FADWA-BODEGA"
BASE = "/cafeteria/abastecimiento"


def _url(nombre):
    p = urlsplit(URL_SERVIDOR)
    return urlunsplit((p.scheme, p.netloc, "/" + nombre, "", ""))


@pytest.fixture(scope="module")
def clientes():
    from fastapi.testclient import TestClient

    from servicio import seguridad
    from servicio.aplicacion import crear_app
    from servicio.configuracion import cargar_desde_entorno

    nombre = f"fadwa_bodega_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    claves = ("DATABASE_URL", "ADMIN_USUARIO", "ADMIN_CLAVE", "EMPRESA_ID", "EMPRESA_NOMBRE", "EMPRESA_ES_SINTETICA")
    previo = {k: os.environ.get(k) for k in claves}
    os.environ.update(DATABASE_URL=_url(nombre), ADMIN_USUARIO="admin", ADMIN_CLAVE="clave-de-prueba-larga-1",
                      EMPRESA_ID=EMP, EMPRESA_NOMBRE="Fadwa bodega", EMPRESA_ES_SINTETICA="1")
    try:
        app = crear_app(configuracion=cargar_desde_entorno())
        TestClient(app).get("/salud")  # arranque: aplica migraciones
        with psycopg.connect(_url(nombre), autocommit=True) as c:
            c.execute("INSERT INTO empresas VALUES (%s, '76000009-7', 'Herencia SpA (sintética)')", (EMP,))
            c.execute("INSERT INTO unidades_negocio VALUES (%s, 'CAFETERIA', 'Cafetería Fadwa')", (EMP,))
            c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES "
                      "(%s, 'A', 'CAFETERIA', 'Local A', true), (%s, 'B', 'CAFETERIA', 'Local B', true)", (EMP, EMP))
            c.execute("INSERT INTO insumos (empresa_id, id, nombre, unidad, costo_referencia_clp) VALUES "
                      "(%s, 'leche', 'Leche', 'ml', NULL), (%s, 'torta', 'Torta', 'porcion', NULL)", (EMP, EMP))
            # Lo recibido entra donde se vende, salvo que la prueba indique la bodega (INV).
            c.execute("UPDATE insumos SET se_guarda_en_bodega = false")
            ids = {}
            for usuario, sucursal, rol in (("bodega-a", "A", "bodega"), ("cajera-a", "A", "caja"),
                                           ("bodega-b", "B", "bodega"), ("administra", None, "administracion"),
                                           ("supervisora-a", "A", "supervisor")):
                ids[usuario] = seguridad.crear_usuario(c, EMP, usuario, "caja", "clave-de-prueba-larga-2")
                c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, %s, %s)",
                          (ids[usuario], EMP, sucursal, rol))
        sesiones = {}
        for usuario in ids:
            cliente = TestClient(app)
            r = cliente.post("/sesion", json={"usuario": usuario, "clave": "clave-de-prueba-larga-2"})
            assert r.status_code == 200, r.text
            sesiones[usuario] = cliente
        # Administración opera solo con segundo factor activado (RF-060); se marca tras abrir la sesión de prueba.
        with psycopg.connect(_url(nombre), autocommit=True) as c:
            c.execute("UPDATE usuarios SET totp_activado = true WHERE id = ANY(%s)", ([ids["administra"], ids["supervisora-a"]],))
        sesiones["url"] = _url(nombre)
        yield sesiones
    finally:
        for k, v in previo.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')


def h():
    return {"Idempotency-Key": uuid.uuid4().hex}


def _proveedor(clientes):
    r = clientes["administra"].post(f"{BASE}/proveedores", json={"rut": "76543210-3", "razon_social": "Lácteos Sintéticos"})
    assert r.status_code == 200, r.text
    return r.json()["proveedor_id"]


def _saldo(cliente, sucursal, insumo):
    r = cliente.get(f"{BASE}/{sucursal}/existencias")
    assert r.status_code == 200, r.text
    return next(float(x["saldo"]) for x in r.json() if x["insumo_id"] == insumo)


@pytest.mark.rf("RF-032", "RF-023", "RF-004", "CP-05.05")
def test_bodega_recibe_por_http_con_cuarentena_y_reintento_sin_duplicar(clientes):
    bod, adm = clientes["bodega-a"], clientes["administra"]
    prv = _proveedor(clientes)
    cuerpo = {"proveedor_id": prv, "lineas": [{"insumo_id": "leche", "recibida": 10, "factor": 1000, "cuarentena": 2,
                                               "motivo": "caja abollada", "vencimiento": "2099-01-31"}]}
    assert bod.post(f"{BASE}/A/recepciones", json=cuerpo).status_code == 400  # sin Idempotency-Key
    clave = h()
    r1, r2 = bod.post(f"{BASE}/A/recepciones", json=cuerpo, headers=clave), bod.post(f"{BASE}/A/recepciones", json=cuerpo, headers=clave)
    assert r1.status_code == 200 and r1.json() == r2.json()
    assert _saldo(bod, "A", "leche") == 8000
    pendientes = bod.get(f"{BASE}/A/cuarentena").json()
    assert len(pendientes) == 1 and float(pendientes[0]["cantidad"]) == 2000
    lote = pendientes[0]["lote_id"]
    assert bod.post(f"{BASE}/lotes/{lote}/cuarentena", json={"decision": "disponible", "motivo": "ok"}).status_code == 403
    assert adm.post(f"{BASE}/lotes/{lote}/cuarentena", json={"decision": "disponible", "motivo": "revisado"}).status_code == 200
    assert adm.post(f"{BASE}/lotes/{lote}/cuarentena", json={"decision": "disponible", "motivo": "otra"}).status_code == 409
    assert _saldo(bod, "A", "leche") == 10000
    # Bodega ve lotes sin costo; administración los ve con costo.
    assert all("costo_unitario_clp" not in l for l in bod.get(f"{BASE}/A/insumos/leche/lotes").json())
    assert all("costo_unitario_clp" in l for l in adm.get(f"{BASE}/A/insumos/leche/lotes").json())
    # Rechazo sin motivo: el servicio responde 409 y no registra nada.
    malo = {"proveedor_id": prv, "lineas": [{"insumo_id": "leche", "recibida": 1, "rechazada": 1}]}
    assert bod.post(f"{BASE}/A/recepciones", json=malo, headers=h()).status_code == 409
    assert _saldo(bod, "A", "leche") == 10000


@pytest.mark.rf("RF-002", "CP-01.04")
def test_bodega_de_otro_local_no_ve_ni_recibe(clientes):
    bod_b = clientes["bodega-b"]
    assert bod_b.get(f"{BASE}/A/existencias").status_code in (403, 404)
    prv = _proveedor(clientes)
    r = bod_b.post(f"{BASE}/A/recepciones", json={"proveedor_id": prv, "lineas": [{"insumo_id": "leche", "recibida": 1}]},
                   headers=h())
    assert r.status_code in (403, 404)


@pytest.mark.rf("RF-024", "CP-05.04")
def test_conteo_por_http_lo_ajusta_solo_administracion_una_vez(clientes):
    bod, caja, adm = clientes["bodega-a"], clientes["cajera-a"], clientes["administra"]
    prv = _proveedor(clientes)
    bod.post(f"{BASE}/A/recepciones", json={"proveedor_id": prv, "lineas": [{"insumo_id": "torta", "recibida": 1, "factor": 10}]},
             headers=h())
    antes = _saldo(caja, "A", "torta")
    r = caja.post(f"{BASE}/A/conteos", json={"insumo_id": "torta", "cantidad_fisica": antes - 1, "causa": "cierre"}, headers=h())
    assert r.status_code == 200 and float(r.json()["diferencia"]) == -1
    conteo = r.json()["conteo_id"]
    assert [x["conteo_id"] for x in adm.get(f"{BASE}/A/conteos").json()] == [conteo]
    assert caja.post(f"{BASE}/conteos/{conteo}/resolucion", json={"decision": "aprobado", "motivo": "x"}).status_code == 403
    assert adm.post(f"{BASE}/conteos/{conteo}/resolucion", json={"decision": "aprobado", "motivo": "porción caída"}).status_code == 200
    assert adm.post(f"{BASE}/conteos/{conteo}/resolucion", json={"decision": "aprobado", "motivo": "otra"}).status_code == 409
    assert _saldo(caja, "A", "torta") == antes - 1
    assert adm.get(f"{BASE}/A/conteos").json() == []


@pytest.mark.rf("RF-023")
def test_temperatura_por_http_reintento_no_duplica_y_fuera_de_rango_queda_abierta(clientes):
    bod = clientes["bodega-a"]
    clave = h()
    cuerpo = {"equipo": "refrigerador 1", "temperatura_c": 9, "minimo_c": 0, "maximo_c": 5, "temporada": "verano"}
    r1 = bod.post(f"{BASE}/A/temperaturas", json=cuerpo, headers=clave)
    r2 = bod.post(f"{BASE}/A/temperaturas", json=cuerpo, headers=clave)
    assert r1.status_code == 200 and r1.json() == r2.json()
    assert r1.json()["excepcion_abierta"] is True
    assert bod.post(f"{BASE}/A/temperaturas", json={**cuerpo, "minimo_c": 6}, headers=h()).status_code == 409


@pytest.mark.rf("RF-023")
def test_registro_sanitario_de_temperaturas_completo_inmutable_corregible_y_exportable(clientes):
    """Exigencia sanitaria: toda lectura queda (dentro o fuera de rango) con fecha, hora, equipo y
    responsable; no se edita ni se borra; una corrección es otra lectura enlazada con motivo;
    el período se consulta y se exporta a planilla para una fiscalización."""
    from servicio.cafeteria import lotes

    bod, adm = clientes["bodega-a"], clientes["administra"]
    base = {"equipo": "=vitrina 2", "minimo_c": 0, "maximo_c": 5, "temporada": "verano"}
    ok = bod.post(f"{BASE}/A/temperaturas", json={**base, "temperatura_c": 3}, headers=h()).json()
    mala = bod.post(f"{BASE}/A/temperaturas", json={**base, "temperatura_c": 50}, headers=h()).json()
    assert ok["fuera_de_rango"] is False and mala["excepcion_abierta"] is True
    # Corrección: exige motivo, no toca la original y solo se corrige una vez.
    ruta = f"{BASE}/temperaturas/{mala['registro_id']}/correccion"
    assert bod.post(ruta, json={"temperatura_c": 5}, headers=h()).status_code == 409
    clave = h()
    c1 = bod.post(ruta, json={"temperatura_c": 5, "motivo": "se digitó 50 en vez de 5"}, headers=clave)
    assert c1.status_code == 200 and c1.json() == bod.post(ruta, json={"temperatura_c": 5, "motivo": "se digitó 50 en vez de 5"},
                                                           headers=clave).json()
    assert bod.post(ruta, json={"temperatura_c": 4, "motivo": "otra"}, headers=h()).status_code == 409
    assert clientes["bodega-b"].post(ruta, json={"temperatura_c": 4, "motivo": "x"}, headers=h()).status_code in (403, 404)
    hoy = lotes.hoy().isoformat()  # fecha de Chile, como la registra el servicio (en CI el reloj está en UTC)
    historial = adm.get(f"{BASE}/A/temperaturas", params={"desde": "2020-01-01", "hasta": "2020-12-31"})
    assert historial.status_code == 200 and historial.json() == []
    filas = bod.get(f"{BASE}/A/temperaturas", params={"desde": "2026-01-01", "hasta": "2099-01-01"})
    assert filas.status_code == 409  # más de un año
    filas = {f["registro_id"]: f for f in adm.get(f"{BASE}/A/temperaturas", params={"desde": hoy, "hasta": hoy}).json()}
    original, correccion = filas[mala["registro_id"]], filas[c1.json()["registro_id"]]
    assert float(original["temperatura_c"]) == 50 and original["corregido_por"] == correccion["registro_id"]
    assert original["excepcion_abierta"] is False  # ya corregida
    assert correccion["corrige_a"] == mala["registro_id"] and correccion["motivo_correccion"] == "se digitó 50 en vez de 5"
    assert {f["responsable"] for f in filas.values()} == {"bodega-a"}
    assert all(f["fecha"] and f["hora"] for f in filas.values())
    # Nadie puede editar ni borrar una lectura, ni siquiera directo en la base.
    with psycopg.connect(clientes["url"], autocommit=True) as c:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("UPDATE registros_temperatura SET temperatura_c = 4 WHERE id = %s", (mala["registro_id"],))
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("DELETE FROM registros_temperatura WHERE id = %s", (mala["registro_id"],))
    # Planilla para fiscalización.
    r = adm.get(f"{BASE}/A/temperaturas.csv", params={"desde": hoy, "hasta": hoy})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    texto = r.content.decode("utf-8-sig")
    assert "Temperatura °C;Mínimo °C" in texto and "se digitó 50 en vez de 5" in texto and "50,00" in texto
    assert "'=vitrina 2" in texto  # una celda no se interpreta como fórmula
    assert bod.get(f"{BASE}/A/temperaturas.csv", params={"desde": "ayer", "hasta": hoy}).status_code == 400


@pytest.mark.rf("RF-033", "RF-004", "D-01")
def test_reclamo_y_nota_de_credito_por_http(clientes):
    adm, bod = clientes["administra"], clientes["bodega-a"]
    prv = _proveedor(clientes)
    folio = str(uuid.uuid4().int % 10**9)
    r = adm.post(f"{BASE}/facturas", json={"proveedor_id": prv, "folio": folio, "monto_total_clp": 5000,
                                           "lineas": [{"insumo_id": "leche", "cantidad": 5, "precio_unitario_clp": 1000}]},
                 headers=h())
    assert r.status_code == 200, r.text
    factura = r.json()["factura_id"]
    cuerpo = {"monto_clp": 1000, "motivo": "una caja llegó vencida"}
    assert adm.post(f"{BASE}/facturas/{factura}/reclamos", json=cuerpo).status_code == 400  # sin Idempotency-Key
    assert bod.post(f"{BASE}/facturas/{factura}/reclamos", json=cuerpo, headers=h()).status_code == 403
    assert adm.post(f"{BASE}/facturas/{factura}/reclamos", json={**cuerpo, "monto_clp": 9000}, headers=h()).status_code == 409
    clave = h()
    r1 = adm.post(f"{BASE}/facturas/{factura}/reclamos", json=cuerpo, headers=clave)
    r2 = adm.post(f"{BASE}/facturas/{factura}/reclamos", json=cuerpo, headers=clave)
    assert r1.status_code == 200 and r1.json() == r2.json()
    reclamo = r1.json()["reclamo_id"]
    assert reclamo in [x["reclamo_id"] for x in adm.get(f"{BASE}/reclamos").json()]
    assert bod.get(f"{BASE}/reclamos").status_code == 403
    nc = adm.post(f"{BASE}/notas-credito", json={"proveedor_id": prv, "folio": f"NC{folio}", "monto_total_clp": 1000,
                                                  "factura_id": factura, "motivo": "caja vencida"}, headers=h())
    assert nc.status_code == 200, nc.text
    assert (nc.json()["reclamo_id"], nc.json()["estado_reclamo"], nc.json()["saldo_factura_clp"]) == (reclamo, "acreditado", 4000)
    fila = next(x for x in adm.get(f"{BASE}/facturas", params={"proveedor_id": prv}).json() if x["factura_id"] == factura)
    assert (fila["notas_credito_clp"], fila["saldo_clp"], fila["reclamos_abiertos"]) == (1000, 4000, 0)
    assert adm.post(f"{BASE}/reclamos/{reclamo}/desistimiento", json={"motivo": "x"}).status_code == 409
    assert bod.get(f"{BASE}/facturas").status_code == 403


@pytest.mark.rf("RF-031", "RF-002", "RF-004")
def test_solicitud_de_compra_por_http_de_bodega_a_orden(clientes):
    bod, bod_b, caja, adm = clientes["bodega-a"], clientes["bodega-b"], clientes["cajera-a"], clientes["administra"]
    prv = _proveedor(clientes)
    cuerpo = {"lineas": [{"insumo_id": "leche", "cantidad": 12}], "motivo": "pedido semanal"}
    assert bod.post(f"{BASE}/A/solicitudes", json=cuerpo).status_code == 400  # sin Idempotency-Key
    assert caja.post(f"{BASE}/A/solicitudes", json=cuerpo, headers=h()).status_code == 403
    assert bod_b.post(f"{BASE}/A/solicitudes", json=cuerpo, headers=h()).status_code in (403, 404)
    r = bod.post(f"{BASE}/A/solicitudes", json=cuerpo, headers=h())
    assert r.status_code == 200, r.text
    sol = r.json()["solicitud_id"]
    assert sol in [s["solicitud_id"] for s in adm.get(f"{BASE}/A/solicitudes").json()]
    assert bod_b.get(f"{BASE}/A/solicitudes").status_code in (403, 404)
    assert bod.post(f"{BASE}/solicitudes/{sol}/orden", json={"proveedor_id": prv}, headers=h()).status_code == 403
    o = adm.post(f"{BASE}/solicitudes/{sol}/orden", json={"proveedor_id": prv}, headers=h())
    assert o.status_code == 200, o.text
    assert o.json()["orden_id"] in [x["orden_id"] for x in adm.get(f"{BASE}/A/ordenes").json()]
    assert adm.post(f"{BASE}/solicitudes/{sol}/rechazo", json={"motivo": "tarde"}).status_code == 409


@pytest.mark.rf("RF-031", "RF-004")
def test_sugerencia_de_compra_por_http(clientes):
    bod, adm = clientes["bodega-b"], clientes["administra"]
    prv = _proveedor(clientes)
    config = {"minimo": 2, "objetivo": 8, "canal": "directo", "proveedor_id": prv}
    assert bod.post(f"{BASE}/B/reposicion/torta", json=config).status_code == 403
    assert adm.post(f"{BASE}/B/reposicion/torta", json={**config, "proveedor_id": None}).status_code == 409
    assert adm.post(f"{BASE}/B/reposicion/torta", json=config).status_code == 200
    sugerida = bod.get(f"{BASE}/B/sugerencia").json()
    assert [(s["insumo_id"], float(s["sugerido"])) for s in sugerida] == [("torta", 8)]
    cuerpo = {"lineas": [{"insumo_id": "torta", "cantidad": 6}]}
    assert adm.post(f"{BASE}/B/sugerencia/autorizacion", json=cuerpo).status_code == 400  # sin Idempotency-Key
    assert bod.post(f"{BASE}/B/sugerencia/autorizacion", json=cuerpo, headers=h()).status_code == 403
    r = adm.post(f"{BASE}/B/sugerencia/autorizacion", json=cuerpo, headers=h())
    assert r.status_code == 200 and r.json()["ordenes"][0]["estado"] == "aprobada"
    assert r.json()["ordenes"][0]["orden_id"] in [p["id"] for p in adm.get(f"{BASE}/pedidos-contabilidad").json()]
    assert adm.get(f"{BASE}/pedidos-compras").status_code == 200 and bod.get(f"{BASE}/pedidos-compras").status_code == 403
    assert bod.get(f"{BASE}/pedidos-contabilidad").status_code == 403
    # RF-076 (CP-C01.03): la cafetería cambia la cantidad del encargo; queda la versión 2 y el reintento no duplica.
    orden = r.json()["ordenes"][0]["orden_id"]
    ruta = f"/cafeteria/encargos/orden/{orden}/revision"
    cambio = {"lineas": [{"insumo_id": "torta", "cantidad": 7, "proveedor_id": prv}], "motivo": "más demanda", "version_esperada": 1}
    assert adm.post(ruta, json=cambio).status_code == 400  # sin Idempotency-Key
    assert bod.post(ruta, json=cambio, headers=h()).status_code == 403
    assert adm.post(ruta, json={**cambio, "otro": 1}, headers=h()).status_code == 422
    assert adm.post("/cafeteria/encargos/factura/x/revision", json=cambio, headers=h()).status_code == 422
    clave = h()
    r1, r2 = (adm.post(ruta, json=cambio, headers=clave) for _ in range(2))
    assert r1.status_code == 200 and r1.json() == r2.json(), r1.text
    vigentes = adm.get("/cafeteria/encargos/B").json()
    assert [(e["version"], float(e["lineas"][0]["cantidad"])) for e in vigentes] == [(2, 7)]
    assert bod.get("/cafeteria/encargos/B").status_code == 403
    # ADR-0022: cómo se le pide al proveedor directo; el encargo lo muestra.
    pedido = f"{BASE}/proveedores/{prv}/pedido"
    assert bod.post(pedido, json={"canal": "web", "sitio": "https://proveedor.example"}).status_code == 403
    assert adm.post(pedido, json={"canal": "fax"}).status_code == 422
    assert adm.post(pedido, json={"canal": "web", "clave": "x"}).status_code == 422  # no se guardan claves
    assert adm.post(pedido, json={"canal": "web", "sitio": "proveedor.example"}).status_code == 409
    assert adm.post(pedido, json={"canal": "web", "sitio": "https://proveedor.example/pedidos"}).status_code == 200
    assert adm.get("/cafeteria/encargos/B").json()[0]["pedido_por"] == {
        "canal": "web", "sitio": "https://proveedor.example/pedidos", "whatsapp": None}


@pytest.mark.rf("INV", "RF-060", "RF-002")
def test_inventario_por_ubicacion_por_http(clientes):
    bod, bod_b, caja, adm = clientes["bodega-a"], clientes["bodega-b"], clientes["cajera-a"], clientes["administra"]
    ruta, prv = "/cafeteria/inventario", _proveedor(clientes)

    def en(cliente=bod):
        r = cliente.get(f"{ruta}/A")
        assert r.status_code == 200, r.text
        return next(p for p in r.json()["productos"] if p["insumo_id"] == "torta")

    antes = {u["ubicacion_id"]: float(u["saldo"]) for u in en()["ubicaciones"]}
    linea = {"insumo_id": "torta", "recibida": 5, "costo_unitario_clp": 900, "ubicacion_id": "BODEGA"}
    assert bod.post(f"{BASE}/A/recepciones", json={"proveedor_id": prv, "lineas": [{**linea, "ubicacion_id": "NO"}]}, headers=h()).status_code == 404
    assert bod.post(f"{BASE}/A/recepciones", json={"proveedor_id": prv, "lineas": [linea]}, headers=h()).status_code == 200
    cuerpo = {"insumo_id": "torta", "cantidad": 2}
    assert caja.post(f"{ruta}/A/traslados", json=cuerpo).status_code == 400  # sin Idempotency-Key
    for malo in ({**cuerpo, "cantidad": 0}, {**cuerpo, "cantidad": "NaN"}, {**cuerpo, "otro": 1}):
        assert caja.post(f"{ruta}/A/traslados", json=malo, headers=h()).status_code == 422
    assert bod_b.post(f"{ruta}/A/traslados", json=cuerpo, headers=h()).status_code in (403, 404)
    assert bod_b.get(f"{ruta}/A").status_code in (403, 404)
    assert caja.post(f"{ruta}/A/traslados", json={**cuerpo, "insumo_id": "no-existe"}, headers=h()).status_code == 404
    assert caja.post(f"{ruta}/A/traslados", json={**cuerpo, "cantidad": 999999}, headers=h()).status_code == 409
    clave = h()
    t1, t2 = (caja.post(f"{ruta}/A/traslados", json=cuerpo, headers=clave) for _ in range(2))
    assert t1.status_code == 200 and t1.json() == t2.json()
    ahora = {u["ubicacion_id"]: float(u["saldo"]) for u in en()["ubicaciones"]}
    assert ahora == {"BODEGA": antes["BODEGA"] + 3, "COCINA": antes["COCINA"] + 2}
    # Los valores solo los ven administración, finanzas y gerencia.
    assert "valor_clp" not in en() and "precio_clp" not in en()["ubicaciones"][0] and float(en(adm)["precio_clp"]) == 900
    assert all("costo_unitario_clp" not in m for m in bod.get(f"{ruta}/A/movimientos").json())
    traslado = t1.json()["traslado_id"]
    assert bod.post(f"{ruta}/traslados/{traslado}/anulacion", json={"motivo": "me equivoqué de producto"}).status_code == 403
    assert adm.post(f"{ruta}/traslados/{traslado}/anulacion", json={"motivo": "me equivoqué de producto"}).status_code == 200
    baja = {"ubicacion_id": "BODEGA", "insumo_id": "torta", "cantidad": 1, "tipo": "danado", "motivo": "=se cayó"}
    assert bod.post(f"{ruta}/A/bajas", json=baja, headers=h()).status_code == 403
    assert adm.post(f"{ruta}/A/bajas", json=baja, headers=h()).status_code == 200
    planillas = ("inventario.csv", "movimientos.csv", "movimientos.csv?tipo=traslados", "movimientos.csv?tipo=mermas", "diferencias/2026/12.csv")
    textos = {}
    for p in planillas:
        r = adm.get(f"{ruta}/A/reportes/{p}")
        assert r.status_code == 200 and r.content.startswith(b"\xef\xbb\xbf"), p
        textos[p] = r.text
    assert "Valor Bodega" in textos["inventario.csv"] and "Valor" not in bod.get(f"{ruta}/A/reportes/inventario.csv").text
    assert "'=se cayó" in textos["movimientos.csv?tipo=mermas"]  # Excel no lo lee como fórmula
    assert adm.get(f"{ruta}/A/diferencias/2026/13").status_code == 409
    config = f"{ruta}/insumos/torta/guardado"
    assert bod.post(config, json={"guardado": False}).status_code == 403 and adm.post(config, json={"guardado": False}).status_code == 200
    assert bod.get(f"{BASE}/A/pedidos-por-recibir").status_code == 200 and caja.get(f"{BASE}/A/pedidos-por-recibir").status_code == 403


@pytest.mark.rf("RF-034", "RF-060")
def test_pagos_a_proveedores_por_http(clientes):
    ruta, adm, caja = "/cafeteria/pagos-proveedores", clientes["administra"], clientes["cajera-a"]
    prv = _proveedor(clientes)
    folio = f"=F{uuid.uuid4().hex[:6]}"  # un folio que Excel leería como fórmula
    f = adm.post(f"{BASE}/facturas", json={"proveedor_id": prv, "folio": folio, "monto_total_clp": 5000, "fecha_vencimiento": "2099-12-31",
                                           "lineas": [{"insumo_id": "leche", "cantidad": 1}]}, headers=h()).json()["factura_id"]
    pago = {"proveedor_id": prv, "fecha": "2026-12-01", "medio": "transferencia", "comprobante": f"T{uuid.uuid4().hex[:6]}",
            "monto_clp": 2000, "aplicaciones": [{"factura_id": f, "monto_clp": 2000}]}
    assert caja.get(ruta).status_code in (403, 404) and caja.post(ruta, json=pago, headers=h()).status_code in (403, 404)
    assert adm.post(ruta, json=pago).status_code == 400  # sin Idempotency-Key
    for malo in ({"monto_clp": 0}, {"monto_clp": 2000.5}, {"medio": "trueque"}, {"fecha": "ayer"}, {"fecha": "2999-01-01"}, {"extra": 1}):
        assert adm.post(ruta, json={**pago, **malo}, headers=h()).status_code == 422
    clave = h()
    r1, r2 = (adm.post(ruta, json=pago, headers=clave) for _ in range(2))
    assert r1.status_code == 200 and r1.json() == r2.json(), r1.text
    fila = next(x for x in adm.get(ruta).json()["facturas"] if x["factura_id"] == f)
    assert (fila["saldo_clp"], fila["estado"], fila["fecha_vencimiento"]) == (3000, "parcial", "2099-12-31")
    periodo = {"desde": "2026-01-01", "hasta": "2099-12-31"}
    planilla = adm.get(f"{ruta}/movimientos.csv", params=periodo)
    assert planilla.status_code == 200 and f"'{folio}" in planilla.text and pago["comprobante"] in planilla.text
    assert caja.get(f"{ruta}/movimientos.csv", params=periodo).status_code in (403, 404)
    assert adm.post(f"{ruta}/facturas/{f}/datos", json={"fecha_vencimiento": "2099-01-15"}).status_code == 200
    anulacion = f"{ruta}/{r1.json()['pago_id']}/anulacion"
    assert adm.post(anulacion, json={"motivo": "corto"}).status_code == 422
    assert adm.post(anulacion, json={"motivo": "anotado por error"}).status_code == 200
    assert adm.post(anulacion, json={"motivo": "anotado por error"}).status_code == 409


@pytest.mark.rf("RF-030", "RF-072", "RF-060")
def test_lista_semanal_por_http(clientes):
    adm, ruta = clientes["administra"], f"{BASE}/B/lista-semanal"
    assert adm.post(f"{BASE}/B/reposicion/leche", json={"minimo": 5000, "objetivo": 12000, "canal": "compras", "factor_compra": 1000},
                   headers=h()).status_code == 200
    e = adm.get(ruta).json()
    assert e["guardada"] is None and e["impedimento"]
    assert next(l for l in e["ahora"]["lineas"] if l["insumo_id"] == "leche")["estado"] == "agotado"
    assert all("mercado" in l for l in e["ahora"]["lineas"])  # RF-075: precio de Chillán junto a lo que hay que comprar
    assert adm.post(ruta).status_code == 409  # sin cierre de caja
    assert clientes["bodega-a"].get(ruta).status_code == 404  # otro local
    assert clientes["bodega-b"].post(ruta).status_code == 403
    planilla = adm.get(f"{BASE}/B/lista-compras.csv")
    assert planilla.status_code == 200 and "Leche;Agotado;0;0;0;ml;0;0;5000;12000;0;12;Encargado de compras" in planilla.text


@pytest.mark.rf("RF-071", "CP-05.07", "RF-004")
def test_correcciones_de_supervisor_por_http(clientes):
    bod, adm, sup = clientes["bodega-a"], clientes["administra"], clientes["supervisora-a"]
    ruta, prv = "/cafeteria/correcciones", _proveedor(clientes)
    r = bod.post(f"{BASE}/A/recepciones", json={"proveedor_id": prv, "lineas": [{"insumo_id": "torta", "recibida": 8}]}, headers=h())
    assert r.status_code == 200, r.text
    rec = r.json()["recepcion_id"]
    f = adm.post(f"{BASE}/facturas", json={"proveedor_id": prv, "tipo_dte": 33, "folio": f"C-{uuid.uuid4().hex[:6]}",
                                           "monto_total_clp": 8000, "lineas": [{"insumo_id": "torta", "cantidad": 8,
                                                                                "precio_unitario_clp": 1000}]}, headers=h())
    assert f.status_code == 200, f.text
    fac = f.json()["factura_id"]
    cantidad, importe = {"nueva": 7, "motivo": "llegó una torta menos"}, {"nuevo_clp": 7000, "motivo": "una torta no llegó"}
    assert sup.post(f"{ruta}/recepciones/{rec}/lineas/1", json=cantidad).status_code == 400  # sin Idempotency-Key
    for cliente in (bod, adm):
        assert cliente.post(f"{ruta}/recepciones/{rec}/lineas/1", json=cantidad, headers=h()).status_code == 403
        assert cliente.post(f"{ruta}/facturas/{fac}", json=importe, headers=h()).status_code == 403
    assert sup.post(f"{ruta}/facturas/{fac}", json={**importe, "nuevo_clp": 9000}, headers=h()).status_code == 409
    assert sup.post(f"{ruta}/facturas/{fac}", json={**importe, "otro": 1}, headers=h()).status_code == 422
    clave = h()
    r1, r2 = (sup.post(f"{ruta}/recepciones/{rec}/lineas/1", json=cantidad, headers=clave) for _ in range(2))
    assert r1.status_code == 200 and r1.json() == r2.json()
    assert sup.post(f"{ruta}/facturas/{fac}", json=importe, headers=h()).status_code == 200
    vista = sup.get(f"{ruta}/A").json()
    assert next(x for x in vista["facturas"] if x["factura_id"] == fac)["reconocido_clp"] == 7000
    assert sup.get(f"{ruta}/B").status_code in (403, 404)
    hist = adm.get(f"{ruta}/A/historial")
    assert hist.status_code == 200 and len(hist.json()) == 2
    assert bod.get(f"{ruta}/A/historial").status_code == 403
    planilla = adm.get(f"{ruta}/A/historial.csv")
    assert planilla.status_code == 200 and "llegó una torta menos" in planilla.text and "Movimiento compensatorio" in planilla.text


@pytest.mark.rf("RF-075", "CP-C01.02", "RF-004")
def test_precios_de_mercado_por_http(clientes):
    bod, adm = clientes["bodega-a"], clientes["administra"]
    ruta, prv = "/cafeteria/precios", _proveedor(clientes)
    ref = {"insumo_id": "torta", "comercio": "Unimarc", "producto": "Torta sintética", "precio_clp": 1190, "contenido": 1,
           "tipo_precio": "oferta", "fecha_consulta": "2026-12-02"}
    assert adm.post(f"{ruta}/A/referencias", json=ref).status_code == 400  # sin Idempotency-Key
    assert bod.post(f"{ruta}/A/referencias", json=ref, headers=h()).status_code == 403
    assert adm.post(f"{ruta}/A/referencias", json={**ref, "otro": 1}, headers=h()).status_code == 422
    clave = h()
    r1, r2 = (adm.post(f"{ruta}/A/referencias", json=ref, headers=clave) for _ in range(2))
    assert r1.status_code == 200 and r1.json() == r2.json() and r1.json()["neto_por_unidad"] == "1000.0000"
    cot = {"proveedor_id": prv, "insumo_id": "torta", "precio_clp": 900, "contenido": 1, "fecha": "2026-12-01"}
    assert adm.post(f"{ruta}/A/cotizaciones", json=cot, headers=h()).status_code == 200
    fila = next(x for x in adm.get(f"{ruta}/A").json() if x["insumo_id"] == "torta")
    assert fila["mercado"]["comercio"] == "Unimarc" and fila["mercado"]["referencias"] >= 1
    detalle = adm.get(f"{ruta}/A/insumos/torta").json()
    assert detalle["cotizaciones"][0]["proveedor_id"] == prv and detalle["referencias"]
    assert bod.get(f"{ruta}/A").status_code == 403
    planilla = adm.get(f"{ruta}/A/comparacion.csv")
    assert planilla.status_code == 200 and "Mercado más bajo" in planilla.text
