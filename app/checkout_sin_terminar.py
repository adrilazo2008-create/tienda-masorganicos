"""Registro de quien abre la pantalla de confirmar pedido (checkout) y no lo termina.

Tabla `checkout_sin_terminar` (base de la tienda), una fila por intento: quién es (si inició sesión o si escribió su
celular), qué tenía en el carrito, el último error que le apareció y, si venía de un anuncio, de cuál. Cuando el pedido
se confirma, la fila queda con `grupo_id`. La lee `conectar` (Marketing → Pedidos sin terminar).

Nada de esto puede romper ni demorar el checkout: cualquier error se registra en el log y se sigue.
"""
from __future__ import annotations

import logging

from sqlalchemy import text

from .db import engine_tienda
from .formato import cantidad as fmt_cantidad

log = logging.getLogger(__name__)
_tabla_lista = False
_CLAVE = "chk_id"


def _asegurar_tabla() -> None:
    global _tabla_lista
    if _tabla_lista:
        return
    with engine_tienda.begin() as cx:
        cx.execute(text("""
            CREATE TABLE IF NOT EXISTS checkout_sin_terminar (
                id INT AUTO_INCREMENT PRIMARY KEY,
                creado_en DATETIME NOT NULL,
                actualizado_en DATETIME NOT NULL,
                veces INT NOT NULL DEFAULT 1,
                user_id INT NULL,
                cliente_codigo INT NULL,
                nombre VARCHAR(120) NULL,
                telefono VARCHAR(20) NULL,
                productos TEXT NULL,
                subtotal DECIMAL(12,2) NULL,
                zona VARCHAR(60) NULL,
                error VARCHAR(255) NULL,
                utm_campaign VARCHAR(150) NULL,
                utm_content VARCHAR(150) NULL,
                grupo_id INT NULL,
                contactado_en DATETIME NULL,
                descartado TINYINT NOT NULL DEFAULT 0,
                KEY ix_fecha (actualizado_en)
            )
        """))
    _tabla_lista = True


def _ignorar(request) -> bool:
    from . import accesos, meta_capi
    if request.cookies.get("mo_interno") == "1" or meta_capi.es_host_local(request):
        return True
    ua = (request.headers.get("user-agent") or "").lower()
    return not ua or any(r in ua for r in accesos._ROBOTS)


def _actualizar(cx, fila_id: int, datos: dict) -> None:
    datos = {k: v for k, v in datos.items() if v not in (None, "")}
    sets = ", ".join(f"{k} = :{k}" for k in datos)
    cx.execute(text(f"UPDATE checkout_sin_terminar SET actualizado_en = NOW(){', ' + sets if sets else ''} "
                    "WHERE id = :_id AND grupo_id IS NULL"), {**datos, "_id": fila_id})


def _datos_cliente(cli) -> dict:
    if not cli or not getattr(cli, "id", 0):
        return {}
    return {"user_id": cli.id, "cliente_codigo": cli.cliente_codigo, "nombre": (cli.nombre_completo or "")[:120],
            "telefono": str(cli.telefono or "")[:20]}


def registrar(request, car, cli=None, error: str | None = None) -> None:
    """Al mostrar el checkout (la primera vez y cada vez que vuelve con un error)."""
    try:
        if car is None or car.vacio or _ignorar(request):
            return
        _asegurar_tabla()
        atrib = request.session.get("atrib") or {}
        datos = {
            **_datos_cliente(cli),
            "productos": "\n".join(f"{fmt_cantidad(l.cantidad)} x {l.producto.nombre}" for l in car.lineas)[:4000],
            "subtotal": car.subtotal,
            "error": (error or "")[:255],
            "utm_campaign": atrib.get("utm_campaign"),
            "utm_content": atrib.get("utm_content"),
        }
        with engine_tienda.begin() as cx:
            fila = request.session.get(_CLAVE)
            if fila and cx.execute(text(
                    "SELECT 1 FROM checkout_sin_terminar WHERE id = :i AND grupo_id IS NULL "
                    "AND creado_en >= NOW() - INTERVAL 2 DAY"), {"i": fila}).first():
                _actualizar(cx, fila, datos)
                if request.method == "GET":
                    cx.execute(text("UPDATE checkout_sin_terminar SET veces = veces + 1 WHERE id = :i"), {"i": fila})
                return
            datos = {k: v for k, v in datos.items() if v not in (None, "")}
            cols = ", ".join(datos)
            vals = ", ".join(f":{k}" for k in datos)
            r = cx.execute(text(f"INSERT INTO checkout_sin_terminar (creado_en, actualizado_en, {cols}) "
                                f"VALUES (NOW(), NOW(), {vals})"), datos)
            request.session[_CLAVE] = r.lastrowid
    except Exception:
        log.exception("checkout_sin_terminar.registrar")


def anotar(request, cli=None, telefono: str = "", zona: str = "", error: str = "") -> None:
    """Suma un dato al intento en curso: el celular que escribió, la zona que eligió o un aviso de error."""
    try:
        fila = request.session.get(_CLAVE)
        if not fila or _ignorar(request):
            return
        from . import clientes
        datos = _datos_cliente(cli)
        if telefono and clientes.celular_valido(telefono):
            datos["telefono"] = str(clientes.normalizar_telefono(telefono))[:20]
        datos["zona"] = zona[:60]
        datos["error"] = error[:255]
        _asegurar_tabla()
        with engine_tienda.begin() as cx:
            _actualizar(cx, fila, datos)
    except Exception:
        log.exception("checkout_sin_terminar.anotar")


def completar(request, grupo_id: int) -> None:
    """El pedido se confirmó (o se sumó a uno abierto): deja de estar pendiente."""
    try:
        fila = request.session.pop(_CLAVE, None)
        if not fila:
            return
        _asegurar_tabla()
        with engine_tienda.begin() as cx:
            cx.execute(text("UPDATE checkout_sin_terminar SET grupo_id = :g, actualizado_en = NOW() WHERE id = :i"),
                       {"g": grupo_id, "i": fila})
    except Exception:
        log.exception("checkout_sin_terminar.completar")
