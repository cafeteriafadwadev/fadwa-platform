"""Imprime el código de verificación (6 dígitos) del momento para los usuarios de la demo con 2FA.

    python scripts/codigo_totp.py

Lee la semilla DEMO_TOTP del .env universal. El código caduca cada 30 segundos: lo que se guarda es la semilla, no el código.
Solo demo local con datos sintéticos.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import demo_local  # noqa: E402
from servicio import totp  # noqa: E402

print(totp.codigo(demo_local.DEMO_TOTP))
