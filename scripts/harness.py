"""Harness de calidad: ejecuta la suite y deja evidencia estructurada.

Uso:
    python scripts/harness.py [--env local|ci] [--out evidence/runs] [-- <args de pytest>]

Cada caso queda con commit, ambiente, fecha, versión, caso, requisito, resultado
esperado (PASS), resultado observado, duración y mensaje de fallo. El requisito
se toma del marcador `@pytest.mark.rf("RF-012", "CP-02.01")` o, si no existe,
de los identificadores RF-/CP- presentes en el nombre de la prueba.

Sin DATABASE_URL_TEST las pruebas de PostgreSQL se reportan SKIPPED, nunca PASS.
El código de salida es el de pytest: un fallo no se oculta.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import platform
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IDS = re.compile(r"\b(RF-\d{3}|CP-[0-9A-Z]+\.\d{2}|SDD-\d{2}|D-\d{2})\b")


def git(*args: str) -> str:
    try:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    except Exception:
        return "desconocido"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env", default=os.environ.get("HARNESS_ENV", "local"))
    parser.add_argument("--out", default=str(ROOT / "evidence" / "runs"))
    args, extra = parser.parse_known_args(argv)
    sys.path.insert(0, str(ROOT))
    from servicio import entorno

    url = entorno.url_pruebas()  # DATABASE_URL_TEST, o DEMO_PG del .env universal (solo en local)
    if url:
        os.environ.setdefault("DATABASE_URL_TEST", url)
    extra = [a for a in extra if a != "--"]

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    sha = git("rev-parse", "HEAD")
    dirty = bool(git("status", "--porcelain"))
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    junit = out / f"{stamp}_{sha[:8]}.xml"

    cmd = [sys.executable, "-m", "pytest", "-q", f"--junitxml={junit}", "-o", "junit_family=xunit1", *extra]
    started = dt.datetime.now(dt.timezone.utc)
    proc = subprocess.run(cmd, cwd=ROOT)
    finished = dt.datetime.now(dt.timezone.utc)

    cases = []
    if junit.exists():
        for tc in ET.parse(junit).getroot().iter("testcase"):
            name = f"{tc.get('classname')}::{tc.get('name')}"
            props = {p.get("name"): p.get("value") for p in tc.iter("property")}
            refs = sorted(set(IDS.findall(props.get("rf", "") + " " + name)))
            observed, detail = "PASS", ""
            for tag, label in (("failure", "FAIL"), ("error", "ERROR"), ("skipped", "SKIPPED")):
                node = tc.find(tag)
                if node is not None:
                    observed, detail = label, (node.get("message") or "")[:500]
                    break
            cases.append({
                "caso": name,
                "requisitos": refs,
                "esperado": "PASS",
                "observado": observed,
                "duracion_s": float(tc.get("time") or 0),
                "hallazgo": detail,
            })

    summary = {s: sum(1 for c in cases if c["observado"] == s) for s in ("PASS", "FAIL", "ERROR", "SKIPPED")}
    record = {
        "commit": sha,
        "arbol_modificado": dirty,
        "rama": git("rev-parse", "--abbrev-ref", "HEAD"),
        "ambiente": args.env,
        "fecha_utc": started.isoformat(timespec="seconds"),
        "duracion_s": round((finished - started).total_seconds(), 3),
        "python": platform.python_version(),
        "postgres": "configurado" if os.environ.get("DATABASE_URL_TEST") else "ausente",
        "comando": " ".join(cmd[1:]),
        "codigo_salida": proc.returncode,
        "resumen": summary,
        "casos": cases,
    }
    target = out / f"{stamp}_{sha[:8]}.json"
    target.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"evidencia: {target.relative_to(ROOT)} {summary} salida={proc.returncode}")
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
