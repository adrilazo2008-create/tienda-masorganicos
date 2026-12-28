"""Lectura del catálogo desde el ERP (iebbbhrt_masorganicos).

Producto vendible en la web  ==  mprimas.noweb = 0  AND  mprimas.Activo = 'SI'
Precio de venta web          ==  mprimas.Precio1
Clave para el pedido         ==  mprimas.id   (se guarda en transacciones.producto_id)
Nombre de archivo de foto    ==  mprimas.Codigo  ->  <Codigo>.jpg

Estructura de categorías (2 niveles):
  rubro (VERDURAS, FRUTAS, ALMACEN, ...)  ->  categoría (VERDURAS DE HOJA, HORTALIZAS, ...)
  parametros P=32 = categorías (con Id_rubro)  ·  parametros P=33 = rubros
"""
from __future__ import annotations

import re
import time
import unicodedata
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Optional

from sqlalchemy import bindparam, text

from .db import engine_erp

# --- caché en memoria con TTL para consultas que casi no cambian --------------
_cache: dict[str, tuple[float, object]] = {}


def _cacheado(clave: str, ttl: float, calc):
    ahora = time.monotonic()
    hit = _cache.get(clave)
    if hit and ahora - hit[0] < ttl:
        return hit[1]
    val = calc()
    _cache[clave] = (ahora, val)
    return val

# parametros con Parametro = 9
UNIDADES = {90000001: "UN", 90000003: "KG", 90000004: "LT", 90000011: "PQTE"}

# Debajo de este stock se muestra el cartel "pocas unidades / sujeto a confirmación".
STOCK_ALERTA = 3

# El stock que cuenta para la web es SOLO el del depósito Central (sucursales.Central).
DEPOSITO_CENTRAL = 50000004

# Rubros donde NO se controla stock para mostrar/ocultar: llega mercadería fresca
# seguido y el stock del ERP no refleja bien lo disponible. En el resto (almacén,
# comidas elaboradas, salud/higiene/belleza) si no queda stock DISPONIBLE
# (= stock del ERP menos lo ya pedido por la web y sin bajar al sistema todavía,
# ver pedidos.stock_reservado) el producto directamente se saca de la tienda.
RUBROS_SIN_CONTROL_STOCK = {1, 2, 3}  # Verduras, Frutas, Granja y Tambo

# De los rubros sin control de stock, solo Granja y Tambo tiene reposición
# real por proveedor (leche de cabra, etc.) que Adriana consolida a mano —
# por eso solo estos productos generan fila en `reservas` y muestran cartel
# "Agotado" / botón "Reservar". Verduras/Frutas (2026-09-24, a pedido
# explícito de Adriana) no muestran ningún aviso de stock: ahí el stock en 0
# es la normalidad de todos los días, no algo a encargar ni a destacar.
RUBRO_GRANJA = 3
RUBROS_SIN_AVISO_STOCK = {1, 2}  # Verduras, Frutas: sin cartel Agotado/Pocas unidades ni botón Reservar

# Texto que se antepone a la observación del ítem del pedido cuando se pide
# como reserva (agotado + Granja), para que se vea de un vistazo en el
# detalle del pedido / lo que baja el VB6 — sin esto no había forma de
# distinguir a simple vista un ítem reservado de uno normal.
TEXTO_RESERVA = "RESERVA (sin stock, encargar a proveedor)"


# Para productos de proveedores marcados "siempre reservar" (ver reservas.py):
# la persona los pide como cualquier otro, pero hay stock -- se anota igual
# como reserva porque tiene que esperar la proxima entrega del proveedor.
TEXTO_RESERVA_PROXIMA_ENTREGA = "RESERVA (entrega próxima del proveedor)"


def es_reserva(p) -> bool:
    """True si pedir este producto tiene que generar una fila en `reservas`:
    Granja agotado (flujo de siempre), o producto de un proveedor marcado
    "siempre reservar" aunque haya stock (2026-10-03, pedido de Adriana: leche
    y yogures de cabra / recria, que se piden para la entrega fresca)."""
    from . import reservas
    return (p.agotado and p.rubro_id == RUBRO_GRANJA) or reservas.es_reserva_siempre(p.id)


_RE_MARCA_RESERVA = re.compile(r"RESERVA \([^)]*(?:\)|$)\.?\s*")


def sin_marca_reserva(observacion: str) -> str:
    """La observacion sin ninguna marca «RESERVA (...)», tambien las repetidas o cortadas a la mitad."""
    return _RE_MARCA_RESERVA.sub("", observacion or "").strip(" .")


def marcar_reserva_en_obs(observacion: str, es_reserva: bool, con_stock: bool = False) -> str:
    """Antepone la marca de reserva UNA sola vez: si la linea ya la traia (el pedido se edito o se volvio a armar), se
    reemplaza en vez de apilarse (llegaban a juntarse cuatro y el campo las cortaba a la mitad)."""
    obs = (observacion or "").strip()
    if not es_reserva:
        return obs
    obs = sin_marca_reserva(obs)
    texto = TEXTO_RESERVA_PROXIMA_ENTREGA if con_stock else TEXTO_RESERVA
    return f"{texto}. {obs}" if obs else texto

# Orden de los rubros en el menú (Codigo del parámetro 33).
# Reagrupamiento hecho en el ERP (sept 2026): Limpieza(Varios)→Belleza,
# Bebidas→Almacén, Suplementos Dietarios→Belleza (rubro 10 renombrado
# "Salud, Higiene y Belleza"). Quedaron 6 rubros; 14/15/16 vacíos.
ORDEN_RUBROS = [1, 2, 3, 5, 4, 10]

# etiquetas (iconos): id -> (nombre legible, orden de prioridad para mostrar)
ETIQUETAS = {
    4: ("Orgánico", 0), 5: ("Agroecológico", 1), 6: ("Pastoril", 2),
    1: ("Sin T.A.C.C.", 3), 3: ("Gluten Free", 4), 2: ("Vegano", 5),
}

_MINUS = {"de", "del", "la", "las", "el", "los", "y", "e", "o", "u",
          "con", "sin", "a", "al", "en", "para"}

# La base tiene los nombres en mayúscula sin tildes; se corrigen al mostrar.
_TILDES = {
    "Almacen": "Almacén", "Panificados": "Panificados", "Organico": "Orgánico",
    "Tinturas Madre": "Tinturas Madre", "Farmacia": "Farmacia",
    "Adaptogenos": "Adaptógenos", "Libreria": "Librería", "Limon": "Limón",
    "Articulos": "Artículos", "Condimentos": "Condimentos",
}


def titulo(txt: str) -> str:
    """'VERDURAS DE HOJA' -> 'Verduras de hoja'   ·   'SIN T.A.C.C.' -> 'Sin T.A.C.C.'"""
    txt = (txt or "").strip()
    if not txt:
        return ""
    palabras = []
    for i, w in enumerate(re.split(r"(\s+)", txt)):
        if not w.strip():
            palabras.append(w)
            continue
        low = w.lower().strip(".")
        if i > 0 and low in _MINUS:
            palabras.append(low)
        elif ("." in w) or w.upper() in {"TACC", "DNI", "XL", "XXL", "S/", "C/"}:
            palabras.append(w)
        else:
            cap = w[:1].upper() + w[1:].lower()
            palabras.append(_TILDES.get(cap, cap))
    return "".join(palabras)


@dataclass(frozen=True)
class Etiqueta:
    id: int
    nombre: str

    @property
    def archivo(self) -> str:
        return f"{self.id}.png"


@dataclass(frozen=True)
class Producto:
    id: int
    codigo: str
    nombre: str
    detalle: str
    precio: Decimal
    tasa_iva: float
    unidad_id: int
    categoria_id: int
    categoria: str
    rubro_id: int
    rubro: str
    destacado: bool
    stock: float
    etiquetas: tuple = ()
    # Articulo con plantilla de composicion (bolson/combo, tabla
    # combo_componentes del ERP): se arma en el momento de la venta, asi que
    # NO tiene stock propio y nunca avisa "pocas unidades"/"agotado": esta
    # disponible o no (Activo / noweb), nada mas (Adriana, 2026-10-04).
    es_combo: bool = False
    otros_datos: str = ""   # mprimas.OtrosDatos (ej. productor/origen), se muestra en la tarjeta y la ficha

    @property
    def unidad(self) -> str:
        return UNIDADES.get(self.unidad_id, "UN")

    @property
    def fraccionable(self) -> bool:
        return self.unidad in ("KG", "LT")

    @property
    def agotado(self) -> bool:
        """Sin stock (0 o negativo). Para Granja el producto sigue
        mostrándose igual (no se saca del catálogo) pero hay que avisarlo
        mejor que con "pocas unidades". Verduras/Frutas nunca avisan: ahí el
        stock en 0 es la normalidad de todos los días (RUBROS_SIN_AVISO_STOCK)."""
        if self.es_combo or self.rubro_id in RUBROS_SIN_AVISO_STOCK:
            return False
        return self.stock <= 0

    @property
    def poco_stock(self) -> bool:
        if self.es_combo or self.rubro_id in RUBROS_SIN_AVISO_STOCK:
            return False
        return not self.agotado and self.stock < STOCK_ALERTA

    @property
    def sugerencia_obs(self) -> str:
        """Placeholder para la observación del producto. En verduras/frutas por
        kg conviene sugerir la cantidad de unidades (además de la maduración)."""
        if self.unidad == "KG" and self.rubro_id in (1, 2):   # 1 Verduras, 2 Frutas
            return "Ej: quiero 4 unidades, bien maduras…"
        return "Bien maduro, sin bolsa…"


_SELECT = """
SELECT  m.id                     AS id,
        TRIM(m.Codigo)           AS codigo,
        m.Descripcion            AS nombre,
        COALESCE(m.detalle, '')  AS detalle,
        COALESCE(m.OtrosDatos, '') AS otros_datos,
        m.Precio1                AS precio,
        COALESCE(m.tasaIva, 21)  AS tasa_iva,
        COALESCE(m.Unidad, 90000001) AS unidad_id,
        COALESCE(m.categoria, 0) AS categoria_id,
        COALESCE(c.Descripcion, 'Varios') AS categoria,
        COALESCE(rub.Codigo, 16) AS rubro_id,
        COALESCE(rub.Descripcion, 'Varios') AS rubro,
        (m.destacado = 1)        AS destacado,
        COALESCE(s.Stock, 0)     AS stock
FROM        mprimas    m
LEFT JOIN   categorias c   ON c.CodigoUnificado = m.categoria
LEFT JOIN   parametros rub ON rub.Parametro = 33 AND rub.Codigo = c.Id_rubro
LEFT JOIN   StockDepo  s   ON s.Codigo = m.Codigo AND s.deposito = 50000004
WHERE   m.noweb = 0 AND m.Activo = 'SI'
"""


def _fila_a_producto(r) -> Producto:
    return Producto(
        id=int(r.id),
        codigo=str(r.codigo or "").strip(),
        nombre=(r.nombre or "").strip(),
        detalle=(r.detalle or "").strip(),
        otros_datos=(r.otros_datos or "").strip(),
        precio=Decimal(str(r.precio or 0)),
        tasa_iva=float(r.tasa_iva or 21),
        unidad_id=int(r.unidad_id or 90000001),
        categoria_id=int(r.categoria_id or 0),
        categoria=titulo(r.categoria),
        rubro_id=int(r.rubro_id or 16),
        rubro=titulo(r.rubro),
        destacado=bool(r.destacado),
        stock=float(r.stock or 0),
    )


def _etiquetas_de(ids: list[int]) -> dict[int, tuple]:
    if not ids:
        return {}
    q = text("""
        SELECT ep.id_producto AS pid, ep.id_etiqueta AS eid
        FROM etiquetas_producto ep
        WHERE ep.activo = 1 AND ep.id_producto IN :ids
    """).bindparams(bindparam("ids", expanding=True))
    acc: dict[int, list] = {}
    with engine_erp.connect() as cx:
        for row in cx.execute(q, {"ids": ids}):
            info = ETIQUETAS.get(int(row.eid))
            if info:
                acc.setdefault(int(row.pid), []).append(Etiqueta(int(row.eid), info[0]))
    return {pid: tuple(sorted(v, key=lambda e: ETIQUETAS[e.id][1])) for pid, v in acc.items()}


def _con_etiquetas(prods: list[Producto]) -> list[Producto]:
    etq = _etiquetas_de([p.id for p in prods])
    return [replace(p, etiquetas=etq.get(p.id, ())) for p in prods]


def _filtrar_por_stock(prods: list[Producto]) -> list[Producto]:
    """Aplica RUBROS_SIN_CONTROL_STOCK: fuera de verduras/frutas/granja, si no
    queda stock disponible (contando lo reservado por pedidos web sin bajar al
    sistema) el producto se saca de la lista. El stock que queda en el Producto
    ya viene descontado, para que "pocas unidades" también sea preciso."""
    from . import pedidos  # import diferido: pedidos no depende de catalogo

    reservado = pedidos.stock_reservado()
    salida = []
    for p in prods:
        if p.es_combo or p.rubro_id in RUBROS_SIN_CONTROL_STOCK:
            if not p.es_combo and p.rubro_id == RUBRO_GRANJA:
                # Granja no se oculta, pero el cartel Agotado/Pocas unidades tiene que contar lo ya pedido por la web
                p = replace(p, stock=p.stock - float(reservado.get(p.id, 0)))
            salida.append(p)
            continue
        disponible = p.stock - float(reservado.get(p.id, 0))
        if disponible > 0:
            salida.append(replace(p, stock=disponible))
    return salida


def _codigos_combo() -> set:
    """Codigos de los articulos que tienen plantilla de composicion
    (combo_componentes, la arma/mantiene el proyecto `stock`). Si la tabla no
    existe o falla la consulta, la tienda sigue como antes (ningun combo)."""
    try:
        with engine_erp.connect() as cx:
            return {str(r[0]).strip() for r in cx.execute(text("SELECT DISTINCT codigo_combo FROM combo_componentes"))}
    except Exception:
        return set()


def _origenes_stock() -> tuple[set, dict]:
    """(codigos con receta, {codigo del corte: (codigo base, factor)}) de la tabla `articulo_origen`
    (la arma `stock`, ficha del articulo -> Receta / origen del stock). Si la tabla no existe o falla,
    la tienda sigue como antes."""
    try:
        with engine_erp.connect() as cx:
            filas = cx.execute(text("SELECT codigo, modo, codigo_base, factor FROM articulo_origen")).fetchall()
    except Exception:
        return set(), {}
    recetas, vinculos = set(), {}
    for r in filas:
        cod = str(r[0]).strip()
        if r[1] == "receta":
            recetas.add(cod)
        elif r[1] == "vinculo" and r[2] and float(r[3] or 0) > 0:
            vinculos[cod] = (str(r[2]).strip(), float(r[3]))
    return recetas, vinculos


def _marcar_origen_stock(prods: list[Producto]) -> list[Producto]:
    """Articulos sin stock propio (2026-10-20):
    - combo (plantilla) y receta ("se elabora al momento"): nunca "agotado" ni se ocultan por falta de stock
      (es_combo=True): estan disponibles o no (Activo / noweb);
    - vinculado ("usa el stock de"): su stock es el del articulo base en Central dividido el factor, asi solo
      figura agotado cuando se termina el base (y se oculta como cualquier articulo si su rubro lo controla)."""
    # Los codigos conviven en mayuscula y minuscula (ROM0029 / rom0029): todo se compara en minuscula.
    combos = {c.lower() for c in _codigos_combo()}
    recetas, vinculos = _origenes_stock()
    recetas = {c.lower() for c in recetas}
    vinculos = {c.lower(): v for c, v in vinculos.items()}
    base_stock: dict[str, float] = {}
    if vinculos:
        bases = sorted({b for b, _ in vinculos.values()})
        q = text("SELECT TRIM(Codigo), Stock FROM StockDepo WHERE deposito = :d AND Codigo IN :c").bindparams(
            bindparam("c", expanding=True))
        try:
            with engine_erp.connect() as cx:
                base_stock = {str(r[0]).strip().lower(): float(r[1] or 0)
                              for r in cx.execute(q, {"d": DEPOSITO_CENTRAL, "c": bases})}
        except Exception:
            base_stock = {}
    salida = []
    for p in prods:
        cod = p.codigo.lower()
        if cod in combos or cod in recetas:
            p = replace(p, es_combo=True)
        elif cod in vinculos:
            base, factor = vinculos[cod]
            p = replace(p, stock=round(base_stock.get(base.lower(), 0.0) / factor, 3))
        salida.append(p)
    return salida


def _todos_los_productos() -> list[Producto]:
    """Todos los productos vendibles en web + etiquetas. Consulta pesada -> se cachea."""
    sql = _SELECT + " ORDER BY m.destacado DESC, m.Descripcion"
    with engine_erp.connect() as cx:
        prods = [_fila_a_producto(r) for r in cx.execute(text(sql))]
    prods = _marcar_origen_stock(prods)
    return _filtrar_por_stock(_con_etiquetas(prods))


def _sin_tildes(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", (s or "").lower())
                   if unicodedata.category(c) != "Mn")


def _raiz(palabra: str) -> str:
    """Raíz tosca de una palabra en español: saca plural (s/es) y género/
    terminación (a/o) para que morrón/morrones y rojo/roja/rojos coincidan."""
    if len(palabra) > 4 and palabra.endswith("es"):
        palabra = palabra[:-2]
    elif len(palabra) > 3 and palabra.endswith("s"):
        palabra = palabra[:-1]
    if len(palabra) > 3 and palabra[-1] in "aoe":
        palabra = palabra[:-1]
    return palabra


def _raices(texto: str) -> list[str]:
    return [_raiz(w) for w in re.findall(r"[a-z0-9ñ]+", _sin_tildes(texto))]


def coincide_busqueda(busqueda: str, nombre: str, detalle: str = "") -> bool:
    """Búsqueda tolerante: ignora mayúsculas, tildes, plural/singular y género,
    y cada palabra buscada tiene que aparecer (como comienzo de palabra) en el
    nombre o el detalle, en cualquier orden ("rojo morrones" encuentra
    "Morrón rojo")."""
    pedidas = _raices(busqueda)
    if not pedidas:
        return False
    palabras = _raices(f"{nombre} {detalle}")
    return all(any(w.startswith(p) for w in palabras) for p in pedidas)


def listar(categoria_id: Optional[int] = None, rubro_id: Optional[int] = None,
           busqueda: Optional[str] = None, solo_destacados: bool = False,
           limite: Optional[int] = None, con_etiquetas: bool = True) -> list[Producto]:
    """Filtra sobre el catálogo completo cacheado (3 min). Evita ir a la base en cada request."""
    res = _cacheado("catalogo_todos", 180, _todos_los_productos)
    if categoria_id:
        res = [p for p in res if p.categoria_id == categoria_id]
    if rubro_id:
        res = [p for p in res if p.rubro_id == rubro_id]
    if busqueda:
        res = [p for p in res if coincide_busqueda(busqueda, p.nombre, p.detalle)]
    if solo_destacados:
        res = [p for p in res if p.destacado]
    return res[:limite] if limite else list(res)


def agotados_que_coinciden(busqueda: str, limite: int = 6) -> list[str]:
    """Nombres de productos que existen (activos, habilitados para la web) y
    coinciden con la búsqueda pero no se listan porque no tienen stock — para
    decir "Agotado hoy" en vez de "No encontramos productos"."""
    q = (busqueda or "").strip().lower()
    if len(q) < 3:
        return []
    visibles = {p.id for p in _cacheado("catalogo_todos", 180, _todos_los_productos)}
    try:
        with engine_erp.connect() as cx:
            filas = cx.execute(text(_SELECT + " ORDER BY m.Descripcion"))
            return [str(r.nombre).strip() for r in filas
                    if int(r.id) not in visibles
                    and coincide_busqueda(q, str(r.nombre), str(getattr(r, "detalle", "") or ""))][:limite]
    except Exception:
        return []


_COLS_BUSQUEDA_OK = False


def registrar_busqueda_sin_resultado(busqueda: str, hay_agotados: bool, cliente=None) -> None:
    """Guarda el término buscado sin resultado (para ver qué piden y no
    tenemos), con el cliente si estaba logueado (users.id, nombre, teléfono y
    cliente_codigo del ERP si ya está vinculado). Nunca rompe la búsqueda si
    falla la base."""
    global _COLS_BUSQUEDA_OK
    from sqlalchemy import text as _t
    from .db import engine_tienda
    try:
        with engine_tienda.begin() as cx:
            cx.execute(_t("""CREATE TABLE IF NOT EXISTS busquedas_sin_resultado (
                id BIGINT PRIMARY KEY AUTO_INCREMENT, termino VARCHAR(191) NOT NULL,
                agotado TINYINT NOT NULL DEFAULT 0, creado_en DATETIME NOT NULL,
                INDEX (termino))"""))
        if not _COLS_BUSQUEDA_OK:
            # columnas agregadas 2026-10-05 sobre la tabla ya existente
            for col, ddl in (("user_id", "INT NULL"), ("cliente_codigo", "INT NULL"),
                             ("nombre", "VARCHAR(191) NULL"), ("telefono", "BIGINT NULL")):
                try:
                    with engine_tienda.begin() as cx:
                        cx.execute(_t(f"ALTER TABLE busquedas_sin_resultado ADD COLUMN {col} {ddl}"))
                except Exception:
                    pass  # ya existe
            _COLS_BUSQUEDA_OK = True
        with engine_tienda.begin() as cx:
            cx.execute(_t("""INSERT INTO busquedas_sin_resultado
                (termino, agotado, creado_en, user_id, cliente_codigo, nombre, telefono)
                VALUES (:t, :a, NOW(), :u, :cc, :n, :tel)"""),
                {"t": busqueda.strip().lower()[:191], "a": 1 if hay_agotados else 0,
                 "u": cliente.id if cliente else None,
                 "cc": cliente.cliente_codigo if cliente else None,
                 "n": cliente.nombre_completo[:191] if cliente else None,
                 "tel": cliente.telefono or None if cliente else None})
    except Exception:
        pass


def obtener(producto_id: int) -> Optional[Producto]:
    with engine_erp.connect() as cx:
        r = cx.execute(text(_SELECT + " AND m.id = :id"), {"id": producto_id}).first()
    if not r:
        return None
    p = _con_etiquetas(_marcar_origen_stock([_fila_a_producto(r)]))[0]
    filtrado = _filtrar_por_stock([p])
    return filtrado[0] if filtrado else None


def obtener_con_disponible(producto_id: int) -> Optional[Producto]:
    """Como `obtener`, pero NO lo oculta si ya no queda stock: devuelve el producto con `stock` = lo que queda libre
    (puede ser 0 o negativo). Sirve para saber cuanto falta cuando alguien pide mas de lo que hay."""
    from . import pedidos  # import diferido

    with engine_erp.connect() as cx:
        r = cx.execute(text(_SELECT + " AND m.id = :id"), {"id": producto_id}).first()
    if not r:
        return None
    p = _con_etiquetas(_marcar_origen_stock([_fila_a_producto(r)]))[0]
    if p.es_combo or p.rubro_id in RUBROS_SIN_CONTROL_STOCK:
        return p
    return replace(p, stock=p.stock - float(pedidos.stock_reservado().get(p.id, 0)))


def obtener_varios(ids: list[int]) -> dict[int, Producto]:
    ids = [int(i) for i in ids]
    if not ids:
        return {}
    q = text(_SELECT + " AND m.id IN :ids").bindparams(bindparam("ids", expanding=True))
    with engine_erp.connect() as cx:
        prods = [_fila_a_producto(r) for r in cx.execute(q, {"ids": ids})]
    return {p.id: p for p in _filtrar_por_stock(_con_etiquetas(_marcar_origen_stock(prods)))}


def nombres_por_id(ids: list[int]) -> dict[int, str]:
    """Nombre de productos por id, SIN filtrar por stock ni por Activo/noweb.
    Solo para armar mensajes ("se quitó X de tu pedido") cuando un producto
    ya no está disponible; no usar para mostrar/vender."""
    ids = [int(i) for i in ids]
    if not ids:
        return {}
    q = text("SELECT m.id AS id, m.Descripcion AS nombre FROM mprimas m WHERE m.id IN :ids") \
        .bindparams(bindparam("ids", expanding=True))
    with engine_erp.connect() as cx:
        return {int(r.id): (r.nombre or "").strip() for r in cx.execute(q, {"ids": ids})}


def categorias() -> list[dict]:
    """Categorías planas con al menos un producto web (compatibilidad)."""
    sql = """
        SELECT c.CodigoUnificado AS id, c.Descripcion AS nombre, COUNT(*) AS n
        FROM mprimas m JOIN categorias c ON c.CodigoUnificado = m.categoria
        WHERE m.noweb = 0 AND m.Activo = 'SI'
        GROUP BY c.CodigoUnificado, c.Descripcion
        ORDER BY c.Descripcion
    """
    with engine_erp.connect() as cx:
        return [dict(id=int(r.id), nombre=titulo(r.nombre), n=int(r.n))
                for r in cx.execute(text(sql))]


def destacados(limite: int = 12) -> list["Producto"]:
    """Productos destacados para la home. Cacheado 5 min."""
    return _cacheado(f"destacados:{limite}", 300,
                     lambda: listar(solo_destacados=True, limite=limite))


def rubros() -> list[dict]:
    """Rubros (nivel 1) con sus categorías (nivel 2). Cacheado 5 min (se llama en cada página)."""
    return _cacheado("rubros", 300, _rubros)


def _rubros() -> list[dict]:
    """Rubros/categorías con sus conteos, calculados sobre el catálogo YA
    filtrado por stock (`_todos_los_productos`) para que los números del menú
    coincidan con lo que realmente se puede ver/comprar."""
    sql_rub = "SELECT Codigo AS id, Descripcion AS nombre FROM parametros WHERE Parametro = 33"
    with engine_erp.connect() as cx:
        nombres = {int(r.id): titulo(r.nombre) for r in cx.execute(text(sql_rub))}
    porrub: dict[int, dict] = {}
    for p in _cacheado("catalogo_todos", 180, _todos_los_productos):
        d = porrub.setdefault(p.rubro_id, {"id": p.rubro_id,
                                           "nombre": nombres.get(p.rubro_id, p.rubro),
                                           "n": 0, "categorias": {}})
        d["n"] += 1
        c = d["categorias"].setdefault(p.categoria_id, {"id": p.categoria_id,
                                                         "nombre": p.categoria, "n": 0})
        c["n"] += 1
    orden = {rid: i for i, rid in enumerate(ORDEN_RUBROS)}
    salida = sorted(porrub.values(), key=lambda d: orden.get(d["id"], 99))
    for d in salida:
        d["categorias"] = sorted(d["categorias"].values(), key=lambda c: c["nombre"])
    return salida


def rubro_nombre(rubro_id: int) -> Optional[str]:
    for r in rubros():
        if r["id"] == rubro_id:
            return r["nombre"]
    return None


# --------------------------------------------------------------------------- admin

def set_destacado(producto_id: int, valor: bool) -> None:
    """Marca/desmarca un producto como destacado en el ERP. Invalida los
    cachés del catálogo para que se vea al toque en la tienda y en el admin."""
    with engine_erp.begin() as cx:
        cx.execute(text("UPDATE mprimas SET destacado = :v WHERE id = :id"),
                   {"v": 1 if valor else 0, "id": producto_id})
    _cache.clear()
