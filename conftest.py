"""Configuración común de pytest: marcador de trazabilidad hacia requisitos."""
import pytest


def pytest_configure(config):
    config.addinivalue_line("markers", "rf(*ids): requisitos y casos (RF-xxx, CP-xx.xx) que cubre la prueba")
    config.addinivalue_line("markers", "postgres: requiere DATABASE_URL_TEST de un servidor desechable")


@pytest.fixture(autouse=True)
def _trazabilidad(request, record_property):
    ids = [i for m in request.node.iter_markers("rf") for i in m.args]
    if ids:
        record_property("rf", " ".join(ids))
