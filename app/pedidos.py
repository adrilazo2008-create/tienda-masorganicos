"""Escritura y lectura de pedidos en iebbbhrt_prueba_paginaweb.

CONTRATO CON EL SISTEMA DE ESCRITORIO (VB6 · frmPedidos · botón cmdPedidosWebMO · Sub CargapedidoMO):

  El VB6 lee los pedidos web de las TABLAS BASE `grupos` y `transacciones` (no de las vistas).
  Un pedido nuevo de la tienda =
      1 fila en `grupos`  con status = 0  ("Nuevo")
    + N filas en `transacciones`  con producto_id = mprimas.id  (id numérico, como texto)
  El cliente debe existir en `users` con `telefono` y `email` cargados (el VB6 lo cruza
  contra el ERP por esos campos).

  Campos de `grupos` que mira el VB6:
    cliente, efectivo (0=m.pago / 1=efectivo), id_sucursal (<>0 => retira),
    id_dirEnvio (<>0 => envío a esa dirección), id_zonaEnvio, precioEnvio,
    codigoDescuento (texto; si viene, busca %  en codigos_descuento), created_at,
    observacion, observacion2 (faltantes: la web manda ''), status.

Nada más. NO hay que tocar el ERP ni las vistas.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import bindparam, text
from sqlalchemy.engine import Connection

from .db import engine_erp, engine_tienda

STATUS_NUEVO = 0
STATUS_IMPORTADO = 1
STATUS_FACTURADO = 2

_RESERVA_CACHE: dict[str, tuple] = {}
_RESERVA_TTL = 60  # segundos


def stock_reservado() -> dict[int, Decimal]:
    """Cuánto de cada producto está en pedidos web todavía sin facturar: nuevos (`grupos.status=0`) y en preparación
    (`status=1`, de los últimos 10 días: los más viejos son huérfanos del sistema anterior que nunca pasaron a facturado;
    al facturar desde `conectar` el pedido pasa a `status=2` y el stock sale de movstock). Más lo que ya llegó y está
    apartado para un cliente (reservas «recibido»).
    `catalogo` lo resta del stock del ERP para no mostrar como disponible algo
    que en la práctica ya está comprometido. Cacheado 60s."""
    ahora = time.monotonic()
    hit = _RESERVA_CACHE.get("r")
    if hit and ahora - hit[0] < _RESERVA_TTL:
        return hit[1]
    sql = """
        SELECT t.producto_id AS pid, SUM(t.cantidad) AS cant
        FROM transacciones t
        JOIN grupos g ON g.id = t.grupo
        WHERE (g.status = 0 OR (g.status = 1 AND g.created_at >= NOW() - INTERVAL 10 DAY)) AND g.activo = 1
        GROUP BY t.producto_id
    """
    val: dict[int, Decimal] = {}
    with engine_tienda.connect() as cx:
        for r in cx.execute(text(sql)):
            try:
                val[int(r.pid)] = Decimal(str(r.cant or 0))
            except (TypeError, ValueError, ArithmeticError):
                continue
    # Mercaderia que ya llego y esta apartada para un cliente (reservas en estado «recibido», cargadas a mano o de la tienda):
    # sigue en el stock del ERP hasta que se le factura, pero ya no se puede ofrecer a otra persona. Las que viajan en un pedido
    # web nuevo ya estan contadas arriba (sus lineas), asi que no se descuentan dos veces.
    try:
        with engine_erp.connect() as cx:
            apartadas = cx.execute(text(
                "SELECT producto_id, cantidad, pedido_grupo_id FROM reservas WHERE estado = 'recibido'")).fetchall()
        if apartadas:
            ya_contados: set[int] = set()
            ids = sorted({int(r.pedido_grupo_id) for r in apartadas if r.pedido_grupo_id})
            if ids:
                with engine_tienda.connect() as cx:
                    ya_contados = {int(r.id) for r in cx.execute(
                        text("SELECT id FROM grupos WHERE (status = 0 OR (status = 1 AND created_at >= NOW() - INTERVAL 10 DAY)) "
                             "AND activo = 1 AND id IN :ids")
                        .bindparams(bindparam("ids", expanding=True)), {"ids": ids})}
            for r in apartadas:
                if r.pedido_grupo_id and int(r.pedido_grupo_id) in ya_contados:
                    continue
                pid = int(r.producto_id)
                val[pid] = val.get(pid, Decimal("0")) + Decimal(str(r.cantidad or 0))
    except Exception:
        pass   # sin la tabla o sin conexion al ERP la tienda sigue como antes
    _RESERVA_CACHE["r"] = (ahora, val)
    return val


@dataclass
class LineaPedido:
    producto_id: int          # mprimas.id
    cantidad: Decimal
    precio_unitario: Decimal   # = mprimas.Precio1 al momento de la compra
    unidad_id: int             # = mprimas.Unidad  (90000001 UN / 90000003 KG / ...)
    observacion: str = ""


@dataclass
class PedidoNuevo:
    cliente_id: int
    items: list[LineaPedido]
    efectivo: bool = True                 # True=efectivo, False=transferencia/débito/crédito/MP
    id_sucursal: int = 0                  # <>0 => retira en sucursal
    id_direccion_envio: int = 0           # <>0 => envío a esa direccion
    id_zona_envio: int = 0
    precio_envio: Decimal = Decimal("0.00")
    codigo_descuento: str = ""
    observacion: str = ""
    modalidad_envio: str = ""             # 'dia' | 'coordinar' | '' (retira) -- para recalcular envio si se edita

    @property
    def retira(self) -> int:
        return 1 if self.id_sucursal else 0

    def subtotal(self) -> Decimal:
        return sum((li.cantidad * li.precio_unitario for li in self.items), Decimal("0"))

    def total(self) -> Decimal:
        return self.subtotal() + Decimal(self.precio_envio or 0)


def _insertar(cx: Connection, p: PedidoNuevo) -> int:
    now = datetime.now()
    g = cx.execute(text("""
        INSERT INTO grupos
            (cliente, efectivo, retira, id_sucursal, id_dirEnvio, id_zonaEnvio,
             precioEnvio, codigoDescuento, status, created_at, updated_at,
             factura, aceptobolsas, observacion, observacion2, activo, modalidad_envio)
        VALUES
            (:cliente, :efectivo, :retira, :suc, :dir, :zona,
             :envio, :cod, :status, :now, NULL,
             0, 0, :obs, '', 1, :modalidad)
    """), dict(
        cliente=p.cliente_id,
        efectivo=1 if p.efectivo else 0,
        retira=p.retira,
        suc=p.id_sucursal,
        dir=p.id_direccion_envio,
        zona=p.id_zona_envio,
        envio=Decimal(p.precio_envio or 0),
        cod=(p.codigo_descuento or "").strip(),
        status=STATUS_NUEVO,
        now=now,
        obs=(p.observacion or "")[:500],
        modalidad=(p.modalidad_envio or None),
    ))
    grupo_id = int(g.lastrowid)

    for li in p.items:
        cx.execute(text("""
            INSERT INTO transacciones
                (grupo, producto_id, cantidad, precio, id_unidadMedidaProducto,
                 observacion, created_at, updated_at, porcentaje, activo)
            VALUES
                (:grupo, :pid, :cant, :precio, :um, :obs, :now, NULL, 0, 1)
        """), dict(
            grupo=grupo_id,
            pid=str(li.producto_id),
            cant=Decimal(li.cantidad),
            precio=Decimal(li.precio_unitario),
            um=li.unidad_id,
            obs=(li.observacion or "")[:191],
            now=now,
        ))
    return grupo_id


def _firma(items: list[LineaPedido]) -> list[tuple[int, float]]:
    return sorted((li.producto_id, round(float(li.cantidad), 2)) for li in items)


def pedido_reciente_igual(cliente_id: int, items: list[LineaPedido], minutos: int = 5) -> Optional[int]:
    """Si este cliente YA tiene un pedido creado en los últimos `minutos` con
    exactamente los mismos productos y cantidades, devuelve su id.

    Es la red de seguridad final contra pedidos duplicados: el token de
    sesión (ver checkout_confirmar) solo detecta el reenvío EXACTO de la
    misma carga de /checkout (doble clic). Si la persona recarga la página,
    vuelve atrás o abre el checkout de nuevo y confirma con el mismo
    carrito, eso genera un token distinto y el token no lo agarra — pero
    esto sí, porque compara contra lo que quedó grabado en la base."""
    if not items:
        return None
    firma = _firma(items)
    with engine_tienda.connect() as cx:
        candidatos = cx.execute(text("""
            SELECT id FROM grupos
            WHERE cliente = :cliente_id
              AND created_at >= DATE_SUB(NOW(), INTERVAL :minutos MINUTE)
              AND activo = 1
            ORDER BY id DESC
            LIMIT 5
        """), {"cliente_id": cliente_id, "minutos": minutos}).all()
        for row in candidatos:
            filas = cx.execute(text(
                "SELECT producto_id, cantidad FROM transacciones WHERE grupo = :g"
            ), {"g": row.id}).all()
            firma_existente = sorted((int(f.producto_id), round(float(f.cantidad), 2)) for f in filas)
            if firma_existente == firma:
                return int(row.id)
    return None


def _ocultar_anteriores_del_cliente(cliente_id: int, grupo_nuevo_id: int, minutos: int = 10) -> int:
    """Si este cliente tiene OTROS pedidos recién creados (mismos `minutos`),
    se asume que este pedido nuevo los reemplaza — agregó, sacó o cambió
    algo y volvió a cerrar — y se ocultan los anteriores (status=2,
    activo=0), para que a la tienda le llegue SOLO el definitivo sin que
    haya que compararlos a mano. No se borra nada: quedan igual en la base,
    solo salen de la cola del sistema de escritorio."""
    with engine_tienda.begin() as cx:
        r = cx.execute(text("""
            UPDATE grupos
            SET status = 2, activo = 0
            WHERE cliente = :cliente_id
              AND id <> :nuevo
              AND created_at >= DATE_SUB(NOW(), INTERVAL :minutos MINUTE)
              AND activo = 1
        """), {"cliente_id": cliente_id, "nuevo": grupo_nuevo_id, "minutos": minutos})
        return r.rowcount


def crear(p: PedidoNuevo) -> int:
    """Inserta el pedido y devuelve el nº de grupo.

    Antes de grabar, chequea que no sea un duplicado EXACTO de algo que este
    mismo cliente ya mandó hace unos minutos (`pedido_reciente_igual`) — si
    lo es, devuelve el id del pedido existente SIN insertar uno nuevo.

    Si no es exacto pero igual hay un pedido MÁS VIEJO reciente del mismo
    cliente (cambió de idea, sacó o agregó algo y volvió a confirmar), este
    pedido nuevo se toma como el definitivo y el anterior se oculta solo
    (`_ocultar_anteriores_del_cliente`) — así no queda en la tienda la
    versión vieja del pedido para revisar a mano.

    El chequeo de duplicado y el insert conviven en un GET_LOCK por cliente:
    sin esto, dos confirmaciones casi simultáneas del mismo cliente (doble
    tap, o el navegador reintentando un POST que ya había llegado al
    servidor) pueden pasar las dos el chequeo de "no hay duplicado" ANTES de
    que cualquiera de las dos llegue a insertar — cada una ve la tabla sin el
    pedido de la otra todavía — y las dos terminan grabando un pedido real
    cada una. Eso fue justamente lo que le pasó a Daiana Cwik y Joy Serfaty
    el 2026-09-22: cada confirmación SE GRABABA bien en la base, pero el
    cliente no veía la confirmación (posible timeout / reintento del
    navegador) y volvía a intentar, generando pedidos de verdad repetidos."""
    if not p.items:
        raise ValueError("El pedido no tiene items.")
    lock_name = f"checkout_cliente_{p.cliente_id}"
    with engine_tienda.connect() as cx:
        cx.execute(text("SELECT GET_LOCK(:n, 10)"), {"n": lock_name})
        cx.commit()  # GET_LOCK es de sesión, no de transacción: el commit no lo libera
        try:
            dup = pedido_reciente_igual(p.cliente_id, p.items)
            if dup:
                return dup
            with cx.begin():
                grupo_id = _insertar(cx, p)
            _ocultar_anteriores_del_cliente(p.cliente_id, grupo_id)
            return grupo_id
        finally:
            cx.execute(text("SELECT RELEASE_LOCK(:n)"), {"n": lock_name})
            cx.commit()


# ---------------------------------------------------------------- lectura / historial

@dataclass
class PedidoResumen:
    id: int
    fecha: datetime
    estado: str
    total: Decimal
    cantidad_items: int
    editable: bool = False


_ESTADOS = {0: "Recibido", 1: "En preparación", 2: "Facturado"}


def historial(cliente_id: int, limite: int = 30) -> list[PedidoResumen]:
    sql = """
        SELECT g.id, g.created_at, g.status,
               COALESCE(SUM(t.cantidad * t.precio), 0) + g.precioEnvio AS total,
               COUNT(t.id) AS n
        FROM grupos g
        LEFT JOIN transacciones t ON t.grupo = g.id AND t.activo = 1
        WHERE g.cliente = :c AND g.activo = 1
        GROUP BY g.id, g.created_at, g.status, g.precioEnvio
        ORDER BY g.id DESC
        LIMIT :lim
    """
    with engine_tienda.connect() as cx:
        return [
            PedidoResumen(int(r.id), r.created_at, _ESTADOS.get(int(r.status), "Recibido"),
                          Decimal(str(r.total or 0)), int(r.n), editable=(int(r.status) == STATUS_NUEVO))
            for r in cx.execute(text(sql), {"c": cliente_id, "lim": limite})
        ]


def habituales(cliente_id: int, limite: int = 20) -> list[int]:
    """producto_id de lo que este cliente ya compró, los más frecuentes primero.
    Junta TODOS sus pedidos (tienda nueva y la vieja masorganicos.online)."""
    sql = """
        SELECT t.producto_id AS pid, COUNT(*) AS veces, MAX(g.created_at) AS ult
        FROM transacciones t
        JOIN grupos g ON g.id = t.grupo
        WHERE g.cliente = :c AND g.activo = 1
        GROUP BY t.producto_id
        ORDER BY veces DESC, ult DESC
        LIMIT :lim
    """
    out: list[int] = []
    with engine_tienda.connect() as cx:
        for r in cx.execute(text(sql), {"c": cliente_id, "lim": limite}):
            try:
                out.append(int(r.pid))
            except (TypeError, ValueError):
                continue
    return out


def comprados_junto_a(producto_ids: list[int], limite: int = 12) -> list[int]:
    """Cross-sell real: producto_id que más veces aparecieron en el MISMO
    pedido junto a alguno de `producto_ids`, los más frecuentes primero.
    A diferencia de `habituales()` (lo que ESTE cliente ya compró), esto mira
    TODOS los pedidos históricos — sirve igual para un visitante nuevo, sin
    cuenta ni historial propio."""
    if not producto_ids:
        return []
    sql = text("""
        SELECT t2.producto_id AS pid, COUNT(DISTINCT t2.grupo) AS veces
        FROM transacciones t1
        JOIN transacciones t2 ON t2.grupo = t1.grupo AND t2.producto_id <> t1.producto_id
        JOIN grupos g ON g.id = t1.grupo
        WHERE t1.producto_id IN :ids AND t1.activo = 1 AND t2.activo = 1 AND g.activo = 1
        GROUP BY t2.producto_id
        ORDER BY veces DESC
        LIMIT :lim
    """).bindparams(bindparam("ids", expanding=True))
    ids_txt = [str(p) for p in producto_ids]
    out: list[int] = []
    with engine_tienda.connect() as cx:
        for r in cx.execute(sql, {"ids": ids_txt, "lim": limite}):
            try:
                out.append(int(r.pid))
            except (TypeError, ValueError):
                continue
    return out


def resumen_confirmacion(numero: int) -> Optional[dict]:
    """Arma los datos de /checkout/ok leyendo de la base, en vez de guardar el
    pedido entero en la sesión (cookie firmada). Un carrito grande (30+
    items, como le pasó a Daiana Cwik) hace que esa cookie supere el límite
    de ~4KB que aceptan los navegadores, que la descartan en silencio: el
    cliente vuelve a quedar con la sesión vieja (carrito lleno) y sin ver la
    confirmación, y por eso reintenta el pedido de nuevo. Guardando solo el
    número de pedido en sesión y reconstruyendo esto acá, la cookie queda
    chica pase lo que pase el tamaño del carrito."""
    from . import catalogo, clientes, zonas  # imports diferidos: evitan import circular

    with engine_tienda.connect() as cx:
        g = cx.execute(text("SELECT * FROM grupos WHERE id = :id"), {"id": numero}).first()
        if not g:
            return None
        lineas = cx.execute(text(
            "SELECT producto_id, cantidad, precio FROM transacciones "
            "WHERE grupo = :id AND activo = 1"), {"id": numero}).all()

    cli = clientes.obtener(int(g.cliente))
    prods = catalogo.obtener_varios([int(l.producto_id) for l in lineas])
    items = [{
        "cant": float(l.cantidad),
        "nombre": prods[int(l.producto_id)].nombre if int(l.producto_id) in prods else f"Producto {l.producto_id}",
        "unidad": prods[int(l.producto_id)].unidad if int(l.producto_id) in prods else "",
        "precio": float(l.precio),
    } for l in lineas]
    subtotal = sum((Decimal(str(l.cantidad)) * Decimal(str(l.precio)) for l in lineas), Decimal("0"))
    envio = Decimal(str(g.precioEnvio or 0))

    suc_nombre = ""
    if g.id_sucursal:
        suc_nombre = next((s.descripcion for s in zonas.sucursales() if s.id == g.id_sucursal), "")

    envio_modalidad = {
        "dia": "Envío el día de reparto de la zona",
        "coordinar": "Envío a coordinar día/horario",
    }.get(g.modalidad_envio or "", "")

    return {
        "numero": numero,
        "simulado": False,
        "cliente": cli.nombre_completo if cli else "",
        "telefono": cli.telefono if cli else "",
        "email": cli.email if cli else "",
        "retira": bool(g.id_sucursal),
        "sucursal": suc_nombre,
        "envio": float(envio),
        "envio_modalidad": envio_modalidad,
        "efectivo": bool(g.efectivo),
        "descuento": g.codigoDescuento or "",
        "items": items,
        "subtotal": float(subtotal),
        "total": float(subtotal + envio),
    }


def detalle(pedido_id: int, cliente_id: Optional[int] = None) -> Optional[dict]:
    with engine_tienda.connect() as cx:
        g = cx.execute(text("SELECT * FROM grupos WHERE id = :id"), {"id": pedido_id}).first()
        if not g or (cliente_id is not None and int(g.cliente) != cliente_id):
            return None
        lineas = cx.execute(text(
            "SELECT id, producto_id, cantidad, precio, observacion FROM transacciones "
            "WHERE grupo = :id AND activo = 1 ORDER BY id"), {"id": pedido_id}).all()
    return {
        "id": int(g.id),
        "fecha": g.created_at,
        "estado": _ESTADOS.get(int(g.status), "Recibido"),
        "status": int(g.status),
        "activo": bool(g.activo),
        "editable": int(g.status) == STATUS_NUEVO and bool(g.activo),
        "retira": bool(g.retira),
        "id_zona_envio": int(g.id_zonaEnvio or 0),
        "modalidad_envio": g.modalidad_envio or "",
        "precio_envio": Decimal(str(g.precioEnvio or 0)),
        "codigo_descuento": g.codigoDescuento or "",
        "observacion": g.observacion or "",
        "lineas": [dict(id=int(l.id), producto_id=int(l.producto_id), cantidad=Decimal(str(l.cantidad)),
                        precio=Decimal(str(l.precio)), observacion=l.observacion or "")
                   for l in lineas],
    }


# ---------------------------------------------------------------- edición del cliente (mientras status=0)

class PedidoNoEditable(Exception):
    """El pedido ya se empezó a preparar (o no es de este cliente): no se puede tocar más."""


class ProductoNoDisponible(Exception):
    """El producto ya no existe en el catálogo vendible."""


class LineaReservada(Exception):
    """La linea corresponde a una reserva ya hecha: no se puede sacar ni bajar (hay que escribir por WhatsApp)."""


class PedidoQuedariaVacio(Exception):
    """No se deja sacar el último producto de un pedido (para cancelarlo del todo, que escriba)."""


def pedido_abierto(cliente_id: int):
    """El pedido más reciente del cliente que todavía se puede editar (status Nuevo, activo), o None.
    Se usa para ofrecerle sumar el carrito a ese pedido en vez de crear otro (caso 2026-10-28:
    una clienta hizo un segundo pedido 47 minutos después del primero). Nunca levanta excepción."""
    try:
        with engine_tienda.connect() as cx:
            g = cx.execute(text(
                "SELECT id, created_at FROM grupos WHERE cliente = :c AND status = :s AND activo = 1 "
                "ORDER BY id DESC LIMIT 1"), {"c": cliente_id, "s": STATUS_NUEVO}).first()
        return {"id": int(g.id), "creado": g.created_at} if g else None
    except Exception:
        return None


def pendiente_similar(cliente_id: int, producto_ids) -> Optional[dict]:
    """Pedido del cliente que todavía NO se entregó (sin preparar o en preparación) y que ya trae casi los mismos productos que
    este carrito (2026-11-18: una clienta sumó el carrito a su pedido y a los 2 minutos «repitió» ese pedido y lo confirmó: salió
    dos veces). Devuelve {id, status, coinciden, total} o None. Cuenta como parecido si coinciden al menos 3 productos y el 70 %
    del carrito. Nunca levanta excepción."""
    ids = {int(i) for i in producto_ids if str(i).isdigit()}
    if not cliente_id or len(ids) < 3:
        return None
    try:
        with engine_tienda.connect() as cx:
            pedidos_pend = cx.execute(text(
                "SELECT id, status FROM grupos WHERE cliente = :c AND status IN (:s0, :s1) AND activo = 1 "
                "AND created_at >= DATE_SUB(NOW(), INTERVAL 30 DAY) ORDER BY id DESC LIMIT 5"),
                {"c": cliente_id, "s0": STATUS_NUEVO, "s1": STATUS_IMPORTADO}).all()
            for g in pedidos_pend:
                filas = cx.execute(text("SELECT producto_id FROM transacciones WHERE grupo = :g AND activo = 1"), {"g": g.id}).all()
                en_pedido = {int(f.producto_id) for f in filas if str(f.producto_id).isdigit()}
                coinciden = len(ids & en_pedido)
                if coinciden >= 3 and coinciden >= 0.7 * len(ids):
                    return {"id": int(g.id), "status": int(g.status), "coinciden": coinciden, "total": len(ids)}
    except Exception:
        return None
    return None


def pendiente_resumen(cliente_id: int):
    """Resumen del pedido editable más reciente del cliente (id, productos, total) para el aviso de toda la tienda
    («Tenés un pedido sin preparar»). Una sola consulta; si falla, None."""
    try:
        with engine_tienda.connect() as cx:
            r = cx.execute(text(
                "SELECT g.id, COALESCE(SUM(t.cantidad * t.precio), 0) + g.precioEnvio AS total, COUNT(t.id) AS n "
                "FROM grupos g LEFT JOIN transacciones t ON t.grupo = g.id AND t.activo = 1 "
                "WHERE g.cliente = :c AND g.status = :s AND g.activo = 1 "
                "GROUP BY g.id, g.precioEnvio ORDER BY g.id DESC LIMIT 1"), {"c": cliente_id, "s": STATUS_NUEVO}).first()
        return {"id": int(r.id), "total": Decimal(str(r.total or 0)), "productos": int(r.n)} if r else None
    except Exception:
        return None


def puede_editar(pedido_id: int, cliente_id: int) -> bool:
    d = detalle(pedido_id, cliente_id)
    return bool(d and d["editable"])


def _bloquear_editable(cx: Connection, pedido_id: int, cliente_id: int):
    """Bloquea la fila de `grupos` (FOR UPDATE) y confirma que se puede editar,
    todo dentro de la misma transaccion en la que se va a aplicar el cambio --
    para no pisarse con el momento justo en que se pasa a 'En preparación'."""
    g = cx.execute(text(
        "SELECT status, activo, cliente FROM grupos WHERE id = :id FOR UPDATE"
    ), {"id": pedido_id}).first()
    if not g or int(g.cliente) != cliente_id or int(g.status) != STATUS_NUEVO or not g.activo:
        raise PedidoNoEditable()


def _recalcular_envio(cx: Connection, pedido_id: int) -> None:
    from . import envio_primera, zonas  # import diferido: zonas no depende de pedidos

    g = cx.execute(text(
        "SELECT retira, id_zonaEnvio, modalidad_envio, observacion FROM grupos WHERE id = :id"
    ), {"id": pedido_id}).first()
    if not g or g.retira:
        return
    z = zonas.zona(int(g.id_zonaEnvio or 0))
    if not z:
        return
    subtotal = cx.execute(text(
        "SELECT COALESCE(SUM(cantidad * precio), 0) FROM transacciones WHERE grupo = :id AND activo = 1"
    ), {"id": pedido_id}).scalar()
    nuevo_envio = zonas.costo_envio(z, Decimal(str(subtotal)), g.modalidad_envio or "coordinar")
    obs = g.observacion or ""
    if envio_primera.MARCA in obs or envio_primera.MARCA_COBRA in obs:
        if Decimal(str(subtotal)) >= envio_primera.MINIMO:
            nuevo_envio = Decimal("0.00")
            nueva = obs.replace(envio_primera.MARCA_COBRA, envio_primera.MARCA)
        else:                                   # que el cartel no diga NO COBRAR si el envío volvió a cobrarse
            nueva = obs.replace(envio_primera.MARCA, envio_primera.MARCA_COBRA)
        if nueva != obs:
            cx.execute(text("UPDATE grupos SET observacion = :o WHERE id = :id"), {"o": nueva, "id": pedido_id})
    cx.execute(text("UPDATE grupos SET precioEnvio = :envio, updated_at = :now WHERE id = :id"),
               {"envio": nuevo_envio, "now": datetime.now(), "id": pedido_id})


def _tipo_entrega(pedido_id: int) -> str:
    """Para etiquetar una reserva creada a partir de este pedido -- ver reservas.py."""
    with engine_tienda.connect() as cx:
        g = cx.execute(text("SELECT retira FROM grupos WHERE id = :id"), {"id": pedido_id}).first()
    return "retiro" if (g and g.retira) else "envio"


def _producto_para_agregar(producto_id: int):
    """Trae el producto del catálogo YA filtrado por stock (misma regla que la
    tienda). Si no aparece, no se puede agregar (agotado en un rubro con
    control de stock, o directamente no existe)."""
    from . import catalogo  # import diferido: catalogo importa pedidos (stock_reservado)

    p = catalogo.obtener(producto_id)
    if not p:
        raise ProductoNoDisponible()
    return p


def agregar_item(pedido_id: int, cliente_id: int, producto_id: int, cantidad: Decimal,
                  observacion: str = "", forzar_reserva: bool = False, cantidad_reserva=None) -> None:
    """`forzar_reserva`: el resto que no habia en stock y la persona pidio reservar (2026-11-02): la linea va marcada como
    reserva y crea la fila en `reservas`, aunque el producto no sea de los que reservan solos. En ese caso el producto
    puede estar oculto por falta de stock, asi que se busca con `obtener_con_disponible`."""
    from . import catalogo

    p = catalogo.obtener_con_disponible(producto_id) if forzar_reserva else _producto_para_agregar(producto_id)
    if not p:
        raise ProductoNoDisponible()
    es_reserva = catalogo.es_reserva(p) or forzar_reserva
    obs = catalogo.marcar_reserva_en_obs(observacion, es_reserva, con_stock=not p.agotado and not forzar_reserva)
    now = datetime.now()
    with engine_tienda.begin() as cx:
        _bloquear_editable(cx, pedido_id, cliente_id)
        cx.execute(text("""
            INSERT INTO transacciones
                (grupo, producto_id, cantidad, precio, id_unidadMedidaProducto,
                 observacion, created_at, updated_at, porcentaje, activo)
            VALUES
                (:grupo, :pid, :cant, :precio, :um, :obs, :now, NULL, 0, 1)
        """), dict(grupo=pedido_id, pid=str(p.id), cant=Decimal(cantidad), precio=p.precio,
                    um=p.unidad_id, obs=obs[:191], now=now))
        _recalcular_envio(cx, pedido_id)

    if es_reserva:
        from . import clientes, reservas
        try:
            cli = clientes.obtener(cliente_id)
            reservas.crear(producto_id=p.id, producto_nombre=p.nombre,
                            cliente_codigo=cli.cliente_codigo if cli else None,
                            nombre=cli.nombre_completo if cli else "", telefono=cli.telefono if cli else None,
                            cantidad=Decimal(cantidad if cantidad_reserva is None else cantidad_reserva),
                            pedido_grupo_id=pedido_id, tipo_entrega=_tipo_entrega(pedido_id))
        except Exception:
            import logging
            logging.getLogger("tienda.errores").exception(
                "No se pudo crear la reserva al editar el pedido %s (producto %s)", pedido_id, p.id)


_TABLA_QUITADAS_LISTA = False


def asegurar_tabla_quitadas() -> None:
    """Archivo de las líneas que el cliente sacó de un pedido ya hecho. Se
    guardan acá (no como `activo = 0` en `transacciones`) porque el sistema de
    escritorio (VB6) baja TODAS las líneas de `transacciones` sin mirar `activo`
    (pedido #22318, 05/10/2026: la clienta sacó 6 y a Adriana le llegaron 18)."""
    global _TABLA_QUITADAS_LISTA
    if _TABLA_QUITADAS_LISTA:
        return
    with engine_tienda.begin() as cx:
        cx.execute(text("""
            CREATE TABLE IF NOT EXISTS transacciones_quitadas (
                id BIGINT NOT NULL PRIMARY KEY,
                grupo BIGINT NOT NULL,
                producto_id VARCHAR(191) NULL,
                cantidad DOUBLE NULL,
                precio DOUBLE NULL,
                observacion VARCHAR(191) NULL,
                creada_en DATETIME NULL,
                quitada_en DATETIME NOT NULL,
                INDEX (grupo)
            )
        """))
    _TABLA_QUITADAS_LISTA = True


def _archivar_y_borrar_linea(cx: Connection, transaccion_id: int, pedido_id: int) -> None:
    cx.execute(text("""
        INSERT IGNORE INTO transacciones_quitadas
            (id, grupo, producto_id, cantidad, precio, observacion, creada_en, quitada_en)
        SELECT id, grupo, producto_id, cantidad, precio, observacion, created_at, NOW()
        FROM transacciones WHERE id = :id AND grupo = :g
    """), {"id": transaccion_id, "g": pedido_id})
    cx.execute(text("DELETE FROM transacciones WHERE id = :id AND grupo = :g"),
               {"id": transaccion_id, "g": pedido_id})


def limpiar_lineas_desactivadas(solo_pendientes: bool = True) -> int:
    """Archiva y borra las líneas `activo = 0` que quedaron de antes (los pedidos
    Nuevos todavía no bajaron al VB6: si se bajaran así, llegarían de más)."""
    asegurar_tabla_quitadas()
    filtro = "AND g.status = 0" if solo_pendientes else ""
    with engine_tienda.begin() as cx:
        filas = cx.execute(text(f"""
            SELECT t.id, t.grupo FROM transacciones t JOIN grupos g ON g.id = t.grupo
            WHERE t.activo = 0 AND g.activo = 1 {filtro}
        """)).all()
        for tid, gid in filas:
            _archivar_y_borrar_linea(cx, int(tid), int(gid))
        return len(filas)


def quitar_item(pedido_id: int, cliente_id: int, transaccion_id: int) -> None:
    asegurar_tabla_quitadas()
    with engine_tienda.begin() as cx:
        _bloquear_editable(cx, pedido_id, cliente_id)
        _controlar_reservada(cx, pedido_id, transaccion_id, None)
        n_activas = cx.execute(text(
            "SELECT COUNT(*) FROM transacciones WHERE grupo = :g AND activo = 1"
        ), {"g": pedido_id}).scalar()
        if n_activas <= 1:
            raise PedidoQuedariaVacio()
        _archivar_y_borrar_linea(cx, transaccion_id, pedido_id)
        _recalcular_envio(cx, pedido_id)


def _controlar_reservada(cx: Connection, pedido_id: int, transaccion_id: int, nueva) -> None:
    """Si la linea es de un producto con reserva abierta en este pedido: no se saca (`nueva` None) ni se baja de lo reservado."""
    from . import reservas
    reservado = reservas.de_pedido(pedido_id)
    if not reservado:
        return
    fila = cx.execute(text("SELECT producto_id FROM transacciones WHERE id = :id AND grupo = :g"),
                      {"id": transaccion_id, "g": pedido_id}).first()
    try:
        minimo = reservado.get(int(fila[0])) if fila else None
    except (TypeError, ValueError):
        minimo = None
    if minimo and (nueva is None or Decimal(nueva) < minimo):
        raise LineaReservada()


def cambiar_cantidad(pedido_id: int, cliente_id: int, transaccion_id: int, cantidad: Decimal) -> None:
    with engine_tienda.begin() as cx:
        _bloquear_editable(cx, pedido_id, cliente_id)
        _controlar_reservada(cx, pedido_id, transaccion_id, cantidad)
        cx.execute(text(
            "UPDATE transacciones SET cantidad = :cant, updated_at = :now "
            "WHERE id = :id AND grupo = :g AND activo = 1"
        ), {"cant": Decimal(cantidad), "now": datetime.now(), "id": transaccion_id, "g": pedido_id})
        _recalcular_envio(cx, pedido_id)
