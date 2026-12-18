"""QR de mesa con token opaco y PIN de presencia (ADR-0020, SDD-17 / RF-050): opacidad, caducidad, rotación, PIN, bloqueo, canal."""
from __future__ import annotations

import json
import uuid

import psycopg
import pytest

from servicio.public import mesa_qr
from servicio.public.tests.test_api_publica import EMP, TOKEN, _auth, _publicar_revision, clientes  # noqa: F401

SECRETO = "secreto-de-prueba-del-qr-de-mesa-0123456789"
pytestmark = [pytest.mark.postgres]


def _pedido(clientes, token=None, pin=None, clave=None, **extra):
    cuerpo = {"items": [{"id": "espresso", "quantity": 1}], **extra}
    if token is not None:
        cuerpo["mesaToken"] = token
    if pin is not None:
        cuerpo["mesaPin"] = pin
    return clientes["cliente"].post("/api/v1/public/orders", json=cuerpo,
                                    headers={**_auth(), "Idempotency-Key": clave or uuid.uuid4().hex})


def _codigo(r):
    detalle = r.json().get("detail")
    return detalle.get("codigo") if isinstance(detalle, dict) else None


def _nucleo(clientes, usuario="ger_id"):
    from servicio.cafeteria.operacion import Nucleo
    from servicio.core.permisos import cargar_actor
    c = psycopg.connect(clientes["url"], autocommit=True)
    return c, Nucleo(c), cargar_actor(c, clientes[usuario])


def _emitir(clientes, usuario="ger_id", mesa="M1"):
    c, n, actor = _nucleo(clientes, usuario)
    with c:
        return mesa_qr.emitir(n, SECRETO, actor, EMP, "CENTRO", mesa)


def _liberar_mesa(clientes, mesa="M1"):
    with psycopg.connect(clientes["url"], autocommit=True) as c:
        c.execute("UPDATE cuentas SET estado = 'anulada' WHERE mesa_id = %s AND estado = 'abierta'", (mesa,))
        c.execute("UPDATE mesas_qr SET fallos = 0, bloqueada_hasta = NULL WHERE mesa_id = %s", (mesa,))


@pytest.fixture(scope="module", autouse=True)
def _carta(clientes):
    _publicar_revision(clientes, motivo="carta para QR")


# ------------------------------------------------------------------ capa A: firma, caducidad, rotación
@pytest.mark.rf("RF-050", "SDD-17")
def test_token_es_opaco_aleatorio_y_solo_se_guarda_su_huella(clientes):
    _liberar_mesa(clientes)
    a, b = _emitir(clientes), _emitir(clientes)
    assert a["token"] != b["token"] and len(a["token"]) >= 43
    for legible in ("M1", EMP, "CENTRO", "|"):                       # no revela empresa, sucursal ni mesa
        assert legible not in a["token"]
    with psycopg.connect(clientes["url"]) as c:
        huella = c.execute("SELECT token_hash FROM mesas_qr WHERE mesa_id = 'M1'").fetchone()[0]
    assert huella == mesa_qr.hash_token(SECRETO, b["token"]) and b["token"] not in huella and len(huella) == 64
    with psycopg.connect(clientes["url"], autocommit=True) as c:      # deja la mesa como estaba: sin QR emitido
        c.execute("DELETE FROM mesas_qr WHERE mesa_id = 'M1'")


@pytest.mark.rf("RF-050", "SDD-17")
def test_hash_token_depende_del_secreto_y_exige_secreto_valido():
    t = mesa_qr.nuevo_token()
    assert mesa_qr.hash_token(SECRETO, t) != mesa_qr.hash_token("otro-secreto-distinto-de-32-caracteres-aaaa", t)
    for secreto in (None, "", "corto"):
        with pytest.raises(mesa_qr.QrNoConfigurado):
            mesa_qr.hash_token(secreto, t)


@pytest.mark.rf("RF-050", "SDD-17")
def test_pedido_con_qr_firmado_y_pin_va_a_la_mesa_y_replay_es_idempotente(clientes):
    qr = _emitir(clientes)
    assert qr["epoca"] == 1 and len(qr["pin"]) == 4 and qr["pin"].isdigit()
    clave = uuid.uuid4().hex
    r1 = _pedido(clientes, qr["token"], qr["pin"], clave=clave)
    assert r1.status_code == 202, r1.text
    assert "mesa" not in json.dumps(r1.json()).lower()           # la respuesta pública no revela la mesa
    r2 = _pedido(clientes, qr["token"], qr["pin"], clave=clave)  # reintento con la misma clave: no es "mesa ocupada"
    assert r2.status_code == 202 and r2.json() == r1.json()
    with psycopg.connect(clientes["url"]) as c:
        assert c.execute("SELECT count(*) FROM cuentas WHERE mesa_id = 'M1' AND estado = 'abierta'").fetchone()[0] == 1


@pytest.mark.rf("RF-050", "SDD-17")
def test_mesa_ocupada_no_recibe_otra_cuenta_por_qr(clientes):
    qr = _emitir(clientes)
    _liberar_mesa(clientes)
    assert _pedido(clientes, qr["token"], qr["pin"]).status_code == 202
    otro = _pedido(clientes, qr["token"], qr["pin"])
    assert otro.status_code == 409 and _codigo(otro) == "mesa_ocupada"
    with psycopg.connect(clientes["url"]) as c:
        assert c.execute("SELECT count(*) FROM cuentas WHERE mesa_id = 'M1' AND estado = 'abierta'").fetchone()[0] == 1
    _liberar_mesa(clientes)
    assert _pedido(clientes, qr["token"], qr["pin"]).status_code == 202  # liberada la cuenta, vuelve a recibir


@pytest.mark.rf("RF-050", "SDD-17")
def test_rotar_invalida_el_qr_anterior(clientes):
    _liberar_mesa(clientes)
    viejo = _emitir(clientes)
    nuevo = _emitir(clientes)
    assert nuevo["epoca"] == viejo["epoca"] + 1
    r = _pedido(clientes, viejo["token"], viejo["pin"])
    assert r.status_code == 422 and _codigo(r) == "qr_invalido"
    assert _pedido(clientes, nuevo["token"], nuevo["pin"]).status_code == 202
    _liberar_mesa(clientes)


@pytest.mark.rf("RF-050", "SDD-17")
def test_qr_inventado_ajeno_o_vencido_se_rechaza_por_http(clientes):
    _liberar_mesa(clientes)
    qr = _emitir(clientes)
    casos = {
        "un carácter cambiado": qr["token"][:-1] + ("A" if qr["token"][-1] != "A" else "B"),
        "token aleatorio nunca emitido": mesa_qr.nuevo_token(),
        "formato basura": "x" * 30,
        "token legible de la versión anterior": "TTEtQ0VOVFJPfE0xfDF8OTk5OTk5OTk5OQ.firmaantigua0123456789",
    }
    for nombre, token in casos.items():
        r = _pedido(clientes, token, qr["pin"])
        assert r.status_code == 422 and _codigo(r) == "qr_invalido", f"{nombre}: {r.status_code} {r.text}"
    with psycopg.connect(clientes["url"], autocommit=True) as c:             # vencido
        c.execute("UPDATE mesas_qr SET expira_en = clock_timestamp() - interval '1 second' WHERE mesa_id = 'M1'")
    r = _pedido(clientes, qr["token"], qr["pin"])
    assert r.status_code == 422 and _codigo(r) == "qr_invalido"
    with psycopg.connect(clientes["url"], autocommit=True) as c:
        c.execute("UPDATE mesas_qr SET expira_en = clock_timestamp() + interval '1 day' WHERE mesa_id = 'M1'")
    with psycopg.connect(clientes["url"]) as c:
        assert c.execute("SELECT count(*) FROM cuentas WHERE mesa_id = 'M1' AND estado = 'abierta'").fetchone()[0] == 0
    _liberar_mesa(clientes)


# ------------------------------------------------------------------ capa B: PIN de presencia y bloqueo
@pytest.mark.rf("RF-050", "SDD-17")
def test_pin_obligatorio_incorrecto_y_bloqueo_por_intentos(clientes):
    _liberar_mesa(clientes)
    qr = _emitir(clientes)
    assert _pedido(clientes, qr["token"]).status_code == 422                      # sin PIN
    assert _pedido(clientes, pin="1234").status_code == 422                       # PIN sin token
    malo = "0000" if qr["pin"] != "0000" else "1111"
    for _ in range(mesa_qr.MAX_FALLOS - 1):
        r = _pedido(clientes, qr["token"], malo)
        assert r.status_code == 422 and _codigo(r) == "pin_incorrecto"
    ultimo = _pedido(clientes, qr["token"], malo)                                  # el 5.º fallo bloquea
    assert ultimo.status_code == 429 and _codigo(ultimo) == "mesa_bloqueada"
    bloqueada = _pedido(clientes, qr["token"], qr["pin"])                           # ni con el PIN correcto
    assert bloqueada.status_code == 429 and _codigo(bloqueada) == "mesa_bloqueada"
    with psycopg.connect(clientes["url"], autocommit=True) as c:                    # vence el bloqueo
        c.execute("UPDATE mesas_qr SET bloqueada_hasta = clock_timestamp() - interval '1 second' WHERE mesa_id = 'M1'")
    assert _pedido(clientes, qr["token"], qr["pin"]).status_code == 202
    _liberar_mesa(clientes)


@pytest.mark.rf("RF-050", "SDD-17")
def test_un_acierto_reinicia_el_contador_de_fallos(clientes):
    _liberar_mesa(clientes)
    qr = _emitir(clientes)
    malo = "0000" if qr["pin"] != "0000" else "1111"
    for _ in range(mesa_qr.MAX_FALLOS - 1):
        assert _pedido(clientes, qr["token"], malo).status_code == 422
    assert _pedido(clientes, qr["token"], qr["pin"]).status_code == 202
    _liberar_mesa(clientes)
    for _ in range(mesa_qr.MAX_FALLOS - 1):                                        # vuelve a tener sus 4 intentos
        assert _pedido(clientes, qr["token"], malo).status_code == 422
    _liberar_mesa(clientes)


@pytest.mark.rf("RF-050", "SDD-17")
def test_el_pin_no_se_guarda_en_claro_ni_el_token_en_auditoria(clientes):
    _liberar_mesa(clientes)
    qr = _emitir(clientes)
    assert _pedido(clientes, qr["token"], qr["pin"]).status_code == 202
    with psycopg.connect(clientes["url"]) as c:
        pin_hash = c.execute("SELECT pin_hash FROM mesas_qr WHERE mesa_id = 'M1'").fetchone()[0]
        assert pin_hash != qr["pin"] and len(pin_hash) == 64
        auditoria = json.dumps(c.execute("SELECT datos FROM auditoria_operaciones").fetchall(), default=str)
        idem = json.dumps(c.execute("SELECT * FROM claves_idempotencia").fetchall(), default=str)
    for secreto in (qr["token"], SECRETO):
        assert secreto not in auditoria and secreto not in idem
    assert f'"mesaPin"' not in idem
    _liberar_mesa(clientes)


# ------------------------------------------------------------------ capa C: canal y permisos
@pytest.mark.rf("RF-050", "RF-060")
def test_caja_cierra_y_reabre_el_canal_qr_pero_no_emite(clientes):
    from servicio.core.permisos import Denegado, NoEncontrado
    _liberar_mesa(clientes)
    qr = _emitir(clientes)
    c, n, caja = _nucleo(clientes, "caja_id")
    with c:
        with pytest.raises(Denegado):
            mesa_qr.emitir(n, SECRETO, caja, EMP, "CENTRO", "M1")                  # emitir/rotar: solo administración y gerencia
        assert mesa_qr.gestionar(n, SECRETO, caja, EMP, "CENTRO", "M1", "cerrar")["canal_qr"] == "cerrado"
        assert mesa_qr.gestionar(n, SECRETO, caja, EMP, "CENTRO", "M1", "cerrar")["canal_qr"] == "cerrado"  # idempotente
        r = _pedido(clientes, qr["token"], qr["pin"])
        assert r.status_code == 409 and _codigo(r) == "qr_cerrado"
        assert mesa_qr.gestionar(n, SECRETO, caja, EMP, "CENTRO", "M1", "abrir")["canal_qr"] == "abierto"
        with pytest.raises(NoEncontrado):
            mesa_qr.gestionar(n, SECRETO, caja, EMP, "CENTRO", "NOEXISTE", "cerrar")
    assert _pedido(clientes, qr["token"], qr["pin"]).status_code == 202
    _liberar_mesa(clientes)


@pytest.mark.rf("RF-050")
def test_emitir_deja_auditoria_sin_secretos_y_mesa_inexistente_es_404(clientes):
    from servicio.core.permisos import NoEncontrado
    qr = _emitir(clientes)
    with psycopg.connect(clientes["url"]) as c:
        filas = c.execute("SELECT accion, actor FROM auditoria_operaciones WHERE accion IN ('emitir_qr_mesa', 'cerrar_canal_qr', 'abrir_canal_qr')").fetchall()
        assert any(f[0] == "emitir_qr_mesa" for f in filas)
    c, n, gerente = _nucleo(clientes)
    with c, pytest.raises(NoEncontrado):
        mesa_qr.emitir(n, SECRETO, gerente, EMP, "CENTRO", "NO-EXISTE")
    assert qr["pin"].isdigit()


@pytest.mark.rf("RF-050")
def test_sin_secreto_configurado_no_se_emite_ni_se_acepta_mesa(clientes):
    c, n, gerente = _nucleo(clientes)
    with c, pytest.raises(mesa_qr.QrNoConfigurado):
        mesa_qr.emitir(n, None, gerente, EMP, "CENTRO", "M1")


@pytest.mark.rf("RF-050", "RF-052", "SDD-17")
def test_qr_de_otra_sucursal_se_rechaza_y_cada_sucursal_opera_aislada(clientes):
    from servicio.cafeteria.operacion import Nucleo
    from servicio.core.permisos import cargar_actor

    _liberar_mesa(clientes)
    qr_centro = _emitir(clientes, mesa="M1")
    with psycopg.connect(clientes["url"], autocommit=True) as c:
        c.execute(
            "INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) "
            "VALUES (%s, 'NORTE', 'CAFETERIA', 'Local Norte', true) ON CONFLICT DO NOTHING",
            (EMP,),
        )
        c.execute(
            "INSERT INTO mesas (empresa_id, sucursal_id, id, nombre) "
            "VALUES (%s, 'NORTE', 'M1', 'Mesa 1 Norte') ON CONFLICT DO NOTHING",
            (EMP,),
        )
        n = Nucleo(c)
        gerente = cargar_actor(c, clientes["ger_id"])
        n.publicar_producto(gerente, EMP, "espresso_norte", "Espresso Norte", 2300, "barra", {"cafe": 9}, ["NORTE"])
        n.publicar_catalogo_publico(gerente, EMP, "NORTE", motivo="carta norte para prueba QR")
        qr_norte = mesa_qr.emitir(n, SECRETO, gerente, EMP, "NORTE", "M1")

    # Token emitido para NORTE presentado en CENTRO -> 422 qr_invalido
    r_norte_en_centro = _pedido(clientes, qr_norte["token"], qr_norte["pin"])
    assert r_norte_en_centro.status_code == 422 and _codigo(r_norte_en_centro) == "qr_invalido"

    # Token emitido para CENTRO presentado en ?branch=NORTE -> 422 qr_invalido
    r_centro_en_norte = clientes["cliente"].post(
        "/api/v1/public/orders?branch=NORTE",
        json={"items": [{"id": "espresso_norte", "quantity": 1}], "mesaToken": qr_centro["token"], "mesaPin": qr_centro["pin"]},
        headers={**_auth(), "Idempotency-Key": uuid.uuid4().hex},
    )
    assert r_centro_en_norte.status_code == 422 and _codigo(r_centro_en_norte) == "qr_invalido"

    # Token emitido para NORTE presentado en ?branch=NORTE -> 202 y abre cuenta solo en NORTE
    r_norte_ok = clientes["cliente"].post(
        "/api/v1/public/orders?branch=NORTE",
        json={"items": [{"id": "espresso_norte", "quantity": 1}], "mesaToken": qr_norte["token"], "mesaPin": qr_norte["pin"]},
        headers={**_auth(), "Idempotency-Key": uuid.uuid4().hex},
    )
    assert r_norte_ok.status_code == 202, r_norte_ok.text
    with psycopg.connect(clientes["url"], autocommit=True) as c:
        abiertas_centro = c.execute(
            "SELECT count(*) FROM cuentas WHERE sucursal_id = 'CENTRO' AND mesa_id = 'M1' AND estado = 'abierta'"
        ).fetchone()[0]
        abiertas_norte = c.execute(
            "SELECT count(*) FROM cuentas WHERE sucursal_id = 'NORTE' AND mesa_id = 'M1' AND estado = 'abierta'"
        ).fetchone()[0]
        assert abiertas_centro == 0 and abiertas_norte == 1
        c.execute("UPDATE cuentas SET estado = 'anulada' WHERE sucursal_id = 'NORTE' AND estado = 'abierta'")
