"""Configuración del servicio: variables de entorno, nunca un .env en el repo.

El .env universal del workspace (ignorado por git, ver servicio/entorno.py) lo carga
`aplicacion.main()` al arrancar el servicio, no esta función: así las pruebas no heredan
por accidente la base de la demo. Las variables ya presentes en el proceso mandan sobre el
archivo. Los secretos viven ahí o en las variables del despliegue (Railway/Vercel), jamás en el código.
"""
import os
from dataclasses import dataclass
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Configuracion:
    host: str
    puerto: int
    database_url: str | None
    cookie_segura: bool
    origen_front: str | None
    admin_usuario: str | None
    admin_clave: str | None
    session_horas: int = 12
    google_client_id: str | None = None
    google_client_secret: str | None = None
    google_redirect_uri: str = "http://localhost:8080/auth/google/callback"
    admin_email: str | None = None
    front_url: str = "http://localhost:3000"
    origen_landing: str | None = None
    # Auth de servicio para /api/v1/public (ADR-0019). Vacío = toda lectura pública → 401.
    public_api_token: str | None = None
    public_sucursal_id: str = "CENTRO"
    mesa_qr_secret: str | None = None
    publico_max_por_minuto: int = 6
    public_orders_rate_max: int = 60
    public_read_rate_max: int = 180
    public_abuse_alert_umbral: int = 10
    agente_guion_json: str | None = None
    # Modelo del agente vía HTTP (spec 005, #319): con ambas variables el
    # proceso arranca con ModeloHttp contra un endpoint OpenAI-compatible;
    # sin ellas sigue SinAdaptador (503). Nombra el proveedor = D-AGT-02.
    modelo_base_url: str | None = None
    modelo_api_key: str | None = None
    modelo_nombre: str | None = None
    # D-AGT-02 (2026-11-20): permite reutilizar GEMINI_API_KEY sin duplicar secretos
    # fijando MODELO_PROVEEDOR=gemini.
    modelo_proveedor: str | None = None
    gemini_api_key: str | None = None
    gemini_modelo: str | None = None
    # Puerto WhatsApp (spec 006, #324). Las tres juntas encienden el webhook;
    # falta una y el puerto sigue apagado (503, sin persistir).
    whatsapp_app_secret: str | None = None
    whatsapp_verify_token: str | None = None
    whatsapp_phone_number_id: str | None = None
    recaptcha_secret_key: str | None = None
    super_admin_usuario: str | None = None
    super_admin_email: str | None = None
    # #353: avisos al administrador. Cada canal se enciende solo con su
    # configuración completa; sin ella queda apagado (la solicitud se guarda igual).
    aviso_correo_destino: str | None = None
    smtp_host: str | None = None
    smtp_puerto: int = 587
    smtp_usuario: str | None = None
    smtp_clave: str | None = None
    smtp_remitente: str | None = None
    aviso_whatsapp_destino: str | None = None
    whatsapp_access_token: str | None = None
    aviso_whatsapp_plantilla: str | None = None
    aviso_whatsapp_idioma: str = "es"
    # Notificaciones al teléfono de la cafetería (Web Push, ADR-0011). Sin la clave privada quedan apagadas.
    vapid_private_key: str | None = None
    vapid_subject: str | None = None
    # Reintentos periódicos del despachador (0 = sin hilo; las pruebas lo usan).
    avisos_intervalo_segundos: int = 0
    # Titular real (V1-ISSUE-26 / #314). Con EMPRESA_TITULAR=1 o EMPRESA_ID /
    # EMPRESA_NOMBRE el núcleo deja de ser EMP-SINTETICA-001.
    empresa_titular: bool = False
    empresa_id: str | None = None
    empresa_nombre: str | None = None
    empresa_rut: str | None = None
    empresa_es_sintetica: bool | None = None
    # Siembra idempotente HAB-01..17 + precio base referencial del tipo si no tiene
    # (W16-A02: nunca borra historial ni reactiva retiradas).
    inventario_documental: bool = False
    # NEW-01: aplicar migraciones al arrancar (por defecto sí, con advisory
    # lock). Con 0 el proceso solo verifica que no haya pendientes.
    migrar_al_arrancar: bool = True
    # Vercel define VERCEL=1 en build y runtime: ahí nunca corre la siembra
    # documental, aunque INVENTARIO_DOCUMENTAL esté puesta.
    en_vercel: bool = False
    # #355: hilos periódicos (reintentos de avisos, revisión de correo). Solo
    # el arranque real los enciende; las apps de prueba no (evita que hilos
    # de pruebas anteriores toquen la base o servidores ficticios).
    tareas_de_fondo: bool = False


def _normalizar_origenes(valor: str | None) -> str | None:
    """ORIGEN_FRONT sin barras finales ni espacios (una vez por origen).

    La barra final cambia la identidad del origen en CORS y en el middleware
    de mutaciones: «https://front.example/» y «https://front.example» deben
    ser el mismo origen (test_preh7_seguridad; el redirect de Google del
    2026-11-02 falló por exactamente esto)."""
    if not valor:
        return valor
    origenes = [o.strip().rstrip("/") for o in valor.split(",") if o.strip()]
    return ",".join(origenes) if origenes else None


def cargar_desde_entorno() -> Configuracion:
    return Configuracion(
        host=os.environ.get("SERVICIO_HOST", "127.0.0.1"),
        puerto=int(os.environ.get("SERVICIO_PUERTO") or os.environ.get("PORT") or "8080"),
        database_url=os.environ.get("DATABASE_URL"),
        cookie_segura=os.environ.get("COOKIE_SEGURA", "0") == "1",
        origen_front=_normalizar_origenes(os.environ.get("ORIGEN_FRONT")),
        admin_usuario=os.environ.get("ADMIN_USUARIO"),
        admin_clave=os.environ.get("ADMIN_CLAVE"),
        session_horas=int(os.environ.get("SESSION_HORAS", "12")),
        google_client_id=os.environ.get("GOOGLE_CLIENT_ID"),
        google_client_secret=os.environ.get("GOOGLE_CLIENT_SECRET"),
        google_redirect_uri=os.environ.get("GOOGLE_REDIRECT_URI") or "http://localhost:8080/auth/google/callback",
        admin_email=os.environ.get("ADMIN_EMAIL"),
        front_url=os.environ.get("FRONT_URL", "http://localhost:3000"),
        origen_landing=_normalizar_origenes(os.environ.get("ORIGEN_LANDING")),
        public_api_token=(os.environ.get("PUBLIC_API_TOKEN") or "").strip() or None,
        public_sucursal_id=(os.environ.get("PUBLIC_SUCURSAL_ID") or "CENTRO").strip() or "CENTRO",
        mesa_qr_secret=(os.environ.get("MESA_QR_SECRET") or "").strip() or None,
        publico_max_por_minuto=int(os.environ.get("PUBLICO_MAX_POR_MINUTO", "6")),
        public_orders_rate_max=int(os.environ.get("PUBLIC_ORDERS_RATE_MAX", "60")),
        public_read_rate_max=int(os.environ.get("PUBLIC_READ_RATE_MAX", "180")),
        public_abuse_alert_umbral=int(os.environ.get("PUBLIC_ABUSE_ALERT_UMBRAL", "10")),
        agente_guion_json=os.environ.get("AGENTE_GUION_JSON"),
        modelo_base_url=os.environ.get("MODELO_BASE_URL"),
        modelo_api_key=os.environ.get("MODELO_API_KEY"),
        modelo_nombre=os.environ.get("MODELO_NOMBRE"),
        modelo_proveedor=(os.environ.get("MODELO_PROVEEDOR") or "").strip().lower() or None,
        gemini_api_key=os.environ.get("GEMINI_API_KEY") or None,
        gemini_modelo=os.environ.get("GEMINI_MODELO") or None,
        whatsapp_app_secret=os.environ.get("WHATSAPP_APP_SECRET"),
        whatsapp_verify_token=os.environ.get("WHATSAPP_VERIFY_TOKEN"),
        whatsapp_phone_number_id=os.environ.get("WHATSAPP_PHONE_NUMBER_ID"),
        recaptcha_secret_key=os.environ.get("RECAPTCHA_SECRET_KEY") or None,
        super_admin_usuario=os.environ.get("SUPER_ADMIN_USUARIO") or None,
        super_admin_email=(os.environ.get("SUPER_ADMIN_EMAIL") or "").strip().lower() or None,
        aviso_correo_destino=os.environ.get("AVISO_CORREO_DESTINO") or None,
        smtp_host=os.environ.get("SMTP_HOST") or None,
        smtp_puerto=int(os.environ.get("SMTP_PUERTO") or "587"),
        smtp_usuario=os.environ.get("SMTP_USUARIO") or None,
        smtp_clave=os.environ.get("SMTP_CLAVE") or None,
        smtp_remitente=os.environ.get("SMTP_REMITENTE") or None,
        aviso_whatsapp_destino=os.environ.get("AVISO_WHATSAPP_DESTINO") or None,
        whatsapp_access_token=os.environ.get("WHATSAPP_ACCESS_TOKEN") or None,
        aviso_whatsapp_plantilla=os.environ.get("AVISO_WHATSAPP_PLANTILLA") or None,
        aviso_whatsapp_idioma=os.environ.get("AVISO_WHATSAPP_IDIOMA") or "es",
        vapid_private_key=os.environ.get("VAPID_PRIVATE_KEY") or None,
        vapid_subject=os.environ.get("VAPID_SUBJECT") or None,
        avisos_intervalo_segundos=int(os.environ.get("AVISOS_INTERVALO_SEGUNDOS") or "60"),
        empresa_titular=os.environ.get("EMPRESA_TITULAR", "0") == "1",
        empresa_id=os.environ.get("EMPRESA_ID") or None,
        empresa_nombre=os.environ.get("EMPRESA_NOMBRE") or None,
        empresa_rut=os.environ.get("EMPRESA_RUT") or None,
        empresa_es_sintetica=(
            None
            if os.environ.get("EMPRESA_ES_SINTETICA") is None
            else os.environ.get("EMPRESA_ES_SINTETICA", "0") == "1"
        ),
        inventario_documental=os.environ.get("INVENTARIO_DOCUMENTAL", "0") == "1",
        migrar_al_arrancar=os.environ.get("MIGRAR_AL_ARRANCAR", "1") != "0",
        en_vercel=os.environ.get("VERCEL", "") == "1",
        tareas_de_fondo=os.environ.get("VERCEL", "") != "1" and os.environ.get("TAREAS_DE_FONDO", "1") != "0",
    )
