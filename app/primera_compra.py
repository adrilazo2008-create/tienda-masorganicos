"""Productos marcados «para la primera compra» desde el panel: alimentan la pantalla de entrada (`/empeza`).

Tabla `productos_primera_compra` (base de la tienda; no se toca `mprimas`): `producto_id`, `marcado_en`.
"""
from __future__ import annotations

import logging

from sqlalchemy import text

from . import catalogo
from .db import engine_tienda

log = logging.getLogger(__name__)
_tabla_lista = False


def _asegurar_tabla() -> None:
    global _tabla_lista
    if _tabla_lista:
        return
    with engine_tienda.begin() as cx:
        cx.execute(text("CREATE TABLE IF NOT EXISTS productos_primera_compra ("
                        "producto_id INT PRIMARY KEY, marcado_en DATETIME NOT NULL)"))
    _tabla_lista = True


def ids() -> list[int]:
    try:
        _asegurar_tabla()
        with engine_tienda.connect() as cx:
            return [int(r[0]) for r in cx.execute(text(
                "SELECT producto_id FROM productos_primera_compra ORDER BY marcado_en, producto_id"))]
    except Exception:
        log.exception("primera_compra.ids")
        return []


def productos() -> list:
    """En el orden en que se marcaron; los que hoy no están a la venta no aparecen."""
    marcados = ids()
    d = catalogo.obtener_varios(marcados)
    return [d[i] for i in marcados if i in d]


def marcar(producto_id: int, valor: bool) -> None:
    _asegurar_tabla()
    sql = ("INSERT IGNORE INTO productos_primera_compra (producto_id, marcado_en) VALUES (:p, NOW())" if valor
           else "DELETE FROM productos_primera_compra WHERE producto_id = :p")
    with engine_tienda.begin() as cx:
        cx.execute(text(sql), {"p": producto_id})
