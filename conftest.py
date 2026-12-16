"""Configuración común de pytest: marcador de trazabilidad hacia requisitos."""
import os

import pytest

from servicio import entorno


def pytest_configure(config):
    # PostgreSQL desechable: DATABASE_URL_TEST, o en local DEMO_PG del .env universal (nunca el resto del .env).
    url = entorno.url_pruebas()
    if url and not os.environ.get("DATABASE_URL_TEST"):
        os.environ["DATABASE_URL_TEST"] = url
    config.addinivalue_line("markers", "rf(*ids): requisitos y casos (RF-xxx, CP-xx.xx) que cubre la prueba")
    config.addinivalue_line("markers", "postgres: requiere DATABASE_URL_TEST de un servidor desechable")


@pytest.fixture(autouse=True)
def _trazabilidad(request, record_property):
    ids = [i for m in request.node.iter_markers("rf") for i in m.args]
    if ids:
        record_property("rf", " ".join(ids))
