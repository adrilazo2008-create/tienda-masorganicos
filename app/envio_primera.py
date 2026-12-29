"""Envío sin cargo en la primera compra (2026-12-29, en prueba).

Se activa al entrar a `/empeza` (único lugar, por ahora: quien no pasó por ahí no la ve), vale HORAS desde la primera
visita (queda en la sesión, no se reinicia) y alcanza desde MINIMO, en cualquier modalidad de envío. «Primera compra»:
ni pedidos web anteriores ni Factura/Presupuesto en el ERP con ese celular o cliente.
"""
from __future__ import annotations

import logging
import time
from decimal import Decimal

from sqlalchemy import bindparam, text

from . import clientes
from .db import engine_erp, engine_tienda

log = logging.getLogger(__name__)

MINIMO = Decimal("60000")
HORAS = 24
# Van en grupos.observacion, bien visibles para quien prepara y cobra (conectar las reconoce); se respetan al editar el pedido.
MARCA = "ENVÍO SIN CARGO POR PRIMERA COMPRA - NO COBRAR"
MARCA_COBRA = "PRIMERA COMPRA BAJO EL MÍNIMO - COBRAR EL ENVÍO"
_CLAVE = "envio_primera_desde"


def es_primera(cli=None, telefono: str = "") -> bool:
    """Ante cualquier error responde False: mejor no prometer que regalar de más."""
    try:
        tel = clientes.normalizar_telefono(telefono) if telefono else 0
        if not tel and cli:
            tel = clientes.normalizar_telefono(str(cli.telefono or ""))
        tels = [str(t) for t in (tel, clientes._variante_11_15(tel) if tel else None) if t]
        cod = 0
        if cli and cli.id:
            with engine_tienda.connect() as cx:
                if cx.execute(text("SELECT 1 FROM grupos WHERE cliente = :c AND activo = 1 AND status <> 2 LIMIT 1"),
                              {"c": cli.id}).first():
                    return False
                cod = cx.execute(text("SELECT cliente_codigo FROM users WHERE id = :c"), {"c": cli.id}).scalar() or 0
        if not tels and not cod:
            return True
        sql = text("SELECT 1 FROM cptescli c JOIN clientes k ON k.Codigo = c.Cliente "
                   "WHERE (k.Codigo = :cod OR k.Telefonos IN :ts OR k.Celular IN :ts) "
                   "AND c.TipoCpte IN ('FC','PT') AND c.Total > 0 LIMIT 1").bindparams(bindparam("ts", expanding=True))
        with engine_erp.connect() as cx:
            return cx.execute(sql, {"cod": cod or -1, "ts": tels or ["-"]}).first() is None
    except Exception:
        log.exception("envio_primera.es_primera")
        return False


def activar(request, cli=None) -> None:
    if _CLAVE not in request.session and (cli is None or es_primera(cli)):
        request.session[_CLAVE] = int(time.time())


def quitar(request) -> None:
    request.session[_CLAVE] = 0       # 0 = ya no corresponde (y no se vuelve a activar)


def oferta(request, cli=None) -> dict | None:
    desde = request.session.get(_CLAVE)
    if not desde:
        return None
    quedan = desde + HORAS * 3600 - time.time()
    if quedan <= 0 or (cli is not None and not es_primera(cli)):
        return None
    horas = int(quedan // 3600)
    return {"minimo": MINIMO, "horas": HORAS,
            "quedan": f"{horas} h" if horas else f"{max(1, int(quedan // 60))} min"}
