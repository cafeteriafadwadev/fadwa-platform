"""Rate limit directo por IP y monitoreo de abuso en /api/v1/public (ADR-0020)."""
from __future__ import annotations

import logging
import uuid

import pytest

from servicio.public.limite import LimitadorPublico, MonitorAbusoPublico, VentanaTasa
from servicio.public.tests.test_api_publica import TOKEN, _auth, _publicar_revision, clientes  # noqa: F401


def test_ventana_tasa_permite_bloquea_y_recupera_al_vencer():
    reloj = [100.0]
    v = VentanaTasa(maximo=2, segundos=60.0, reloj=lambda: reloj[0])
    assert v.permitir("10.0.0.1") == (True, 0)
    reloj[0] = 110.0
    assert v.permitir("10.0.0.1") == (True, 0)
    ok, espera = v.permitir("10.0.0.1")
    assert not ok and espera == 50
    assert v.permitir("10.0.0.2") == (True, 0)  # otra IP independiente
    reloj[0] = 160.0
    assert v.permitir("10.0.0.1") == (True, 0)


def test_ventana_tasa_cero_deshabilita_limite():
    v = VentanaTasa(maximo=0, segundos=60.0)
    for _ in range(25):
        assert v.permitir("10.0.0.1") == (True, 0)


def test_monitor_abuso_registra_y_alerta_una_vez_por_ventana(caplog):
    reloj = [50.0]
    mon = MonitorAbusoPublico(umbral=5, ventana_s=300.0, reloj=lambda: reloj[0])
    with caplog.at_level(logging.WARNING, logger="servicio.seguridad"):
        assert not mon.registrar("10.0.0.9", "qr_invalido", sucursal="CENTRO")["alertado"]
        assert not mon.registrar("10.0.0.9", "pin_incorrecto", sucursal="CENTRO")["alertado"]
        # mesa_bloqueada pesa 3 => 1 + 1 + 3 = 5 -> cruza umbral y alerta
        r = mon.registrar("10.0.0.9", "mesa_bloqueada", sucursal="CENTRO")
        assert r["alertado"] is True and r["puntaje"] == 5
        # Segunda vez en la misma ventana no vuelve a alertar
        assert not mon.registrar("10.0.0.9", "qr_invalido", sucursal="CENTRO")["alertado"]
        # Al expirar la ventana vuelve a poder alertar
        reloj[0] = 400.0
        assert not mon.registrar("10.0.0.9", "mesa_bloqueada", sucursal="CENTRO")["alertado"]
        assert mon.registrar("10.0.0.9", "limite_tasa", sucursal="CENTRO")["alertado"] is True
    assert mon.resumen()["qr_invalido"] == 2
    assert mon.resumen()["mesa_bloqueada"] == 2
    alertas = [rec for rec in caplog.records if getattr(rec, "evento", None) == "alerta_abuso_publico"]
    assert len(alertas) == 2


@pytest.mark.postgres
@pytest.mark.rf("RF-050", "SDD-17")
def test_http_rate_limit_lectura_y_pedidos_independientes_con_alerta(clientes, caplog):
    _publicar_revision(clientes, motivo="carta para prueba rate limit")
    app = clientes["app"]
    lim_previo = app.state.limite_publico
    mon_previo = app.state.monitor_abuso_publico
    try:
        app.state.limite_publico = LimitadorPublico(max_pedidos_min=2, max_lecturas_min=3, ventana_s=60.0)
        app.state.monitor_abuso_publico = MonitorAbusoPublico(umbral=3, ventana_s=300.0)

        # Lecturas: 3 permitidas, la 4ª da 429 con Retry-After
        for _ in range(3):
            r = clientes["cliente"].get("/api/v1/public/catalog", headers=_auth())
            assert r.status_code == 200
        r4 = clientes["cliente"].get("/api/v1/public/catalog", headers=_auth())
        assert r4.status_code == 429
        assert r4.json()["detail"]["codigo"] == "limite_tasa"
        assert int(r4.headers["retry-after"]) >= 1

        # Presupuesto de pedidos es independiente del de lecturas: 2 permitidos, el 3º da 429
        with caplog.at_level(logging.WARNING, logger="servicio.seguridad"):
            for _ in range(2):
                rp = clientes["cliente"].post(
                    "/api/v1/public/orders",
                    json={"items": [{"id": "espresso", "quantity": 1}], "mesaToken": "tok-inventado", "mesaPin": "1234"},
                    headers={**_auth(), "Idempotency-Key": uuid.uuid4().hex},
                )
                assert rp.status_code == 422
                assert rp.json()["detail"]["codigo"] == "qr_invalido"
            rp3 = clientes["cliente"].post(
                "/api/v1/public/orders",
                json={"items": [{"id": "espresso", "quantity": 1}]},
                headers={**_auth(), "Idempotency-Key": uuid.uuid4().hex},
            )
            assert rp3.status_code == 429
            assert rp3.json()["detail"]["codigo"] == "limite_tasa"

        resumen = app.state.monitor_abuso_publico.resumen()
        assert resumen["qr_invalido"] == 2
        assert resumen["limite_tasa"] == 2
        # Ningún log contiene el token ni el PIN
        for rec in caplog.records:
            assert "tok-inventado" not in rec.getMessage()
            assert "1234" not in rec.getMessage()
    finally:
        app.state.limite_publico = lim_previo
        app.state.monitor_abuso_publico = mon_previo
