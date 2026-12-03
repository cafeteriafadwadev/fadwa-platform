-- Usuarios: alta/baja y nombre único por empresa. Subconjunto de la migración de origen
-- (la parte de reservas y habitaciones del hotel no se incluye).
ALTER TABLE usuarios ADD COLUMN activo BOOLEAN NOT NULL DEFAULT true;
ALTER TABLE usuarios ADD CONSTRAINT usuarios_nombre_unico UNIQUE (empresa_id, nombre);
