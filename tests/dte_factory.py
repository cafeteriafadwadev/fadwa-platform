"""Genera DTE sinteticos para pruebas. Ningun dato es real: RUT ficticios con
digito verificador calculado, nombres genericos y montos inventados."""
from backend.procurement.invoice import rut_dv


def rut(body: int) -> str:
    return f"{body}-{rut_dv(body)}"


EMPRESA_A = rut(76000001)
EMPRESA_B = rut(76000002)
PROVEEDOR = rut(77000001)


def dte(*, tipo=33, folio=1001, emisor=PROVEEDOR, receptor=EMPRESA_A, lines=None, **over):
    lines = lines or [(1, "SKU-HAR-01", "Harina sintetica", 10, "KG", 1000)]
    net = sum(int(q) * p for _, _, _, q, _, p in lines)
    vat = int(net * 0.19)
    totals = dict(MntNeto=net, IVA=vat, MntTotal=net + vat)
    totals.update(over.pop("totals", {}))
    body = "".join(
        f"<Detalle><NroLinDet>{n}</NroLinDet><CdgItem><TpoCodigo>INT1</TpoCodigo>"
        f"<VlrCodigo>{sku}</VlrCodigo></CdgItem><NmbItem>{name}</NmbItem>"
        f"<QtyItem>{q}</QtyItem><UnmdItem>{u}</UnmdItem><PrcItem>{p}</PrcItem>"
        f"<MontoItem>{int(q) * p}</MontoItem></Detalle>"
        for n, sku, name, q, u, p in lines
    )
    tot = "".join(f"<{k}>{v}</{k}>" for k, v in totals.items())
    return (
        f"<DTE><Documento><Encabezado><IdDoc><TipoDTE>{tipo}</TipoDTE><Folio>{folio}</Folio></IdDoc>"
        f"<Emisor><RUTEmisor>{emisor}</RUTEmisor></Emisor><Receptor><RUTRecep>{receptor}</RUTRecep></Receptor>"
        f"<Totales>{tot}</Totales></Encabezado>{body}</Documento></DTE>"
    )
