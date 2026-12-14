# Temperaturas por tipo de alimento: propuesta para confirmar (VT-07)

Gerencia, 2026-12-14: «velos por internet de acuerdo al tipo de alimentos (puedes sacar de la carta las cosas que requieren refrigeración). Esa temperatura después yo te la confirmo.»

Estado: **CONFIRMADO por Gerencia el 2026-12-14, «por el momento»** (puede ajustarse). Los valores viven en `frontend/lib/bodega.js` (`TIPOS_TEMPERATURA`). Para cambiarlos, se edita esa tabla. Cada lectura guarda su mínimo y su máximo, así que un cambio no altera lo ya registrado.

## Rangos propuestos

| Tipo | Rango | Base |
|---|---|---|
| Refrigerados: lácteos, quesos, jamón, pollo cocido, hummus, salsas, ensaladas y sándwiches armados | 0 a 5 °C | El Reglamento Sanitario de los Alimentos (DS 977/96) usa 5 °C como máximo de refrigeración. Por ejemplo, los quesos frescos se mantienen a no más de 5 °C hasta su venta. Los equipos de frío deben tener termómetro (art. 37). |
| Pastelería con crema o relleno: cheesecake, tortas, pies, dulces con crema árabe | 0 a 5 °C | Son preparaciones frías. Según ACHIPIA deben mantenerse bajo 5 °C. |
| Carnes, pollo y huevos crudos | 0 a 5 °C | Es el mismo máximo de refrigeración. Se puede confirmar si los huevos van refrigerados o en lugar fresco. |
| Congelados: helados, carnes y croquetas congeladas | −18 °C o menos | El DS 977/96, art. 186, define congelado como −18 °C en el centro del producto. |
| Comida caliente en espera: shakshuka, carne con especias, falafel | 65 °C o más | La zona de peligro va de 5 °C a 65 °C (ACHIPIA). |

## Lo que no necesita registro de frío

Dulces árabes en almíbar sin crema, como baklava, ghraybeh, maamoul y halawa, además de los productos envasados del almacén (tahini, za'atar, aceitunas, mermeladas). Se guardan en un lugar fresco y seco, salvo que la etiqueta diga otra cosa.

## Qué tiene la carta publicada que requiere frío (cafeteriafadwa.com, 2026-12-14)

- **Salados:** hummus, falafel, shakshuka, hojas de parra rellenas y empanadas de carne. Una vez preparados, van refrigerados; para servir en caliente, deben mantenerse a 65 °C o más.
- **Sándwiches y wraps:** jamón, quesos, huevo, palta, pollo, mayonesa, carne con especias y salsas de tahini y yogurt. Van refrigerados.
- **Ensaladas:** pollo, choclo, palta y salsas. Van refrigeradas.
- **Repostería:** cheesecake de pistacho, tortas con crema, pies de limón y maracuyá, y dulces rellenos con crema árabe. Van refrigerados.
- **Bebidas frías:** helados (congelados) y leche (refrigerada).

## Pendiente con un asesor sanitario o la autoridad

- Cada cuánto se registra por equipo.
- Cuánto tiempo se guarda el registro.
- El tiempo máximo de enfriamiento de lo cocido.

Las fuentes revisadas no traen cifras chilenas oficiales para estos tres puntos.

Fuentes: [DS 977/96 consolidado, Minsal](https://www.minsal.cl/wp-content/uploads/2026/09/RSA-Decreto-977-96-actualizado-06-03-2026.pdf) · [DS 977/96, BCN](https://www.bcn.cl/leychile/navegar?idNorma=71271) · [ACHIPIA, mantención de alimentos a temperaturas altas](https://www.achipia.gob.cl/wp-content/uploads/2025/11/OBIC_Alimentos_T_Alta_4.pdf)
