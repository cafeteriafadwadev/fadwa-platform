"""Descubrimiento abierto de competidores y tiendas (RF-076, RF-077, CA-14.01, CA-14.02)."""
from __future__ import annotations

import pytest

from servicio.cafeteria.descubrimiento_mercado import construir_consulta, descubrir_competidores, parsear_overpass
from servicio.cafeteria.inteligencia_mercado import InteligenciaMercado
from servicio.cafeteria.operacion import TransicionInvalida
from servicio.cafeteria.tests.test_abastecimiento import (  # noqa: F401 - fixtures compartidas
    EMP, URL_SERVIDOR, actor, c, k, sucursal, url,
)

RESPUESTA = {"elements": [
    {"type": "node", "id": 11, "tags": {"name": "Café Sur", "website": "cafesur.example.com", "addr:city": "Temuco",
                                          "phone": "+56900000000", "operator": "Persona Natural"}},
    {"type": "way", "id": 22, "tags": {"name": "Pan Norte", "contact:website": "https://pannorte.example.com"}},
    {"type": "node", "id": 33, "tags": {"name": "Sin web"}},
    {"type": "node", "id": 44, "tags": {"amenity": "cafe"}},
]}


def test_consulta_sin_limite_de_pais_y_filtra_inyeccion():
    assert 'area["name"="Chile"]' in construir_consulta("Chile", "cafeteria", 50)
    assert 'area["name"="Buenos Aires"]' in construir_consulta("Buenos Aires", "panaderia", 10)
    assert '"shop"="bakery"' in construir_consulta("Lima", "shop=bakery", 10)
    with pytest.raises(TransicionInvalida):
        construir_consulta('x"];out;', "cafeteria", 10)
    with pytest.raises(TransicionInvalida):
        construir_consulta("Chile", "categoria rara", 10)


def test_parseo_solo_datos_comerciales():
    negocios = parsear_overpass(RESPUESTA)
    assert [n["nombre"] for n in negocios] == ["Café Sur", "Pan Norte", "Sin web"]
    assert negocios[0]["sitio_web"] == "https://cafesur.example.com"
    assert all(set(n) == {"osm_id", "nombre", "sitio_web", "ciudad"} for n in negocios)


@pytest.mark.postgres
@pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")
@pytest.mark.rf("RF-076", "RF-077", "CA-14.01")
def test_descubrir_registra_competidores_y_fuentes_pendientes(c, sucursal):  # noqa: F811
    mi = InteligenciaMercado(c)
    admin = actor(c, "u-admin")
    zona = f"Zona {sucursal}"
    r = descubrir_competidores(mi, admin, EMP, zona, "cafeteria", fetcher=lambda q: (200, RESPUESTA))
    assert r["encontrados"] == 3 and r["competidores_nuevos"] == 3 and r["fuentes_pendientes"] == 2
    r2 = descubrir_competidores(mi, admin, EMP, zona, "cafeteria", fetcher=lambda q: (200, RESPUESTA))
    assert r2["competidores_nuevos"] == 0
    dif = descubrir_competidores(mi, admin, EMP, zona, "cafeteria", fetcher=lambda q: (429, None))
    assert dif["estado"] == "diferida"
