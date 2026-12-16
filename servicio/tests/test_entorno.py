"""Cargador del .env universal: prioridad, aislamiento y cero fuga de valores."""
import tempfile
import unittest
from pathlib import Path

from servicio import entorno


def _arbol(raiz: Path, universal: str, repo: str | None = None) -> Path:
    (raiz / ".env").write_text(universal, encoding="utf-8")
    codigo = raiz / "fadwa-x" / "backend"
    codigo.mkdir(parents=True)
    if repo is not None:
        (raiz / "fadwa-x" / ".env").write_text(repo, encoding="utf-8")
    return codigo


class EntornoTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.raiz = Path(self.tmp.name)

    def test_parsea_comillas_export_comentarios_y_bom(self):
        datos = entorno.parsear('﻿A=1\n# c\nexport B="dos palabras"\nC=\'x\'\nD=val # nota\nE=a#b\n=roto\n1X=no\nF=\n')
        self.assertEqual(datos, {"A": "1", "B": "dos palabras", "C": "x", "D": "val", "E": "a#b", "F": ""})

    def test_el_env_universal_de_la_raiz_llega_a_un_repo_hijo(self):
        codigo = _arbol(self.raiz, "PUBLIC_API_TOKEN=tok\nPUBLIC_SUCURSAL_ID=CENTRO\n")
        destino: dict = {}
        cargadas = entorno.cargar(codigo, entorno=destino)
        self.assertEqual(destino, {"PUBLIC_API_TOKEN": "tok", "PUBLIC_SUCURSAL_ID": "CENTRO"})
        self.assertEqual(sorted(cargadas), ["PUBLIC_API_TOKEN", "PUBLIC_SUCURSAL_ID"])  # nombres, no valores

    def test_prioridad_proceso_sobre_repo_sobre_universal(self):
        codigo = _arbol(self.raiz, "A=universal\nB=universal\nC=universal\n", "B=repo\nC=repo\n")
        destino = {"C": "proceso"}
        entorno.cargar(codigo, entorno=destino)
        self.assertEqual(destino, {"A": "universal", "B": "repo", "C": "proceso"})

    def test_solo_carga_las_claves_pedidas(self):
        codigo = _arbol(self.raiz, "DEMO_PG=pg\nDATABASE_URL=demo\nGITHUB_TOKEN=secreto\n")
        destino: dict = {}
        entorno.cargar(codigo, solo=("DEMO_PG",), entorno=destino)
        self.assertEqual(destino, {"DEMO_PG": "pg"})

    def test_no_carga_en_despliegue_ni_ci_ni_si_se_apaga(self):
        codigo = _arbol(self.raiz, "A=1\n")
        for marca in ({"RAILWAY_ENVIRONMENT": "production"}, {"CI": "true"}, {"FADWA_SIN_ENV": "1"}):
            destino = dict(marca)
            self.assertEqual(entorno.cargar(codigo, entorno=destino), [])
            self.assertNotIn("A", destino)

    def test_archivo_explicito(self):
        codigo = _arbol(self.raiz, "A=universal\n")
        otro = self.raiz / "otro.env"
        otro.write_text("A=explicito\n", encoding="utf-8")
        destino = {"FADWA_ENV_FILE": str(otro)}
        entorno.cargar(codigo, entorno=destino)
        self.assertEqual(destino["A"], "explicito")

    def test_sin_archivo_no_falla(self):
        vacio = self.raiz / "x"
        vacio.mkdir()
        destino: dict = {}
        self.assertEqual(entorno.cargar(vacio, entorno={"FADWA_ENV_FILE": ""}), [])
        self.assertEqual(destino, {})

    def test_url_pruebas_usa_demo_pg_y_no_filtra_database_url(self):
        codigo = _arbol(self.raiz, "DEMO_PG=postgresql://u:p@127.0.0.1:5433/postgres\nDATABASE_URL=postgresql://u:p@127.0.0.1:5433/fadwa_demo\n")
        destino: dict = {}
        self.assertEqual(entorno.url_pruebas(codigo, destino), "postgresql://u:p@127.0.0.1:5433/postgres")
        self.assertNotIn("DATABASE_URL", destino)
        self.assertEqual(entorno.url_pruebas(codigo, {"DATABASE_URL_TEST": "explicita"}), "explicita")


if __name__ == "__main__":
    unittest.main()
