# `backend/` (módulos puros heredados de fase inicial)

El servicio en producción y todas las rutas FastAPI + PostgreSQL viven en [`../servicio/`](../servicio/README.md).

Esta carpeta conserva únicamente los 6 módulos de lógica pura sin base de datos (`analytics`, `integrations`, `inventory`, `payments`, `procurement`, `tenancy`) que aún ejercitan las pruebas unitarias rápidas en [`../tests/`](../tests/). No agregar código de runtime aquí.
