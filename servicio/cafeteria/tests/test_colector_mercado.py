"""Pruebas del colector oficial autorizado y listados de mercado (RF-077, RF-085, SDD-14)."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from servicio.cafeteria.colector_mercado import (
    parsear_html_publico,
    robots_permite,
    parsear_payload_oficial,
    sincronizar_fuente_oficial,
    validar_url_publica_https,
)
from servicio.cafeteria.inteligencia_mercado import InteligenciaMercado
from servicio.cafeteria.operacion import TransicionInvalida
from servicio.cafeteria.tests.test_abastecimiento import (  # noqa: F401 - fixtures compartidas
    EMP, URL_SERVIDOR, actor, c, k, sucursal, url,
)


def test_parseo_graph_api_y_catalogo_publico():
    graph = {
        "data": [
            {
                "id": "ig-1001",
                "caption": "Nuevo cold brew vainilla $3.900",
                "permalink": "https://graph.example/p/1001",
                "like_count": 42,
                "comments_count": 5,
            }
        ]
    }
    res_g = parsear_payload_oficial("https://graph.example/feed", graph)
    assert len(res_g) == 1
    assert res_g[0]["referencia_externa"] == "ig-1001"
    assert res_g[0]["interacciones_proxy"] == 47
    assert "cold brew" in res_g[0]["texto"]

    catalogo = {
        "categories": [
            {"title": "Cafés", "items": [{"id": "esp", "title": "Espresso", "price": 2400, "description": "Doble"}]}
        ]
    }
    res_c = parsear_payload_oficial("https://cafe.example/api/menu", catalogo)
    assert len(res_c) == 1
    assert "[Cafés] Espresso · $2400 CLP" in res_c[0]["texto"]


def test_ssrf_rechaza_http_y_direcciones_locales_o_privadas():
    for mala in (
        "http://cafe.example/api/menu",
        "https://localhost/api",
        "https://127.0.0.1/api",
        "https://169.254.169.254/latest/meta-data",
        "https://10.0.0.5/internal",
        "https://192.168.1.10/admin",
    ):
        with pytest.raises(TransicionInvalida):
            validar_url_publica_https(mala)


@pytest.mark.postgres
@pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")
@pytest.mark.rf("RF-077", "RF-085", "CA-14.02", "CA-14.10")
def test_sincronizar_api_oficial_bloquea_osintgram_y_maneja_200_429_403(c, sucursal, monkeypatch):  # noqa: F811
    mi = InteligenciaMercado(c)
    admin, ger = actor(c, "u-admin"), actor(c, "u-ger")
    vig = date.today() + timedelta(days=90)

    comp = mi.registrar_competidor(admin, EMP, f"Café Vecino {sucursal}", "cafeteria", "Chillán", clave=k())

    # 1. Fuente osintgram_experimental bloqueada para ejecución automática (RF-085)
    f_osint = mi.registrar_fuente(
        admin, EMP, comp["competidor_id"], f"https://example.com/osint/{sucursal}", "osintgram_experimental",
        "Equipo", "Interna", uso_comercial=True, vigencia_hasta=vig, clave=k(),
    )
    mi.aprobar_fuente(ger, EMP, f_osint["fuente_id"], "solo prueba de bloqueo")
    with pytest.raises(TransicionInvalida, match="osintgram_experimental está bloqueado"):
        sincronizar_fuente_oficial(mi, admin, EMP, f_osint["fuente_id"], fetcher=lambda u, b: (200, {"data": []}))

    # 1b. Con indicador y clave corre, y solo guarda métricas agregadas (sin ubicación ni personas)
    monkeypatch.setenv("OSINTGRAM_EXPERIMENTAL_HABILITADO", "1")
    with pytest.raises(TransicionInvalida, match="HIKERAPI_KEY"):
        sincronizar_fuente_oficial(mi, admin, EMP, f_osint["fuente_id"], fetcher=lambda u, b: (200, {"data": []}))
    monkeypatch.setenv("HIKERAPI_KEY", "clave-prueba")
    post = {"data": [{"id": "p1", "caption": "Promo 2x1 en latte #cafe", "permalink": "https://example.com/p/1",
                      "like_count": 5, "comments_count": 1, "timestamp": "2026-12-01T10:00:00+0000",
                      "location": {"name": "Casa de alguien", "lat": -36.6, "lng": -72.1}}]}
    visto = {}
    r0 = sincronizar_fuente_oficial(
        mi, admin, EMP, f_osint["fuente_id"], fetcher=lambda u, b: (visto.setdefault("b", b), (200, post))[1],
    )
    assert visto["b"] == "clave-prueba" and r0["adaptador_ejecutado"] == "osintgram_experimental"
    assert r0["items_nuevos"] == 1
    assert "Casa de alguien" not in str(mi.listar_observaciones(admin, EMP, fuente_id=f_osint["fuente_id"]))
    monkeypatch.delenv("OSINTGRAM_EXPERIMENTAL_HABILITADO")

    # 2. Fuente api_oficial aprobada: 200 guarda y deduplica, 429 difiere, 403 suspende
    f_api = mi.registrar_fuente(
        admin, EMP, comp["competidor_id"], f"https://example.com/api/{sucursal}/menu.json", "api_oficial",
        "Equipo", "API comercial", uso_comercial=True, vigencia_hasta=vig, clave=k(),
    )
    mi.aprobar_fuente(ger, EMP, f_api["fuente_id"], "fuente comercial oficial aprobada")

    payload = {"categories": [{"title": "Fríos", "items": [{"id": "iced-1", "title": "Iced Latte", "price": 3800}]}]}
    r1 = sincronizar_fuente_oficial(mi, admin, EMP, f_api["fuente_id"], fetcher=lambda u, b: (200, payload))
    assert r1["estado"] == "ejecutada" and r1["items_nuevos"] == 1 and r1["adaptador_ejecutado"] == "api_oficial"

    r2 = sincronizar_fuente_oficial(mi, admin, EMP, f_api["fuente_id"], fetcher=lambda u, b: (200, payload))
    assert r2["items_nuevos"] == 0 and r2["items_duplicados"] == 1

    obs = mi.listar_observaciones(admin, EMP, fuente_id=f_api["fuente_id"])
    assert len(obs) == 1 and "Iced Latte" in obs[0]["texto_minimo"]

    sen = mi.registrar_senal(
        admin, EMP, obs[0]["observacion_id"],
        {
            "categoria": "frios", "producto_nombre": "Iced Latte", "variante_tamano": "grande",
            "precio_clp": 3800, "moneda": "CLP", "impuestos_incluidos": True, "canal": "carta_web",
            "tipo_precio": "regular", "vigencia_texto": None, "vigencia_verificable": False,
            "fecha_senal": date.today().isoformat(), "enlace": obs[0]["enlace"],
            "extractor_version": "manual-1.0", "confianza": 0.65,
        },
    )
    senales = mi.listar_senales(admin, EMP, estado="pendiente")
    assert any(s["senal_id"] == sen["senal_id"] for s in senales)

    r429 = sincronizar_fuente_oficial(mi, admin, EMP, f_api["fuente_id"], fetcher=lambda u, b: (429, None))
    assert r429["estado"] == "diferida" and r429["pos_afectado"] is False

    r403 = sincronizar_fuente_oficial(mi, admin, EMP, f_api["fuente_id"], fetcher=lambda u, b: (403, None))
    assert r403["estado"] == "suspendida" and r403["fuente_estado"] == "suspendida"


@pytest.mark.rf("RF-077", "CA-14.02")
def test_web_publica_extrae_precios_y_respeta_robots():
    html = ("<html><head><script>var x='$9.999';</script></head><body><h1>Carta</h1>"
            "<ul><li>Iced Latte grande $3.800</li><li>Iced Latte grande $3.800</li><li>Combo desayuno $4500</li>"
            "<li>Sin precio aquí</li></ul></body></html>")
    items = parsear_html_publico("https://example.com/carta", html)
    assert [i["texto"] for i in items] == ["Iced Latte grande $3.800", "Combo desayuno $4500"]
    assert robots_permite("User-agent: *" + chr(10) + "Disallow: /privado", "https://example.com/carta")
    assert not robots_permite("User-agent: *" + chr(10) + "Disallow: /carta", "https://example.com/carta")


@pytest.mark.postgres
@pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")
@pytest.mark.rf("RF-077", "CA-14.02")
def test_sincronizar_web_publica_guarda_precios_y_ofertas(c, sucursal):  # noqa: F811
    mi = InteligenciaMercado(c)
    admin, ger = actor(c, "u-admin"), actor(c, "u-ger")
    comp = mi.registrar_competidor(admin, EMP, f"Tienda Web {sucursal}", "cafeteria", "Chillán", clave=k())
    f = mi.registrar_fuente(
        admin, EMP, comp["competidor_id"], f"https://example.com/web/{sucursal}/carta", "web_publica",
        "Equipo", "Carta pública", uso_comercial=True, vigencia_hasta=date.today() + timedelta(days=90), clave=k(),
    )
    mi.aprobar_fuente(ger, EMP, f["fuente_id"], "carta pública aprobada")
    html = "<ul><li>Latte $3.500</li><li>Promo 2x1 cappuccino $5.900</li></ul>"
    r = sincronizar_fuente_oficial(mi, admin, EMP, f["fuente_id"], fetcher=lambda u, b: (200, html))
    assert r["adaptador_ejecutado"] == "web_publica" and r["items_nuevos"] == 2
    r2 = sincronizar_fuente_oficial(mi, admin, EMP, f["fuente_id"], fetcher=lambda u, b: (200, html))
    assert r2["items_nuevos"] == 0 and r2["items_duplicados"] == 2
