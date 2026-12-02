-- Rol «dueño» (lectura global). Subconjunto de la migración de origen: solo la fila del rol.
INSERT INTO roles_catalogo (codigo, modulo, etiqueta, descripcion, exige_doble_factor, activo, orden) VALUES
    ('dueno', 'core', 'Dueño (lectura global)', 'Ve ventas, caja y cuentas de la empresa y deja observaciones a la administración; no cambia datos', true, true, 5)
ON CONFLICT (codigo) DO NOTHING;
