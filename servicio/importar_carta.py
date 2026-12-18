"""CLI: importa el snapshot de carta real en borrador (sin publicar).

Uso:
  python -m servicio.importar_carta --empresa EMP --sucursal CENTRO \\
      [--snapshot database/seeds/carta/fadwa-menu-snapshot-2026-12-18.json] \\
      [--informe evidence/runs/cotejo-carta.json]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import psycopg

from servicio.cafeteria.importar_carta_menu import SNAPSHOT_DEFAULT, importar_carta_menu
from servicio.migracion import aplicar_migraciones


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--empresa", required=True)
    parser.add_argument("--sucursal", required=True)
    parser.add_argument("--snapshot", type=Path, default=SNAPSHOT_DEFAULT)
    parser.add_argument("--database-url", default=os.environ.get("DATABASE_URL"))
    parser.add_argument("--informe", type=Path, default=None)
    parser.add_argument("--migrar", action="store_true", help="Aplica migraciones pendientes antes de importar")
    args = parser.parse_args(argv)
    if not args.database_url:
        print("DATABASE_URL / --database-url requerido", file=sys.stderr)
        return 2
    if args.migrar:
        aplicar_migraciones(args.database_url)
    with psycopg.connect(args.database_url) as conexion:
        informe = importar_carta_menu(
            conexion, args.empresa, args.sucursal, ruta_snapshot=args.snapshot, publicar=False,
        )
        conexion.commit()
    payload = informe.a_dict()
    texto = json.dumps(payload, ensure_ascii=False, indent=2)
    if args.informe:
        args.informe.parent.mkdir(parents=True, exist_ok=True)
        args.informe.write_text(texto + "\n", encoding="utf-8")
    print(texto)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
