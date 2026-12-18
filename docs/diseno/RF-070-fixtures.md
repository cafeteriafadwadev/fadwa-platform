# RF-070: fixtures de importación y recepción

Estado: simulación. Criterio: SDD-07, CA-07.01. No acredita integración con proveedor ni SII (RF-032: una factura no acredita recepción).

| Regla | Prueba |
|---|---|
| Factura anticipada de 10: stock sin cambio; recepción de 6 suma 6 y quedan 4 | `CA0701Test.test_factura_anticipada...` |
| Reimportar mismo RUT, tipo y folio no duplica | `test_reimportar...` |
| Línea sin mapeo o RUT receptor ajeno se bloquea | `test_linea_sin_mapeo...`, `test_rut_receptor_ajeno...` |
| Confirmación repetida no duplica; no se recibe más de lo facturado | `ReglasDeRecepcionTest` |
| Nota de crédito no altera stock | `test_nota_de_credito...` |
| Una empresa no accede a documentos de otra | `test_una_empresa_no_accede...` |
| XML con DOCTYPE/entidades, totales, IVA, moneda y tipo inválidos se rechazan | `ValidacionDeDocumentoTest` |

Limites: validación de totales e IVA simplificada (sin firma, CAF ni timbre); sin cuarentena ni diferencias contables; mapeo SKU→insumo se registra a mano. Los DTE de prueba se generan en `tests/dte_factory.py` con RUT ficticios.
