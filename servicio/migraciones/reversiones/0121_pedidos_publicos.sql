-- Reversión de 0121_pedidos_publicos. Se ejecuta a mano, en una transacción, solo con aprobación y respaldo
-- previo. El runner no lee esta carpeta. Se pierde el vínculo token→cuenta (los clientes no podrán seguir su
-- pedido); las cuentas, comandas y ventas ya creadas en el núcleo no cambian.
DROP TABLE pedidos_publicos;
DELETE FROM schema_migrations WHERE version = '0121_pedidos_publicos';
