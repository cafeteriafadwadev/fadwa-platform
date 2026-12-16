"""Auth de servicio para /api/v1/public (Bearer PUBLIC_API_TOKEN)."""
from __future__ import annotations

import hmac

from fastapi import Header, HTTPException, Request


def exigir_bearer_publico(
    request: Request,
    authorization: str | None = Header(default=None),
) -> None:
    config = getattr(request.app.state, "configuracion", None)
    esperado = getattr(config, "public_api_token", None) if config is not None else None
    if not esperado:
        raise HTTPException(status_code=401, detail="servicio no autenticado")
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="servicio no autenticado")
    ofrecido = authorization[7:].strip()
    if not ofrecido or len(ofrecido) != len(esperado) or not hmac.compare_digest(ofrecido, esperado):
        raise HTTPException(status_code=401, detail="servicio no autenticado")
