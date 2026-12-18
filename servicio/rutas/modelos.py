"""Modelos de entrada HTTP de la base de Fadwa. Podado del original: solo lo que usan
las rutas de acceso, productos y facturas de proveedor."""
import re
from datetime import date
from decimal import Decimal
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from .. import roles


class Credenciales(BaseModel):
    usuario: str
    clave: str
    totp: str | None = Field(default=None, min_length=6, max_length=10)


class CodigoTotpIn(BaseModel):
    codigo: str = Field(min_length=6, max_length=10)


class ClaveActualIn(BaseModel):
    """SEC-A02 (#327): clave actual para reautenticar operaciones sensibles
    del segundo factor (reemplazar el autenticador o desactivarlo). Cualquier
    largo no vacío: la validación de la clave la hace `reautenticar_clave`
    (401), no el esquema — un 422 aquí filtraría el chequeo de autorización."""
    clave: str = Field(min_length=1)


_PATRON_CORREO = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


class UsuarioIn(BaseModel):
    nombre: str = Field(min_length=1, max_length=100)
    rol: str = Field(pattern=roles.PATRON_ROL)
    clave: str = Field(min_length=6, max_length=200)
    # #352: correo de la cuenta Google con la que este usuario entra (opcional).
    email: str | None = Field(default=None, max_length=320, pattern=_PATRON_CORREO)

    @field_validator("email", mode="before")
    @classmethod
    def _email_minusculas(cls, valor):
        return valor.strip().lower() if isinstance(valor, str) and valor.strip() else None


class EmailUsuarioIn(BaseModel):
    """#352: vincula (o, con null, desvincula) el correo de Google de un usuario."""
    email: str | None = Field(default=None, max_length=320, pattern=_PATRON_CORREO)

    @field_validator("email", mode="before")
    @classmethod
    def _email_minusculas(cls, valor):
        return valor.strip().lower() if isinstance(valor, str) and valor.strip() else None


class ClaveIn(BaseModel):
    clave: str = Field(min_length=6, max_length=200)
    # Obligatoria cuando la sesión cambia su propia clave. Un administrador
    # que cambia la de otro usuario no la envía: es un reemplazo, no una
    # reautenticación.
    clave_actual: str | None = None


PATRON_CODIGO_PRODUCTO = r"^[A-Za-z0-9._/-]{1,60}$"


class ProductoIn(BaseModel):
    nombre: str = Field(min_length=2, max_length=120)
    categoria: Literal["minibar", "cafeteria", "servicio", "extra"]
    precio_clp: int = Field(gt=0, le=100_000_000)
    controla_stock: bool = False
    stock: int = Field(default=0, ge=0, le=1_000_000)
    stock_minimo: int = Field(default=0, ge=0, le=1_000_000)
    codigo: str | None = Field(default=None, pattern=PATRON_CODIGO_PRODUCTO)


class ProductoCambioIn(BaseModel):
    nombre: str | None = Field(default=None, min_length=2, max_length=120)
    categoria: Literal["minibar", "cafeteria", "servicio", "extra"] | None = None
    precio_clp: int | None = Field(default=None, gt=0, le=100_000_000)
    activo: bool | None = None
    controla_stock: bool | None = None
    stock_minimo: int | None = Field(default=None, ge=0, le=1_000_000)
    codigo: str | None = Field(default=None, pattern=PATRON_CODIGO_PRODUCTO)


class AjusteStockIn(BaseModel):
    delta: int = Field(ge=-100_000, le=100_000)
    motivo: str = Field(min_length=3, max_length=200)
    bodega_codigo: Literal["bodega_principal", "minibar", "cafeteria"] | None = None

    @model_validator(mode="after")
    def _no_cero(self):
        if self.delta == 0:
            raise ValueError("el ajuste no puede ser 0")
        return self


class TransferenciaStockIn(BaseModel):
    origen: Literal["bodega_principal", "minibar", "cafeteria"]
    destino: Literal["bodega_principal", "minibar", "cafeteria"]
    cantidad: int = Field(gt=0, le=100_000)
    motivo: str = Field(default="reposición interna", min_length=3, max_length=200)

    @model_validator(mode="after")
    def _bodegas_distintas(self):
        if self.origen == self.destino:
            raise ValueError("la bodega de origen y destino deben ser distintas")
        return self


class TransferenciaStockCoreIn(TransferenciaStockIn):
    producto_id: str = Field(min_length=3, max_length=60)


class LineaLeidaIn(BaseModel):
    """Fila de planilla o lectura del lector ya normalizada por el front."""
    model_config = ConfigDict(extra="forbid")
    codigo: str | None = Field(default=None, pattern=PATRON_CODIGO_PRODUCTO)
    nombre: str = Field(min_length=1, max_length=120)
    cantidad: float = Field(default=1, ge=0, le=100_000)
    unidad: str | None = Field(default=None, max_length=20)
    costo_unitario_clp: int | None = Field(default=None, ge=0, le=100_000_000)


class VistaPreviaImportacionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    origen: Literal["factura_xml", "planilla", "lector", "foto"]
    xml: str | None = Field(default=None, max_length=1_500_000)
    lineas: list[LineaLeidaIn] | None = Field(default=None, max_length=300)


class LineaImportacionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    accion: Literal["sumar", "crear", "omitir"]
    producto_id: str | None = Field(default=None, pattern=r"^PRD-[A-Za-z0-9]{1,40}$")
    nombre: str = Field(min_length=2, max_length=120)
    categoria: Literal["minibar", "cafeteria", "servicio", "extra"] = "cafeteria"
    codigo: str | None = Field(default=None, pattern=PATRON_CODIGO_PRODUCTO)
    cantidad: int = Field(default=0, ge=0, le=100_000)
    costo_unitario_clp: int | None = Field(default=None, ge=0, le=100_000_000)
    precio_clp: int | None = Field(default=None, gt=0, le=100_000_000)
    controla_stock: bool = True


class ImportacionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    origen: Literal["factura_xml", "planilla", "lector"]
    xml: str | None = Field(default=None, max_length=1_500_000)
    lineas: list[LineaImportacionIn] = Field(min_length=1, max_length=300)


class DocumentoXmlIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    xml: str = Field(min_length=1, max_length=1_500_000)


class LineaDocumentoIn(BaseModel):
    """Línea escrita o corregida a mano en un documento (sin IA o con errores)."""
    model_config = ConfigDict(extra="forbid")
    codigo: str | None = Field(default=None, max_length=60)
    nombre: str = Field(min_length=1, max_length=120)
    cantidad: float | None = Field(default=None, ge=0, le=100_000)
    unidad: str | None = Field(default=None, max_length=20)
    costo_unitario_clp: int | None = Field(default=None, ge=0, le=100_000_000)
    monto_neto_clp: int | None = Field(default=None, ge=-1_000_000_000, le=1_000_000_000)
    descuento_clp: int | None = Field(default=None, ge=0, le=1_000_000_000)
    nota: str | None = Field(default=None, max_length=120)


class DocumentoCambioIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    clase: Literal["factura", "nota_credito", "pedido", "desconocido"] | None = None
    emisor_rut: str | None = Field(default=None, max_length=15)
    emisor_razon_social: str | None = Field(default=None, max_length=150)
    folio: str | None = Field(default=None, pattern=r"^\d{1,12}$")
    fecha_emision: date | None = None
    monto_neto_clp: int | None = Field(default=None, ge=0, le=10_000_000_000)
    monto_exento_clp: int | None = Field(default=None, ge=0, le=10_000_000_000)
    iva_clp: int | None = Field(default=None, ge=0, le=10_000_000_000)
    monto_total_clp: int | None = Field(default=None, ge=0, le=10_000_000_000)
    lineas: list[LineaDocumentoIn] | None = Field(default=None, max_length=300)


class LineaConfirmacionDocumentoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    accion: Literal["sumar", "crear", "omitir"]
    producto_id: str | None = Field(default=None, pattern=r"^PRD-[A-Za-z0-9]{1,40}$")
    nombre: str = Field(min_length=2, max_length=120)
    nombre_proveedor: str | None = Field(default=None, max_length=120)
    codigo_proveedor: str | None = Field(default=None, max_length=60)
    categoria: Literal["minibar", "cafeteria", "servicio", "extra"] = "cafeteria"
    codigo: str | None = Field(default=None, pattern=PATRON_CODIGO_PRODUCTO)
    cantidad: float = Field(default=0, ge=0, le=100_000)
    unidades_por_paquete: int = Field(default=1, ge=1, le=10_000)
    costo_unitario_clp: int | None = Field(default=None, ge=0, le=100_000_000)
    precio_clp: int | None = Field(default=None, gt=0, le=100_000_000)
    controla_stock: bool = True
    recordar: bool = True


class ConfirmacionDocumentoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lineas: list[LineaConfirmacionDocumentoIn] = Field(min_length=1, max_length=300)
    pedido_id: str | None = Field(default=None, pattern=r"^DOC-[a-f0-9]{12,32}$")


class LineaNotaCreditoStockIn(BaseModel):
    """Línea con devolución física de stock para aplicar una nota de crédito (#402)."""
    model_config = ConfigDict(extra="forbid")
    producto_id: str = Field(pattern=r"^PRD-[A-Za-z0-9]{1,40}$")
    cantidad: float = Field(gt=0, le=100_000)
    unidades_por_paquete: int = Field(default=1, ge=1, le=10_000)
    bodega_codigo: str | None = Field(default=None, max_length=40)


class AplicarNotaCreditoIn(BaseModel):
    """Vincula una nota de crédito de proveedor (DTE 61) a su factura cargada (#402 / PUR-004)."""
    model_config = ConfigDict(extra="forbid")
    factura_id: str = Field(pattern=r"^DOC-[a-f0-9]{12,32}$")
    lineas_stock: list[LineaNotaCreditoStockIn] = Field(default_factory=list, max_length=300)
    monto_rebaja_clp: int | None = Field(default=None, ge=0, le=10_000_000_000)
    motivo: str | None = Field(default=None, max_length=200)


class PagoCxpIn(BaseModel):
    """Abono o pago a proveedor sobre una cuenta por pagar (#402 / PUR-004)."""
    model_config = ConfigDict(extra="forbid")
    monto_clp: int = Field(gt=0, le=10_000_000_000)
    medio: Literal["transferencia", "efectivo", "cheque", "tarjeta"] = "transferencia"
    comprobante: str | None = Field(default=None, max_length=60)
    motivo: str | None = Field(default=None, max_length=200)


class EquivalenciaCambioIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    producto_id: str | None = Field(default=None, pattern=r"^PRD-[A-Za-z0-9]{1,40}$")
    unidades_por_paquete: int | None = Field(default=None, ge=1, le=10_000)
    nota: str | None = Field(default=None, max_length=120)
