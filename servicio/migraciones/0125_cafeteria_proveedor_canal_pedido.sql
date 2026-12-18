-- Incremento 2 · cómo se le hace el pedido a cada proveedor directo (RF-076, ADR-0022).
--
-- Gerencia (2026-12-16): lo que no compra el encargado de compras se pide en la página web de cada proveedor, con el
-- perfil que la cafetería tiene creado allí, o por WhatsApp. La plataforma guarda el canal y el destino: abre la página
-- con la lista lista para copiar, o abre WhatsApp con el mensaje escrito para que una persona lo revise y lo envíe.
-- No guarda claves de esos perfiles ni envía nada por su cuenta. El número es un dato del proveedor que se anota en la
-- pantalla: no va en el repositorio.
ALTER TABLE proveedores
    ADD COLUMN canal_pedido TEXT CHECK (canal_pedido IN ('web', 'whatsapp')),
    ADD COLUMN sitio_pedido TEXT CHECK (sitio_pedido ~ '^https://[^\s/]+\.[^\s]+$'),
    ADD COLUMN whatsapp_pedido TEXT CHECK (whatsapp_pedido ~ '^[1-9][0-9]{7,14}$'),
    ADD CONSTRAINT proveedores_canal_pedido_destino CHECK (
        canal_pedido IS NULL
        OR (canal_pedido = 'web' AND sitio_pedido IS NOT NULL)
        OR (canal_pedido = 'whatsapp' AND whatsapp_pedido IS NOT NULL));
