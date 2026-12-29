"""Tienda MasOrgánicos — aplicación web (FastAPI + Jinja2 + HTMX).

Arranque local:   uvicorn app.main:app --reload
"""
from __future__ import annotations

import logging
import re
import secrets
import time
import traceback
import urllib.parse
from decimal import Decimal
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from . import carrito as carrito_mod
from . import accesos, atribucion, catalogo, checkout_sin_terminar, envio_primera, clientes, contenido, cookies_conteo, descuentos, encuesta, fotos, meta_capi, navegacion, pedidos, primera_compra, reservas, rutas_admin, sitio, zonas
from .config import get_settings
from .formato import cantidad as fmt_cantidad
from .formato import linkify, pesos

BASE_DIR = Path(__file__).resolve().parent
S = get_settings()

# Versión de los assets: cambia cuando cambian css/js -> rompe el caché del navegador.
def _asset_ver() -> str:
    try:
        mt = max((BASE_DIR / "static" / p).stat().st_mtime
                 for p in ("css/estilo.css", "css/landing.css", "js/tienda.js", "js/verificador-zona.js", "js/seguimiento-meta.js", "js/consentimiento.js"))
        return str(int(mt))
    except OSError:
        return "1"

ASSET_VER = _asset_ver()

app = FastAPI(title="Tienda MasOrgánicos")
# La tienda no guarda datos sensibles ni de pago (solo lo que el cliente ya
# nos dio: nombre, teléfono, dirección) — no tiene sentido hacerlo re-loguear
# seguido. Sesión larga (2 años) para minimizar la fricción de un cliente que
# repite compra; a efectos prácticos, mientras no borre las cookies del
# navegador, no vuelve a ver el login (2026-09-26, pedido de Adriana).
app.add_middleware(SessionMiddleware, secret_key=S.secret_key, max_age=60 * 60 * 24 * 365 * 2)


_HOST_TIENDA = "tienda.masorganicos.com.ar"
_HOSTS_LANDING = {"masorganicos.com.ar", "www.masorganicos.com.ar"}
_RUTAS_TIENDA = ("/catalogo", "/producto", "/carrito", "/checkout", "/cuenta", "/envios", "/faq")


@app.middleware("http")
async def forzar_https(request: Request, call_next):
    """El catálogo se veía tanto por http:// como por https:// (Clarity,
    sept. 2026: 22 sesiones en http vs 70 en https para la misma URL) — al no
    compartirse cookies entre los dos, se rompía el carrito/sesión y el
    tracking de Meta para una parte del tráfico. No hay .htaccess versionado
    acá (Passenger/cPanel), así que el redirect se fuerza en la app."""
    if S.entorno == "production":
        host = (request.headers.get("host") or "").split(":")[0].lower()
        destino = request.url
        if request.url.scheme == "http":
            destino = destino.replace(scheme="https")
        # www.tienda.* -> tienda.* (Clarity, oct. 2026: sesiones repartidas entre
        # hosts con y sin www; cada host tiene su propia cookie de sesión/carrito).
        if host.startswith("www.tienda."):
            destino = destino.replace(netloc=destino.netloc[4:])
        # La landing (masorganicos.com.ar) comparte código con la tienda, pero las
        # rutas de compra tienen que vivir en un solo host: si no, el carrito se
        # parte en dos cookies. Un solo salto (http y/o www incluidos), con ruta
        # y query intactos (utm_*, fbclid).
        # Excepción: los datos (.json/.geojson) que la landing pide por fetch (mapa de zonas):
        # un redirect a otro host los bloquea por CORS y el mapa queda sin zonas (2026-11-02).
        if (host in _HOSTS_LANDING and request.method in ("GET", "HEAD")
                and request.url.path.startswith(_RUTAS_TIENDA)
                and not request.url.path.endswith((".json", ".geojson"))):
            destino = destino.replace(scheme="https", netloc=_HOST_TIENDA)
        if str(destino) != str(request.url):
            return RedirectResponse(str(destino), status_code=301)
    return await call_next(request)

# --------------------------------------------------------------------------- errores
# Log de errores 500 a un archivo dentro de la app (se puede bajar por FTP/File
# Manager). Antes, un error sin manejar tiraba la página en blanco de Passenger
# ("Internal Server Error") sin dejar rastro ni avisarle nada a la persona.
_LOG_DIR = BASE_DIR / "logs"
try:
    _LOG_DIR.mkdir(exist_ok=True)
    _error_handler = logging.FileHandler(_LOG_DIR / "errores.log", encoding="utf-8")
    _error_handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    logger_errores = logging.getLogger("tienda.errores")
    logger_errores.setLevel(logging.ERROR)
    logger_errores.addHandler(_error_handler)
except OSError:
    logger_errores = logging.getLogger("tienda.errores")  # sin archivo (ej. sin permiso): al menos no explota

_PAGINA_ERROR_500 = """<!doctype html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Uy, algo falló — Más Orgánicos</title>
<style>
body{{font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;background:#f4f6f0;
  color:#232620;margin:0;padding:2rem 1rem;line-height:1.55}}
.caja{{max-width:480px;margin:2rem auto;background:#fff;border:1px solid #e3e5dd;
  border-radius:14px;padding:1.8rem 1.6rem;text-align:center}}
h1{{font-size:1.3rem;color:#1f5423;margin:0 0 .6rem}}
p{{margin:.5rem 0}}
.wa{{display:inline-block;margin-top:1rem;background:#25d366;color:#fff;text-decoration:none;
  padding:.8rem 1.4rem;border-radius:999px;font-weight:600}}
.chico{{font-size:.82rem;color:#5d6158;margin-top:1.2rem}}
</style></head><body>
<div class="caja">
  <h1>Uy, algo falló de nuestro lado 😕</h1>
  <p>Tu pedido <b>no se guardó</b> y no se cobró nada.</p>
  <p>Hacé clic para enviarlo por WhatsApp y lo cerramos así, sin vueltas.</p>
  <a class="wa" href="{wa_url}" rel="noopener">Enviar</a>
  <p class="chico">Código para contarnos: {codigo}</p>
</div>
</body></html>"""


def _mensaje_whatsapp_error(request: Request, codigo: str) -> str:
    """Arma el texto del WhatsApp con lo que la persona tenía en el carrito,
    para que un error en el momento de cerrar el pedido no se lleve la venta:
    no tiene que volver a escribir todo de cero. Si algo falla acá (justo lo
    que rompió puede ser la base), se cae a un mensaje genérico sin trabar
    la pantalla de error."""
    mensaje = "Hola! Estaba haciendo un pedido y la página me tiró un error."
    try:
        car = carrito_mod.resolver(request.session)
        if car.lineas:
            items = "\n".join(
                f"- {fmt_cantidad(l.cantidad)} {l.producto.unidad} {l.producto.nombre}"
                + (f' ("{l.observacion}")' if l.observacion else "")
                for l in car.lineas
            )
            mensaje += f"\n\nEsto es lo que tenía en el carrito:\n{items}"
    except Exception:
        pass
    mensaje += f"\n\nCódigo para contarnos: {codigo}"
    mensaje += "\n\n¿Me ayudan a cerrarlo?"
    return mensaje


@app.exception_handler(Exception)
async def _error_500(request: Request, exc: Exception) -> HTMLResponse:
    codigo = f"{int(time.time())}"
    logger_errores.error(
        "500 en %s %s (código %s)\n%s",
        request.method, request.url.path, codigo, traceback.format_exc(),
    )
    mensaje = _mensaje_whatsapp_error(request, codigo)
    wa_url = "https://wa.me/5491155046740?text=" + urllib.parse.quote(mensaje)
    # Página mínima y autónoma (sin templates ni consultas a la base): si lo que
    # rompió fue justamente la base de datos, esta pantalla igual tiene que andar.
    return HTMLResponse(_PAGINA_ERROR_500.format(codigo=codigo, wa_url=wa_url), status_code=500)


@app.middleware("http")
async def _cache_headers(request: Request, call_next):
    resp = await call_next(request)
    p = request.url.path
    es_estatico = p.startswith("/static/") or p.startswith("/img/")
    if es_estatico and resp.status_code == 200:
        # las URLs de estáticos llevan ?v=... -> se pueden cachear fuerte.
        # OJO: solo en 200; un 404 cacheado 1 semana deja una imagen rota
        # aunque después se suba el archivo.
        resp.headers["Cache-Control"] = "public, max-age=604800"
    elif not es_estatico:
        # el HTML es dinámico y por-sesión: que ningún proxy lo cachee
        resp.headers["Cache-Control"] = "no-store, must-revalidate"
    return resp
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
app.include_router(rutas_admin.router)

# Fotos: en local desde _migracion/fotos ; en prod IMG_BASE_URL es una URL absoluta.
_fotos_local = BASE_DIR.parent / "_migracion" / "fotos"
if S.img_base_url.startswith("/") and _fotos_local.exists():
    app.mount("/img", StaticFiles(directory=_fotos_local), name="img")

templates = Jinja2Templates(directory=BASE_DIR / "templates")
templates.env.globals["pesos"] = pesos
templates.env.globals["fmt_cantidad"] = fmt_cantidad
templates.env.filters["obs_cliente"] = catalogo.sin_marca_reserva     # la marca «RESERVA (...)» es interna (comanda): el cliente no la ve
templates.env.globals["es_reserva"] = catalogo.es_reserva
templates.env.filters["linkify"] = linkify
templates.env.globals["IMG_BASE"] = S.img_base_url
templates.env.globals["V"] = ASSET_VER
def _img_producto(codigo):
    if not codigo:
        return "/static/img/sinfoto.svg"
    v = fotos.version(codigo)
    return f"{S.img_base_url}/producto/{codigo}.jpg" + (f"?v={v}" if v else "")


templates.env.globals["img_producto"] = _img_producto
templates.env.globals["img_etiqueta"] = (
    lambda archivo: f"{S.img_base_url}/etiquetas/{archivo}"
)
templates.env.globals["WHATSAPP"] = "5491155046740"
# WhatsApp del sitio institucional (masorganicos.com.ar: landing, nosotros, blog, pie y botón flotante); la tienda sigue con WHATSAPP
templates.env.globals["WHATSAPP_SITIO"] = "5491164399974"


def _zona_del_cliente(cli):
    """Zona de la dirección guardada del cliente logueado (para mostrarle su
    costo de envío sin pedirle nada). None si no hay dirección con zona."""
    if not cli:
        return None
    try:
        for d in clientes.direcciones(cli.id):
            z = zonas.zona(int(d.get("id_zona") or 0))
            if z:
                return z
    except Exception:
        pass
    return None


templates.env.globals["zona_cliente"] = _zona_del_cliente
# Enlaces entre el sitio institucional y la tienda. Vacío = mismo origen (local).
# En producción se setean por .env: URL_WEB=https://masorganicos.com.ar y
# URL_TIENDA=https://tienda.masorganicos.com.ar
templates.env.globals["URL_WEB"] = S.url_web
templates.env.globals["URL_TIENDA"] = S.url_tienda_publica


def _cliente_actual(request: Request):
    cid = request.session.get("cliente_id")
    return clientes.obtener(cid) if cid else None


def _cliente_para_reservas(request: Request):
    """Cliente cuyas reservas se suman al carrito: el de la sesion o, si todavia no inicio sesion, el que se identifico
    por celular en el checkout."""
    c = _cliente_actual(request)
    if c:
        return c
    cid = request.session.get("checkout_cliente_id")
    return clientes.obtener(cid) if cid else None


def _sync_reservas(request: Request, cli=None) -> list:
    """Suma al carrito, bloqueado, lo que el cliente ya tiene reservado (2026-11-06). Nunca rompe la pagina: si algo falla se
    sigue con el carrito como estaba. Devuelve los nombres de lo que se agrego o cambio."""
    try:
        cli = cli or _cliente_para_reservas(request)
        res = reservas.abiertas_sin_pedido(cli.cliente_codigo, cli.telefono) if cli else {}
        ids = carrito_mod.sincronizar_reservas(request.session, res)
        return list(catalogo.nombres_por_id(ids).values()) if ids else []
    except Exception:
        logger_errores.exception("No se pudieron sumar las reservas al carrito")
        return []


def _habituales(cli, limite: int, excluir=()) -> list:
    """Productos que el cliente suele comprar, listos para <_card.html>.
    Cacheado por cliente (se refresca a los ~3 min o al reiniciar la app)."""
    if not cli:
        return []
    from .catalogo import _cacheado

    def _resolver():
        ids = pedidos.habituales(cli.id, 24)
        d = catalogo.obtener_varios(ids)
        return [d[i] for i in ids if i in d]

    base = _cacheado(f"habituales:{cli.id}", 180, _resolver)
    excluir = set(excluir)
    return [p for p in base if p.id not in excluir][:limite]


def _sugeridos_carrito(cli, en_carrito: set[int], limite: int = 6) -> list:
    """Sugerencias para el carrito, en orden de prioridad:
    1. Habituales del cliente (si está identificado).
    2. Cross-sell: lo que más veces se compró junto a lo que ya tiene en el
       carrito, mirando todo el historial de pedidos (sirve también para un
       visitante nuevo, sin cuenta).
    3. Destacados genéricos, solo para completar si faltan.
    Nunca repite un producto que ya está en el carrito ni entre sí."""
    sug = _habituales(cli, limite, excluir=en_carrito)
    vistos = en_carrito | {p.id for p in sug}
    if len(sug) < limite and en_carrito:
        from .catalogo import _cacheado

        def _resolver(pid: int):
            return pedidos.comprados_junto_a([pid], 12)

        # cacheado por producto individual (no por combinación de carrito):
        # así el cache no crece sin límite con cada carrito distinto, y se
        # reaprovecha entre carritos que comparten productos.
        ids_cruzados: list[int] = []
        for pid in en_carrito:
            for otro in _cacheado(f"cross:{pid}", 180, lambda pid=pid: _resolver(pid)):
                if otro not in ids_cruzados:
                    ids_cruzados.append(otro)
        d = catalogo.obtener_varios(ids_cruzados)
        cruzados = [d[i] for i in ids_cruzados if i in d]
        sug += [p for p in cruzados if p.id not in vistos][:limite - len(sug)]
        vistos |= {p.id for p in sug}
    if len(sug) < limite:
        sug += [p for p in catalogo.destacados(12) if p.id not in vistos][:limite - len(sug)]
    return sug[:limite]


def _recientes(request: Request, excluir: int | None = None, limite: int = 8) -> list:
    """Productos que este visitante (anónimo o logueado) miró hace poco,
    listos para <_card.html>. No requiere login: se identifica por la cookie
    de sesión (visitante_id), igual que el carrito."""
    vid = navegacion.visitante_id(request.session)
    ids = navegacion.recientes_ids(vid, excluir=excluir, limite=limite * 2)
    d = catalogo.obtener_varios(ids)
    return [d[i] for i in ids if i in d][:limite]


def ctx(request: Request, **extra):
    car = carrito_mod.resolver(request.session)
    cli_actual = _cliente_actual(request)
    pendiente = None
    if cli_actual and not request.url.path.startswith(("/checkout", "/carrito", "/cuenta/pedido", "/static", "/admin")):
        pendiente = pedidos.pendiente_resumen(cli_actual.id)       # aviso «tenés un pedido sin preparar» (2026-11-13)
    base = dict(
        rubros=catalogo.rubros(),
        carrito_n=car.cantidad_items,
        cliente=cli_actual,
        pedido_pendiente=pendiente,
        entorno=S.entorno,
        anuncio=contenido.anuncio(),
        meta_pixel=contenido.meta_pixel_id() if not meta_capi.es_host_local(request) else "",
        meta_pixel_2=contenido.meta_pixel_id_2() if not meta_capi.es_host_local(request) else "",
        clarity_id=contenido.clarity_id(),
        google_ads_id=contenido.google_ads_id() if not meta_capi.es_host_local(request) else "",
        google_ads_compra=contenido.google_ads_compra() if not meta_capi.es_host_local(request) else "",
    )
    base["oferta_envio"] = envio_primera.oferta(request, cli_actual)
    base.update(extra)
    return base


def render(request: Request, plantilla: str, **extra):
    contexto = ctx(request, **extra)
    atribucion.capturar(request)
    accesos.registrar(request, contexto.get("cliente"))
    if plantilla == "checkout.html":
        checkout_sin_terminar.registrar(request, extra.get("car"),
                                        contexto.get("cliente") or extra.get("cliente_checkout"), extra.get("error"))
    return templates.TemplateResponse(request, plantilla, contexto)


# --------------------------------------------------------------------------- pantalla de entrada
ENTRADA_HORAS = 24      # después de verla no se vuelve a desviar por este tiempo


def _a_la_entrada(request: Request):
    """Quien no inició sesión y entra a la tienda (inicio o catálogo) ve primero `/empeza` (2026-12-29).

    No se desvía a quien: tiene cuenta abierta, ya la vio hace poco, ya tiene algo en el carrito, viene navegando por la
    propia tienda (evita que quede atrapado si no guarda cookies) o pide algo puntual (búsqueda, categoría, rubro).
    """
    s = request.session
    if (request.method != "GET" or _cliente_actual(request) or s.get(carrito_mod.CLAVE)
            or time.time() - s.get("entrada_vista", 0) < ENTRADA_HORAS * 3600
            or any(k in request.query_params for k in ("q", "categoria", "rubro"))):
        return None
    origen = urllib.parse.urlparse(request.headers.get("referer") or "").hostname
    if origen and origen == request.url.hostname:
        return None
    return RedirectResponse("/empeza" + (f"?{request.url.query}" if request.url.query else ""), status_code=302)


# --------------------------------------------------------------------------- páginas

@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    # Landing y tienda comparten este mismo despliegue (dos dominios, un .env):
    # LANDING_HOME solo manda en el dominio de la landing; en tienda.* siempre
    # se ve la home de la tienda.
    host = (request.headers.get("host") or "").split(":")[0].lower()
    if S.landing_home and not host.startswith(("tienda.", "www.tienda.")):
        return render(request, "landing.html", pagina="landing",
                       zonas=zonas.zonas(),
                       productores=contenido.productores(),
                       testimonios=contenido.testimonios(),
                       home_cfg=contenido.home_config(),
                       popup=contenido.popup_home("landing"))
    desvio = _a_la_entrada(request)
    if desvio:
        return desvio
    return render(request, "home.html",
                  destacados=catalogo.destacados(12),
                  habituales=_habituales(_cliente_actual(request), 8),
                  recientes=_recientes(request, limite=8),
                  slides=contenido.carrusel_home(),
                  home_cfg=contenido.home_config(),
                  avisos=contenido.avisos(),
                  receta=contenido.receta_semana(),
                  popup=contenido.popup_home("tienda"))


@app.get("/catalogo", response_class=HTMLResponse)
def ver_catalogo(request: Request, categoria: Optional[int] = None,
                 rubro: Optional[int] = None, q: Optional[str] = None):
    desvio = _a_la_entrada(request)
    if desvio:
        return desvio
    productos = catalogo.listar(categoria_id=categoria, rubro_id=rubro, busqueda=q)
    rubros = catalogo.rubros()
    rubro_actual = next((r for r in rubros if r["id"] == rubro), None)
    cat_actual = None
    if categoria:
        for r in rubros:
            cat_actual = next((c for c in r["categorias"] if c["id"] == categoria), None)
            if cat_actual:
                rubro_actual = r
                break
    if cat_actual:
        titulo = cat_actual["nombre"]
    elif rubro_actual:
        titulo = rubro_actual["nombre"]
    elif q:
        titulo = f'“{q}”'
    else:
        titulo = "Todos los productos"
    agotados: list[str] = []
    if q and q.strip() and not productos:
        agotados = catalogo.agotados_que_coinciden(q)
        catalogo.registrar_busqueda_sin_resultado(q, len(agotados) > 0, _cliente_actual(request))
    return render(request, "catalogo.html", productos=productos, rubros=rubros,
                  rubro_actual=rubro_actual, categoria_actual=cat_actual,
                  busqueda=q or "", titulo=titulo, agotados=agotados)


@app.get("/producto/{producto_id}", response_class=HTMLResponse)
def ver_producto(request: Request, producto_id: int):
    p = catalogo.obtener(producto_id)
    if not p:
        return RedirectResponse("/catalogo", status_code=303)
    relacionados = [x for x in catalogo.listar(categoria_id=p.categoria_id, limite=8)
                    if x.id != p.id][:6]
    cli = _cliente_actual(request)
    try:
        navegacion.registrar_vista(navegacion.visitante_id(request.session), p.id,
                                    cliente_id=cli.id if cli else None)
    except Exception:
        logging.getLogger("tienda.errores").exception("No se pudo registrar la vista de %s", p.id)
    return render(request, "producto.html", p=p, relacionados=relacionados,
                  recientes=_recientes(request, excluir=p.id, limite=8))


@app.get("/faq", response_class=HTMLResponse)
def ver_faq(request: Request):
    return render(request, "faq.html", faq=contenido.faq())


@app.get("/privacidad", response_class=HTMLResponse)
def ver_privacidad(request: Request):
    return render(request, "privacidad.html")



# --------------------------------------------------------------------------- sitio + blog

@app.get("/nosotros", response_class=HTMLResponse)
def sitio_nosotros(request: Request):
    return render(request, "sitio_nosotros.html", pagina="nosotros",
                  productores=contenido.productores(),
                  home_cfg=contenido.home_config())


@app.get("/blog", response_class=HTMLResponse)
def sitio_blog(request: Request):
    return render(request, "blog_index.html", pagina="blog", posts=sitio.posts())


@app.get("/blog/{slug}", response_class=HTMLResponse)
def sitio_blog_post(request: Request, slug: str):
    nota = sitio.post(slug)
    if not nota:
        return RedirectResponse("/blog", status_code=303)
    otras = [n for n in sitio.posts() if n["slug"] != slug][:3]
    return render(request, "blog_post.html", pagina="blog", nota=nota, otras=otras)


@app.get("/envios", response_class=HTMLResponse)
def ver_envios(request: Request):
    return render(request, "envios.html", zonas=zonas.zonas(), sucursales=zonas.sucursales())


@app.get("/envios/zonas.geojson")
def envios_geojson():
    from fastapi.responses import JSONResponse
    return JSONResponse(zonas.poligonos_geojson(),
                        headers={"Cache-Control": "public, max-age=3600"})


@app.get("/envios/zonas.json")
def envios_zonas_json():
    """Precios por zona para el "¿Cuánto sale el envío?" de la ficha y el carrito."""
    from fastapi.responses import JSONResponse
    datos = {str(z.id): {"titulo": z.titulo, "precio": int(z.precio), "precio_dia": int(z.precio_dia),
                         "gratis": int(z.envio_gratis), "minimo": int(z.minimo_compra),
                         "mensaje": z.mensaje} for z in zonas.zonas()}
    return JSONResponse(datos, headers={"Cache-Control": "public, max-age=300"})


@app.get("/envios/barrios.json")
def envios_barrios():
    import json
    from fastapi.responses import JSONResponse
    ruta = BASE_DIR / "data" / "barrios.json"
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except OSError:
        datos = []
    return JSONResponse(datos, headers={"Cache-Control": "public, max-age=3600"})


# --------------------------------------------------------------------------- carrito

@app.post("/carrito/agregar")
def carrito_agregar(request: Request, producto_id: int = Form(...),
                    cantidad: str = Form("1"), observacion: str = Form("")):
    carrito_mod.agregar(request.session, producto_id, cantidad, observacion)
    _sync_reservas(request)
    if request.headers.get("HX-Request"):
        car = carrito_mod.resolver(request.session)
        n = car.cantidad_items
        partes = [
            f'<span id="carrito-badge" class="badge" aria-live="polite" '
            f'aria-label="{n} productos en el carrito" hx-swap-oob="true">{n}</span>',
            '<p class="toast-ok" role="status">Agregado al carrito</p>',
        ]
        # Si el elemento que disparó el agregado vive dentro de #carrito-cuerpo
        # (viene de "Sumá a tu pedido" en /carrito), ese id ya existe en la
        # página: mandamos el cuerpo del carrito actualizado por OOB en vez de
        # recargar todo. Si el id no existe (catálogo, home, ficha de
        # producto), htmx simplemente ignora este fragmento de más.
        en_carrito = {l.producto.id for l in car.lineas}
        sug = _sugeridos_carrito(_cliente_actual(request), en_carrito)
        extra = ctx(request, car=car, umbral_envio=_envio_gratis_info(request)["umbral"], envio_info=_envio_gratis_info(request), sugeridos=sug)
        partes.append(templates.get_template("_carrito_cuerpo_oob.html").render(extra))
        return HTMLResponse("".join(partes))
    return RedirectResponse("/catalogo", status_code=303)


@app.post("/reservar")
def reservar_producto(request: Request, producto_id: int = Form(...), cantidad: str = Form("1"),
                      observacion: str = Form("")):
    """«Reservar para mi proximo pedido» (2026-11-06): anota la reserva sin cerrar un pedido. Hace falta haber iniciado sesion."""
    def toast(html: str, evento: bool = False):
        marca = "" if evento else ' data-sin-evento="1"'
        return HTMLResponse(f'<p class="toast-ok" role="status"{marca}>{html}</p>')

    cli = _cliente_actual(request)
    if not cli:
        if request.headers.get("HX-Request"):
            return toast('Para reservar, <a href="/cuenta" style="color:#fff;text-decoration:underline">ingresá con tu celular</a>.')
        return RedirectResponse("/cuenta", status_code=303)
    p = catalogo.obtener_con_disponible(producto_id)
    if not p or not catalogo.es_reserva(p):
        return toast("Este producto no se reserva: agregalo al carrito.")
    cant = carrito_mod._norm_cant(cantidad)
    try:
        cod = (clientes.obtener(cli.id) or cli).cliente_codigo
        reservas.crear_suelta(producto_id=p.id, producto_nombre=p.nombre, cliente_codigo=cod,
                              nombre=cli.nombre_completo, telefono=cli.telefono, cantidad=cant, observaciones=observacion)
    except Exception:
        logger_errores.exception("No se pudo anotar la reserva suelta del producto %s", producto_id)
        return toast("No pudimos anotar la reserva. Escribinos por WhatsApp y la anotamos.")
    return toast("✓ Reserva tomada")


def _envio_gratis_info(request: Request) -> dict:
    """Desde cuanto el envio es sin cargo, para el aviso del carrito. Si la persona ya esta identificada y tiene una direccion con zona, el
    monto es el de SU zona; si no, el mas bajo de todas las zonas, y el aviso lo dice («desde», segun tu zona) en vez de prometer que le
    faltan tantos pesos. Antes siempre mostraba el mas bajo: a un cliente de una zona con minimo $150.000 le decia que con $100.000 era
    gratis y despues se le cobro el envio (2026-11-19)."""
    cli = _cliente_actual(request)
    if cli:
        try:
            for d in clientes.direcciones(cli.id):       # la principal primero
                if d.get("id_zona"):
                    z = zonas.zona(int(d["id_zona"]))
                    if z:
                        return {"umbral": z.envio_gratis, "zona": z.titulo, "exacto": True}
        except Exception:
            pass
    # Sin direccion guardada: la zona que la persona eligio en el carrito («¿En qué zona estás?»), si la eligio.
    try:
        zc = zonas.zona(int(request.session.get("zona_carrito") or 0))
    except (TypeError, ValueError):
        zc = None
    if zc:
        return {"umbral": zc.envio_gratis, "zona": zc.titulo, "exacto": True, "elegida": zc.id, "lista": [(z.id, z.titulo) for z in zonas.zonas()]}
    return {"umbral": zonas.umbral_envio_gratis(), "zona": "", "exacto": False, "lista": [(z.id, z.titulo) for z in zonas.zonas()]}


@app.get("/carrito", response_class=HTMLResponse)
def ver_carrito(request: Request):
    _sync_reservas(request)
    car, _, _ = carrito_mod.resolver_y_avisar(request.session)
    en_carrito = {l.producto.id for l in car.lineas}
    # sugerencias: habituales del cliente -> cross-sell por lo que hay en el
    # carrito -> destacados genéricos (ver _sugeridos_carrito).
    sug = _sugeridos_carrito(_cliente_actual(request), en_carrito)
    cli_ab = _cliente_actual(request)
    return render(request, "carrito.html", car=car,
                  umbral_envio=_envio_gratis_info(request)["umbral"], envio_info=_envio_gratis_info(request),
                  sugeridos=sug,
                  pedido_abierto=pedidos.pedido_abierto(cli_ab.id) if cli_ab and not car.vacio else None,
                  carrito_msg=request.session.pop("carrito_msg", None))


def _respuesta_carrito(request: Request):
    """Tras cambiar el carrito: si vino de HTMX devolvemos solo el cuerpo del
    carrito (+ badge) por OOB, sin recargar la página entera."""
    if not request.headers.get("HX-Request"):
        return RedirectResponse("/carrito", status_code=303)
    _sync_reservas(request)
    car = carrito_mod.resolver(request.session)
    if car.vacio:
        return HTMLResponse("", headers={"HX-Redirect": "/carrito"})
    n = car.cantidad_items
    en_carrito = {l.producto.id for l in car.lineas}
    sug = _sugeridos_carrito(_cliente_actual(request), en_carrito)
    extra = ctx(request, car=car, umbral_envio=_envio_gratis_info(request)["umbral"], envio_info=_envio_gratis_info(request), sugeridos=sug)
    return HTMLResponse(
        f'<span id="carrito-badge" class="badge" aria-live="polite" '
        f'aria-label="{n} productos en el carrito" hx-swap-oob="true">{n}</span>'
        + templates.get_template("_carrito_cuerpo_oob.html").render(extra))


@app.post("/carrito/zona")
def carrito_zona(request: Request, id_zona: int = Form(0)):
    """La persona dice en que zona esta, desde el carrito: el aviso de envio sin cargo pasa a usar el monto de esa zona y el checkout la
    trae ya elegida (2026-11-19). 0 = borrar la eleccion."""
    if id_zona and zonas.zona(id_zona):
        request.session["zona_carrito"] = int(id_zona)
    else:
        request.session.pop("zona_carrito", None)
    return _respuesta_carrito(request)


@app.post("/carrito/actualizar")
def carrito_actualizar(request: Request, indice: int = Form(...), cantidad: str = Form(...),
                        observacion: Optional[str] = Form(None)):
    carrito_mod.actualizar(request.session, indice, cantidad, observacion)
    return _respuesta_carrito(request)


@app.post("/carrito/faltante")
def carrito_faltante(request: Request, indice: int = Form(...), accion: str = Form(...)):
    """Pidio mas de lo que hay: reservar el resto o quedarse con lo disponible."""
    if accion in ("reservar", "ajustar"):
        carrito_mod.resolver_faltante(request.session, indice, accion)
    return _respuesta_carrito(request)


@app.post("/carrito/quitar")
def carrito_quitar(request: Request, indice: int = Form(...)):
    carrito_mod.quitar(request.session, indice)
    return _respuesta_carrito(request)


@app.post("/carrito/vaciar")
def carrito_vaciar(request: Request):
    """Deja el carrito vacío de una. Las reservas ya hechas no se pueden sacar y quedan (con aviso)."""
    quedan = carrito_mod.vaciar_quitables(request.session)
    if quedan:
        request.session["carrito_msg"] = ("Vaciamos tu carrito. Quedan las reservas que ya hiciste: "
                                          "si no las querés, avisanos en la observación o por WhatsApp.")
    return RedirectResponse("/carrito", status_code=303)


@app.post("/carrito/sumar-a-pedido")
def carrito_sumar_a_pedido(request: Request):
    """Suma lo que hay en el carrito al pedido que el cliente todavía puede editar (en vez de crear otro)."""
    c = _cliente_actual(request)
    ab = pedidos.pedido_abierto(c.id) if c else None
    if not c or not ab:
        request.session["carrito_msg"] = "Ese pedido ya se empezó a preparar: podés confirmar el carrito como pedido nuevo."
        return RedirectResponse("/carrito", status_code=303)
    car = carrito_mod.resolver(request.session)
    if any(l.faltante > 0 for l in car.lineas):
        request.session["carrito_msg"] = "Elegí qué hacer con lo que no alcanza de stock antes de sumarlo a tu pedido."
        return RedirectResponse("/carrito", status_code=303)
    agregados, fallidos = set(), []
    for l in car.lineas:
        try:
            pedidos.agregar_item(ab["id"], c.id, l.producto.id, l.cantidad, l.observacion,
                                 forzar_reserva=l.reserva or l.reservada > 0,
                                 cantidad_reserva=(min(l.cantidad, l.reservada) if (l.reservada > 0 and not l.reserva
                                                                                   and not catalogo.es_reserva(l.producto)) else None))
            agregados.add(l.producto.id)
        except pedidos.PedidoNoEditable:
            fallidos.append(l.producto.nombre)
            break
        except pedidos.ProductoNoDisponible:
            fallidos.append(l.producto.nombre)
    if agregados:
        items = carrito_mod._leer(request.session)
        carrito_mod._guardar(request.session, [it for it in items if it["producto_id"] not in agregados])
        checkout_sin_terminar.completar(request, ab["id"])
    if fallidos:
        request.session["carrito_msg"] = ("No se pudieron sumar al pedido: " + ", ".join(fallidos)
                                          + ". Quedaron en tu carrito.")
        return RedirectResponse("/carrito", status_code=303)
    return RedirectResponse(f"/cuenta/pedido/{ab['id']}/editar", status_code=303)


# --------------------------------------------------------------------------- checkout

@app.get("/checkout", response_class=HTMLResponse)
def checkout(request: Request):
    _sync_reservas(request)
    car, _, eliminados = carrito_mod.resolver_y_avisar(request.session)
    if car.vacio and not eliminados:
        return RedirectResponse("/catalogo", status_code=303)
    if any(l.faltante > 0 for l in car.lineas):
        return RedirectResponse("/carrito", status_code=303)   # primero elige que hacer con lo que no alcanza
    cli = _cliente_actual(request)
    dirs = clientes.direcciones(cli.id) if cli else []
    token = secrets.token_urlsafe(12)
    # mismo event_id que el fbq('track','InitiateCheckout', ..., {eventID: token})
    # del navegador (checkout.html) -> Meta deduplica el evento del Pixel con
    # el de la Conversions API en vez de contarlo dos veces.
    meta_capi.enviar_evento(
        "InitiateCheckout", token, request,
        custom_data={"value": float(car.subtotal), "currency": "ARS", "num_items": len(car.lineas)},
        cliente=cli)
    return render(request, "checkout.html", car=car, zonas=zonas.zonas(),
                  sucursales=zonas.sucursales(), permitir_escribir=S.permitir_escribir_pedidos,
                  cliente_checkout=cli, cliente_encontrado=cli, existe=cli is not None,
                  direccion_ppal=dirs[0] if dirs else None, direcciones_cliente=dirs,
                  aviso_stock=request.session.pop("carrito_msg", None),
                  zona_carrito=int(request.session.get("zona_carrito") or 0),
                  pedido_abierto=pedidos.pedido_abierto(cli.id) if cli and not car.vacio else None,
                  pedido_similar=pedidos.pendiente_similar(cli.id, [l.producto.id for l in car.lineas]) if cli and not car.vacio else None,
                  eliminados=eliminados, token=token)


@app.post("/checkout/identificar", response_class=HTMLResponse)
def checkout_identificar(request: Request, telefono: str = Form(...)):
    c = clientes.buscar_por_telefono(telefono)
    checkout_sin_terminar.anotar(request, cli=c, telefono=telefono)
    dirs = []
    sugerido = None
    reservas_sumadas = []
    if c:
        request.session["checkout_cliente_id"] = c.id
        dirs = clientes.direcciones(c.id)
        reservas_sumadas = _sync_reservas(request, c)
    else:
        # todavía no pidió por la web, pero puede ya ser cliente (local/ERP)
        sugerido = clientes.buscar_en_erp(telefono)
    return render(request, "_checkout_identidad.html",
                  existe=c is not None, cliente_encontrado=c, telefono=telefono,
                  direccion_ppal=dirs[0] if dirs else None, direcciones_cliente=dirs,
                  sugerido=sugerido, reservas_sumadas=reservas_sumadas)


@app.get("/checkout/descuento", response_class=HTMLResponse)
def checkout_descuento(codigo_descuento: str = ""):
    """Aviso en vivo bajo el campo 'Código de descuento': se tomó o no se tomó."""
    from html import escape
    if not codigo_descuento.strip():
        return HTMLResponse("")
    d = descuentos.validar(codigo_descuento)
    if not d:
        return HTMLResponse(
            '<p class="desc-msg desc-no">✗ No reconocemos ese código (o ya no está vigente). '
            'Revisá que esté bien escrito; si no, el pedido se envía sin descuento.</p>')
    cond = f" {escape(d.condiciones)}" if d.condiciones else ""
    return HTMLResponse(
        f'<p class="desc-msg desc-ok">✓ Código <b>{escape(d.codigo)}</b> aplicado: '
        f'{d.porcentaje.normalize():f}% de descuento{(" —" + cond.lower()) if cond else ""}. '
        'El descuento se aplica al momento de facturar, por eso no figura en el total de arriba.</p>')


@app.post("/checkout/confirmar", response_class=HTMLResponse)
def checkout_confirmar(
    request: Request,
    nombre: str = Form(""), apellido: str = Form(""),
    telefono: str = Form(...), email: str = Form(""),
    entrega: str = Form("envio"),
    id_zona: int = Form(0), id_sucursal: int = Form(0),
    modalidad_envio: str = Form("coordinar"),
    direccion: str = Form(""), altura: str = Form(""), localidad: str = Form(""),
    barrio: str = Form(""), lote: str = Form(""),
    info_adicional: str = Form(""),
    pago: str = Form("efectivo"),
    codigo_descuento: str = Form(""), observacion: str = Form(""),
    token: str = Form(""),
    utm_source: str = Form(""), utm_medium: str = Form(""), utm_campaign: str = Form(""),
    utm_content: str = Form(""), fbclid: str = Form(""),
    otro_igual: str = Form(""),
):
    checkout_sin_terminar.anotar(request, telefono=telefono)
    # La altura se guarda como número, pero el campo es de texto libre: alguien
    # puede escribir "1541 o 1547" (pasó el 2026-11-06, daba error 500 al
    # confirmar). Nos quedamos con el primer número y el texto original no se
    # pierde: va a las indicaciones de entrega.
    altura = (altura or "").strip()
    if altura and not altura.isdigit():
        m_alt = re.search(r"\d+", altura)
        info_adicional = (f"Altura: {altura}. " + (info_adicional or "")).strip()
        altura = m_alt.group(0) if m_alt else ""

    # Mismo envío de vuelta (doble clic, "atrás" del navegador, reintento por
    # lag): no duplicar el pedido, mostrar la confirmación que ya se generó.
    ya_hecho = request.session.get("checkout_token_hecho")
    if token and ya_hecho and ya_hecho.get("token") == token:
        if ya_hecho.get("numero"):
            request.session["pedido_ok_numero"] = ya_hecho["numero"]
        else:
            request.session["pedido_ok"] = ya_hecho["pedido_ok"]
        return RedirectResponse("/checkout/ok", status_code=303)

    # Reservas ya hechas del cliente: entran solas al pedido. Si recien ahora aparece alguna que la persona no vio en el
    # carrito (se identifico por celular y no tenia sesion), se le muestra antes de confirmar.
    cli_res = _cliente_actual(request) or clientes.buscar_por_telefono(telefono)
    if cli_res:
        request.session["checkout_cliente_id"] = cli_res.id
    sumadas = _sync_reservas(request, cli_res)
    if sumadas and not _cliente_actual(request):
        request.session["carrito_msg"] = ("Sumamos a tu pedido lo que tenías reservado: " + ", ".join(sumadas)
                                          + ". Revisalo y cerrá el pedido.")
        return RedirectResponse("/carrito", status_code=303)
    car, hubo_cambios, eliminados = carrito_mod.resolver_y_avisar(request.session)
    if car.vacio and not eliminados:
        return RedirectResponse("/catalogo", status_code=303)
    if any(l.faltante > 0 for l in car.lineas):
        return RedirectResponse("/carrito", status_code=303)   # no se confirma con mas cantidad que stock sin elegir
    if hubo_cambios:
        # algo se quedó sin stock justo ahora, al confirmar: no completamos el
        # pedido a ciegas con menos productos de los que la persona ve en
        # pantalla. Se vuelve a mostrar el checkout (en la MISMA respuesta,
        # sin redirect, para no perder el detalle de qué se sacó) marcando
        # ese producto tachado en el resumen y con las dos opciones claras:
        # volver al carrito a reemplazarlo, o confirmar el resto tal cual.
        request.session.pop("carrito_msg", None)  # ya se muestra tachado en el resumen
        cli = _cliente_actual(request)
        dirs = clientes.direcciones(cli.id) if cli else []
        return render(request, "checkout.html", car=car, zonas=zonas.zonas(),
                      sucursales=zonas.sucursales(), permitir_escribir=S.permitir_escribir_pedidos,
                      cliente_checkout=cli, cliente_encontrado=cli, existe=cli is not None,
                      direccion_ppal=dirs[0] if dirs else None, direcciones_cliente=dirs,
                      eliminados=eliminados, token=secrets.token_urlsafe(12))

    # Ya tiene un pedido sin entregar con casi los mismos productos: no se manda otro igual sin que lo confirme (2026-11-18).
    if otro_igual != "1" and cli_res:
        similar = pedidos.pendiente_similar(cli_res.id, [l.producto.id for l in car.lineas])
        if similar:
            dirs = clientes.direcciones(cli_res.id)
            return render(request, "checkout.html", car=car, zonas=zonas.zonas(),
                          sucursales=zonas.sucursales(), permitir_escribir=S.permitir_escribir_pedidos,
                          cliente_checkout=cli_res, cliente_encontrado=cli_res, existe=True,
                          direccion_ppal=dirs[0] if dirs else None, direcciones_cliente=dirs,
                          pedido_similar=similar, eliminados=eliminados, token=secrets.token_urlsafe(12))

    graba = S.permitir_escribir_pedidos

    # validar zona antes de escribir nada
    z = None
    if entrega != "retira":
        z = zonas.zona(id_zona)
        if not z:
            return render(request, "checkout.html", car=car, zonas=zonas.zonas(),
                          sucursales=zonas.sucursales(), error="Elegí una zona de envío.",
                          permitir_escribir=graba, token=secrets.token_urlsafe(12))

    # Un envío necesita calle O barrio (alcanza con uno de los dos; la altura
    # no es obligatoria). 2026-10-05: se podía confirmar con la dirección en blanco.
    # La localidad tambien es obligatoria (2026-10-07): sin ella el ticket y el ERP quedaban con
    # la localidad vacia o con basura del autocompletado ("Buenos Aires Argentina").
    localidad_sirve = bool(re.sub(r"(?i)(buenos aires|bs\.? ?as\.?|argentina|provincia de|[\s,/-])+", "", localidad or ""))
    if entrega != "retira" and (not (direccion.strip() or barrio.strip()) or not localidad_sirve):
        cli_sesion = _cliente_actual(request)
        dirs = clientes.direcciones(cli_sesion.id) if cli_sesion else []
        return render(request, "checkout.html", car=car, zonas=zonas.zonas(),
                      sucursales=zonas.sucursales(), permitir_escribir=graba,
                      error=("Para el envío necesitamos tu dirección: completá la calle o el barrio donde entregamos."
                             if not (direccion.strip() or barrio.strip())
                             else "Para el envío necesitamos tu localidad (por ejemplo Pacheco, Tigre, Don Torcuato)."),
                      cliente_checkout=cli_sesion, cliente_encontrado=cli_sesion,
                      existe=cli_sesion is not None,
                      direccion_ppal=dirs[0] if dirs else None, direcciones_cliente=dirs,
                      token=secrets.token_urlsafe(12))

    # Zona vs localidad (2026-10-27): una clienta cargó una dirección de CABA con la zona
    # de su dirección anterior (Benavidez) y el envío se cobró de menos.
    if (entrega != "retira" and z and clientes.es_caba(localidad)
            and not (z.titulo or "").upper().startswith("CABA")):
        cli_sesion = _cliente_actual(request)
        dirs = clientes.direcciones(cli_sesion.id) if cli_sesion else []
        return render(request, "checkout.html", car=car, zonas=zonas.zonas(),
                      sucursales=zonas.sucursales(), permitir_escribir=graba,
                      error=("La dirección es de CABA pero la zona elegida es «" + z.titulo + "». "
                             "Elegí la zona de CABA que corresponda a tu barrio (Norte o Centro) para que el envío salga bien."),
                      cliente_checkout=cli_sesion, cliente_encontrado=cli_sesion,
                      existe=cli_sesion is not None,
                      direccion_ppal=dirs[0] if dirs else None, direcciones_cliente=dirs,
                      token=secrets.token_urlsafe(12))

    # El celular es el canal de todo (coordinamos por WhatsApp): se verifica antes de grabar nada. El navegador ya
    # avisa al confirmar (confirmarCheckout); esto cubre el caso en que no lo haya hecho.
    if not clientes.celular_valido(telefono):
        cli_sesion = _cliente_actual(request)
        dirs = clientes.direcciones(cli_sesion.id) if cli_sesion else []
        return render(request, "checkout.html", car=car, zonas=zonas.zonas(),
                      sucursales=zonas.sucursales(), permitir_escribir=graba,
                      error="Revisá tu celular: escribilo con código de área y número, por ejemplo 11 5504 6740.",
                      cliente_checkout=cli_sesion, cliente_encontrado=cli_sesion,
                      existe=cli_sesion is not None,
                      direccion_ppal=dirs[0] if dirs else None, direcciones_cliente=dirs,
                      token=secrets.token_urlsafe(12))

    # Envío sin cargo de primera compra: si la pantalla se lo mostró pero ese celular ya compró, se avisa ANTES de grabar.
    primera_gratis = False
    if entrega != "retira" and envio_primera.oferta(request) and car.subtotal >= envio_primera.MINIMO:
        cli_prev = _cliente_actual(request) or clientes.buscar_por_telefono(telefono)
        if envio_primera.es_primera(cli_prev, telefono):
            primera_gratis = True
        else:
            envio_primera.quitar(request)
            cli_sesion = _cliente_actual(request)
            dirs = clientes.direcciones(cli_sesion.id) if cli_sesion else []
            return render(request, "checkout.html", car=car, zonas=zonas.zonas(),
                          sucursales=zonas.sucursales(), permitir_escribir=graba,
                          error="El envío sin cargo es solo para la primera compra y con este celular ya tenemos compras. "
                                "Revisá el total con el envío y volvé a confirmar.",
                          cliente_checkout=cli_sesion, cliente_encontrado=cli_sesion,
                          existe=cli_sesion is not None,
                          direccion_ppal=dirs[0] if dirs else None, direcciones_cliente=dirs,
                          token=secrets.token_urlsafe(12))

    # cliente
    # Con sesión iniciada manda la cuenta logueada, no el celular tipeado: si lo
    # escribió distinto (ej. uno viejo de una cuenta fusionada) se creaba otro
    # cliente o el pedido fallaba por email repetido (pedido 2026-10-27).
    cli = _cliente_actual(request) or clientes.buscar_por_telefono(telefono) or (
        clientes.buscar_por_email(email) if email else None)
    if graba:
        if cli:
            # Si la cuenta tiene el celular vacio o invalido (se registro sin celular), se completa con el que acaba de
            # escribir (ya validado arriba): sin esto los avisos de WhatsApp del pedido no le llegaban (2026-12-03).
            completar_tel = None if clientes.celular_valido(str(cli.telefono or "")) else telefono
            clientes.actualizar(cli.id, nombre=nombre or None, apellido=apellido or None,
                                email=email or None, telefono=completar_tel)
            cli = clientes.obtener(cli.id)
        else:
            cli = clientes.crear(nombre, apellido, telefono, email)
    elif not cli:
        # modo prueba y cliente nuevo: cliente ficticio, no se escribe
        cli = clientes.Cliente(id=0, nombre=nombre or "Cliente", apellido=apellido or "",
                               telefono=clientes.normalizar_telefono(telefono),
                               email=email, tiene_pin=False)

    id_dir, id_zona_envio, precio_envio = 0, 0, Decimal("0.00")
    obs_envio, modalidad_envio_guardada = "", ""
    if entrega == "retira":
        id_sucursal = id_sucursal or 1
    else:
        id_sucursal = 0
        id_zona_envio = z.id
        elige_dia = modalidad_envio == "dia"
        modalidad_envio_guardada = "dia" if elige_dia else "coordinar"
        precio_envio = zonas.costo_envio(z, car.subtotal, modalidad_envio_guardada)
        obs_envio = ("Envío el día de reparto de la zona" if elige_dia
                     else "Envío a coordinar día/horario")
        if primera_gratis:
            precio_envio = Decimal("0.00")
            obs_envio += " - " + envio_primera.MARCA
        if graba:
            id_dir = clientes.guardar_direccion(cli.id, direccion, int(altura or 0),
                                                localidad, z.id, info_adicional,
                                                barrio=barrio, lote=lote)

    if graba:
        clientes.sincronizar_erp(cli, direccion, altura, localidad, barrio, lote, info_adicional)

    d = descuentos.validar(codigo_descuento)
    cod = d.codigo if d else ""

    # la modalidad de envío va PRIMERO; la aclaración que escribió la persona se conserva tal cual
    obs_cliente = observacion.strip()
    obs_final = obs_envio + (". " + obs_cliente if obs_cliente else "") if obs_envio else obs_cliente

    p = pedidos.PedidoNuevo(
        cliente_id=cli.id,
        items=[pedidos.LineaPedido(
            producto_id=l.producto.id, cantidad=l.cantidad,
            precio_unitario=l.producto.precio, unidad_id=l.producto.unidad_id,
            observacion=catalogo.marcar_reserva_en_obs(
                l.observacion, catalogo.es_reserva(l.producto) or l.reserva or l.reservada > 0,
                con_stock=not l.producto.agotado and not l.reserva))
            for l in car.lineas],
        efectivo=(pago == "efectivo"),
        id_sucursal=id_sucursal, id_direccion_envio=id_dir, id_zona_envio=id_zona_envio,
        precio_envio=precio_envio, codigo_descuento=cod, observacion=obs_final,
        modalidad_envio=modalidad_envio_guardada,
    )

    numero = None
    if graba:
        numero = pedidos.crear(p)
        checkout_sin_terminar.completar(request, numero)
        # los que mandó el navegador (cookie/localStorage, 30 días) mandan; si no vino nada, la sesión
        atribucion.guardar(numero, atribucion.desde_formulario(
            utm_source, utm_medium, utm_campaign, utm_content, fbclid) or request.session.get("atrib"))
        # mismo event_id que el fbq('track','Purchase', ..., {eventID: '...'})
        # del navegador (checkout_ok.html) -> Meta deduplica el evento del
        # Pixel con el de la Conversions API en vez de contarlo dos veces.
        meta_capi.enviar_evento(
            "Purchase", f"purchase-{numero}", request,
            custom_data={"value": float(p.total()), "currency": "ARS", "num_items": len(car.lineas)},
            cliente=cli)
        # sincronizar_erp (arriba) puede haber vinculado al cliente recien ahora: `cli` quedo con el dato
        # de antes, asi que se relee. Sin esto la reserva se grababa sin cliente_codigo y no aparecia
        # al facturar (2026-10-14).
        try:
            cliente_codigo_reserva = (clientes.obtener(cli.id) or cli).cliente_codigo
        except Exception:
            cliente_codigo_reserva = cli.cliente_codigo
        for l in car.lineas:
            if catalogo.es_reserva(l.producto) or l.reserva or l.reservada > 0:
                # lo ya reservado se vincula a este pedido; si el producto no es de los que reservan solos, lo que pidio
                # de mas NO es una reserva nueva
                cant_reserva = (min(l.cantidad, l.reservada) if (l.reservada > 0 and not l.reserva
                                                                 and not catalogo.es_reserva(l.producto)) else l.cantidad)
                try:
                    reservas.crear(producto_id=l.producto.id, producto_nombre=l.producto.nombre,
                                    cliente_codigo=cliente_codigo_reserva, nombre=cli.nombre_completo,
                                    telefono=cli.telefono, cantidad=cant_reserva,
                                    pedido_grupo_id=numero,
                                    tipo_entrega=("retiro" if p.retira else "envio"))
                except Exception:
                    logger_errores.exception("No se pudo crear la reserva del producto %s (pedido %s)",
                                              l.producto.id, numero)
        carrito_mod.vaciar(request.session)
        request.session["cliente_id"] = cli.id

    if graba:
        # Solo el número: guardar el pedido entero (items, precios, cliente)
        # en la sesión hace que la cookie crezca con el tamaño del carrito, y
        # un carrito grande (30+ items) la pasa del límite de ~4KB que
        # aceptan los navegadores — el navegador la descarta en silencio, el
        # cliente pierde la confirmación Y el carrito vaciado (vuelve a ver
        # todo lleno) y termina reintentando el pedido. checkout_ok lo
        # reconstruye leyendo de la base (ver pedidos.resumen_confirmacion).
        request.session["pedido_ok_numero"] = numero
        if token:
            request.session["checkout_token_hecho"] = {"token": token, "numero": numero}
    else:
        suc_nombre = ""
        if id_sucursal:
            suc_nombre = next((s.descripcion for s in zonas.sucursales() if s.id == id_sucursal), "")
        request.session["pedido_ok"] = {
            "numero": numero,
            "simulado": True,
            "cliente": cli.nombre_completo,
            "telefono": cli.telefono,
            "email": cli.email,
            "retira": bool(id_sucursal),
            "sucursal": suc_nombre,
            "envio": float(precio_envio),
            "envio_modalidad": obs_envio,
            "efectivo": pago == "efectivo",
            "descuento": cod,
            "items": [{"cant": float(l.cantidad), "nombre": l.producto.nombre,
                       "unidad": l.producto.unidad, "precio": float(l.producto.precio)}
                      for l in car.lineas],
            "subtotal": float(p.subtotal()),
            "total": float(p.total()),
        }
        if token:
            request.session["checkout_token_hecho"] = {"token": token, "pedido_ok": request.session["pedido_ok"]}
    return RedirectResponse("/checkout/ok", status_code=303)


@app.get("/checkout/ok", response_class=HTMLResponse)
def checkout_ok(request: Request):
    numero = request.session.pop("pedido_ok_numero", None)
    if numero:
        ok = pedidos.resumen_confirmacion(numero)
        if not ok:
            return RedirectResponse("/", status_code=303)
        preguntar = encuesta.debe_preguntar(numero)
        if preguntar and not ok.get("simulado"):
            encuesta.registrar_aviso_whatsapp(numero)   # primer pedido: queda constancia de que se mostró el aviso
        return render(request, "checkout_ok.html", ok=ok, encuesta=preguntar)
    ok = request.session.pop("pedido_ok", None)
    if not ok:
        return RedirectResponse("/", status_code=303)
    return render(request, "checkout_ok.html", ok=ok)


@app.post("/checkout/encuesta")
def checkout_encuesta(request: Request, grupo_id: int = Form(0), respuesta: str = Form(""),
                      texto: str = Form("")):
    """¿Cómo nos conociste? Siempre responde 200 (el cartel nunca debe molestar)."""
    from fastapi.responses import JSONResponse
    cid = request.session.get("cliente_id")
    if cid:
        encuesta.guardar(int(cid), grupo_id, respuesta, texto)
    return JSONResponse({"ok": True})


@app.get("/empeza", response_class=HTMLResponse)
def empeza(request: Request, ver: int = 0):
    """Pantalla de entrada para quien llega sin sesión iniciada (ver `_a_la_entrada`)."""
    cli = _cliente_actual(request)
    if cli and not ver:                 # con la cuenta iniciada ya conoce la tienda: derecho al catálogo (?ver=1 para revisarla)
        return RedirectResponse("/catalogo" + (f"?{request.url.query}" if request.url.query else ""), status_code=302)
    envio_primera.activar(request, cli)
    if not cli:
        request.session["entrada_vista"] = int(time.time())
    return render(request, "empeza.html", zonas=zonas.zonas(), productos=primera_compra.productos(),
                  testimonios=contenido.testimonios())


@app.post("/checkout/avance")
def checkout_avance(request: Request, zona: str = Form(""), error: str = Form("")):
    """Lo que el navegador sabe del checkout y el servidor no: la zona elegida y los avisos que frenan el envío."""
    from fastapi.responses import JSONResponse
    checkout_sin_terminar.anotar(request, zona=zona, error=error)
    return JSONResponse({"ok": True})


@app.post("/cookies/conteo")
def cookies_conteo_ruta(request: Request, evento: str = Form("")):
    """Cuenta cuántas veces se vio el cartel de cookies y qué se eligió. Solo cantidades, sin datos
    personales. Siempre responde 200 y no cuenta nada desde localhost ni desde visitas internas."""
    from fastapi.responses import JSONResponse
    if not meta_capi.es_host_local(request) and request.cookies.get("mo_interno") != "1":
        cookies_conteo.contar(evento)
    return JSONResponse({"ok": True})


# --------------------------------------------------------------------------- mi cuenta

@app.get("/cuenta", response_class=HTMLResponse)
def cuenta(request: Request):
    c = _cliente_actual(request)
    if not c:
        return render(request, "cuenta_login.html")
    try:
        res = reservas.abiertas_sin_pedido(c.cliente_codigo, c.telefono)
        nombres = catalogo.nombres_por_id(list(res.keys())) if res else {}
        mis_reservas = [{"nombre": nombres.get(pid, "Producto"), "cantidad": cant} for pid, cant in res.items()]
    except Exception:
        mis_reservas = []
    pend = pedidos.pendiente_resumen(c.id)          # ese pedido ya figura en el aviso de arriba: no se repite en la lista
    lista = [p for p in pedidos.historial(c.id, limite=6) if not (pend and p.id == pend["id"])][:5]
    return render(request, "cuenta.html", pedidos_cli=lista, mis_reservas=mis_reservas,
                  direcciones=clientes.direcciones(c.id),
                  habituales=_habituales(c, 12))


@app.get("/cuenta/pedido/{pedido_id}", response_class=HTMLResponse)
def cuenta_pedido(request: Request, pedido_id: int):
    c = _cliente_actual(request)
    if not c:
        return RedirectResponse("/cuenta", status_code=303)
    d = pedidos.detalle(pedido_id, c.id)
    if not d:
        return RedirectResponse("/cuenta", status_code=303)
    prods = catalogo.obtener_varios([l["producto_id"] for l in d["lineas"]])
    nombres = catalogo.nombres_por_id([l["producto_id"] for l in d["lineas"] if l["producto_id"] not in prods])
    subtotal = sum((l["cantidad"] * l["precio"] for l in d["lineas"]), Decimal("0"))
    return render(request, "cuenta_pedido.html", p=d, prods=prods, nombres=nombres,
                  subtotal=subtotal, total=subtotal + d["precio_envio"])


def _render_pedido_editar(request: Request, pedido_id: int, cliente_id: int, error: str = "", pregunta=None):
    d = pedidos.detalle(pedido_id, cliente_id)
    if not d:
        return RedirectResponse("/cuenta", status_code=303)
    prods = catalogo.obtener_varios([l["producto_id"] for l in d["lineas"]])
    nombres = catalogo.nombres_por_id([l["producto_id"] for l in d["lineas"] if l["producto_id"] not in prods])
    subtotal = sum((l["cantidad"] * l["precio"] for l in d["lineas"]), Decimal("0"))
    return render(request, "_pedido_editar_cuerpo.html", p=d, prods=prods, nombres=nombres, reservado=reservas.de_pedido(pedido_id),
                  carrito_n=len(d["lineas"]) + carrito_mod.resolver(request.session).cantidad_items,
                  subtotal=subtotal, total=subtotal + d["precio_envio"], error=error, pregunta=pregunta)


@app.get("/cuenta/pedido/{pedido_id}/editar", response_class=HTMLResponse)
def cuenta_pedido_editar(request: Request, pedido_id: int):
    c = _cliente_actual(request)
    if not c:
        return RedirectResponse("/cuenta", status_code=303)
    d = pedidos.detalle(pedido_id, c.id)
    if not d:
        return RedirectResponse("/cuenta", status_code=303)
    if not d["editable"]:
        return RedirectResponse(f"/cuenta/pedido/{pedido_id}", status_code=303)
    prods = catalogo.obtener_varios([l["producto_id"] for l in d["lineas"]])
    nombres = catalogo.nombres_por_id([l["producto_id"] for l in d["lineas"] if l["producto_id"] not in prods])
    subtotal = sum((l["cantidad"] * l["precio"] for l in d["lineas"]), Decimal("0"))
    return render(request, "cuenta_pedido_editar.html", p=d, prods=prods, nombres=nombres, reservado=reservas.de_pedido(pedido_id),
                  carrito_n=len(d["lineas"]) + carrito_mod.resolver(request.session).cantidad_items,
                  subtotal=subtotal, total=subtotal + d["precio_envio"], error="")


@app.get("/cuenta/pedido/{pedido_id}/editar/buscar", response_class=HTMLResponse)
def cuenta_pedido_editar_buscar(request: Request, pedido_id: int, q: str = ""):
    c = _cliente_actual(request)
    if not c or not pedidos.puede_editar(pedido_id, c.id):
        return HTMLResponse("")
    resultados = catalogo.listar(busqueda=q, limite=8) if q.strip() else []
    return render(request, "_pedido_editar_buscar.html", pedido_id=pedido_id, q=q, resultados=resultados)


@app.post("/cuenta/pedido/{pedido_id}/editar/agregar", response_class=HTMLResponse)
def cuenta_pedido_editar_agregar(request: Request, pedido_id: int, producto_id: int = Form(...),
                                  cantidad: str = Form("1"), observacion: str = Form(""), reservar: str = Form("")):
    c = _cliente_actual(request)
    if not c:
        return RedirectResponse("/cuenta", status_code=303)
    error = ""
    try:
        pedida = carrito_mod._norm_cant(cantidad)
        prod = catalogo.obtener_con_disponible(producto_id)
        disp, falta = carrito_mod.faltante_de(prod, pedida) if prod else (Decimal("0"), Decimal("0"))
        if falta > 0 and reservar not in ("si", "no"):
            # pidio mas de lo que hay: se le pregunta si reserva el resto
            return _render_pedido_editar(request, pedido_id, c.id, pregunta={
                "url": f"/cuenta/pedido/{pedido_id}/editar/agregar", "nombre": prod.nombre, "disp": disp, "falta": falta,
                "campos": {"producto_id": producto_id, "cantidad": str(pedida), "observacion": observacion}})
        if falta > 0:
            if disp > 0:
                pedidos.agregar_item(pedido_id, c.id, producto_id, disp, observacion)
            if reservar == "si":
                pedidos.agregar_item(pedido_id, c.id, producto_id, falta, observacion, forzar_reserva=True)
            elif disp <= 0:
                error = "Ese producto no tiene stock en este momento."
        else:
            pedidos.agregar_item(pedido_id, c.id, producto_id, pedida, observacion)
    except pedidos.PedidoNoEditable:
        error = "Este pedido ya se empezó a preparar — para cambios, escribinos por WhatsApp."
    except pedidos.ProductoNoDisponible:
        error = "Ese producto ya no está disponible."
    return _render_pedido_editar(request, pedido_id, c.id, error)


@app.post("/cuenta/pedido/{pedido_id}/editar/quitar", response_class=HTMLResponse)
def cuenta_pedido_editar_quitar(request: Request, pedido_id: int, transaccion_id: int = Form(...)):
    c = _cliente_actual(request)
    if not c:
        return RedirectResponse("/cuenta", status_code=303)
    error = ""
    try:
        pedidos.quitar_item(pedido_id, c.id, transaccion_id)
    except pedidos.PedidoNoEditable:
        error = "Este pedido ya se empezó a preparar — para cambios, escribinos por WhatsApp."
    except pedidos.PedidoQuedariaVacio:
        error = "No podés sacar el último producto — si querés cancelar el pedido, escribinos por WhatsApp."
    except pedidos.LineaReservada:
        error = "Reserva hecha. Para bajar o sacar, escribinos por WhatsApp."
    return _render_pedido_editar(request, pedido_id, c.id, error)


@app.post("/cuenta/pedido/{pedido_id}/editar/cantidad", response_class=HTMLResponse)
def cuenta_pedido_editar_cantidad(request: Request, pedido_id: int, transaccion_id: int = Form(...),
                                   cantidad: str = Form("1"), reservar: str = Form("")):
    c = _cliente_actual(request)
    if not c:
        return RedirectResponse("/cuenta", status_code=303)
    error = ""
    try:
        nueva = carrito_mod._norm_cant(cantidad)
        linea = None
        det = pedidos.detalle(pedido_id, c.id)
        if det:
            linea = next((l for l in det["lineas"] if l["id"] == transaccion_id), None)
        if linea and nueva > Decimal(linea["cantidad"]):
            # subio la cantidad: lo que suma de mas tiene que entrar en el stock libre
            anterior = Decimal(linea["cantidad"])
            prod = catalogo.obtener_con_disponible(linea["producto_id"])
            disp, falta = carrito_mod.faltante_de(prod, nueva - anterior) if prod else (Decimal("0"), Decimal("0"))
            if falta > 0 and reservar not in ("si", "no"):
                return _render_pedido_editar(request, pedido_id, c.id, pregunta={
                    "url": f"/cuenta/pedido/{pedido_id}/editar/cantidad", "nombre": prod.nombre, "disp": disp, "falta": falta,
                    "campos": {"transaccion_id": transaccion_id, "cantidad": str(nueva)}})
            if falta > 0:
                pedidos.cambiar_cantidad(pedido_id, c.id, transaccion_id, anterior + disp)
                if reservar == "si":
                    pedidos.agregar_item(pedido_id, c.id, linea["producto_id"], falta, linea.get("observacion") or "",
                                         forzar_reserva=True)
                return _render_pedido_editar(request, pedido_id, c.id, error)
        pedidos.cambiar_cantidad(pedido_id, c.id, transaccion_id, nueva)
    except pedidos.PedidoNoEditable:
        error = "Este pedido ya se empezó a preparar — para cambios, escribinos por WhatsApp."
    except pedidos.LineaReservada:
        error = "Reserva hecha. Para bajar o sacar, escribinos por WhatsApp."
    return _render_pedido_editar(request, pedido_id, c.id, error)


@app.get("/cuenta/pedido/{pedido_id}/repetir", response_class=HTMLResponse)
def cuenta_pedido_repetir_ver(request: Request, pedido_id: int):
    """Antes de repetir, la persona ve qué había pedido y destilda lo que no quiere."""
    c = _cliente_actual(request)
    if not c:
        return RedirectResponse("/cuenta", status_code=303)
    d = pedidos.detalle(pedido_id, c.id)
    if not d or not d["lineas"]:
        return RedirectResponse("/cuenta", status_code=303)
    prods = catalogo.obtener_varios([l["producto_id"] for l in d["lineas"]])
    nombres = catalogo.nombres_por_id([l["producto_id"] for l in d["lineas"] if l["producto_id"] not in prods])
    return render(request, "cuenta_pedido_repetir.html", p=d, prods=prods, nombres=nombres,
                  todavia_pendiente=(d.get("status") in (pedidos.STATUS_NUEVO, pedidos.STATUS_IMPORTADO) and d.get("activo")),
                  error=request.session.pop("carrito_msg", None))


@app.post("/cuenta/pedido/{pedido_id}/repetir")
def cuenta_pedido_repetir(request: Request, pedido_id: int, lineas: list[int] = Form(default=[]),
                          elegido: Optional[str] = Form(None)):
    c = _cliente_actual(request)
    if not c:
        return RedirectResponse("/cuenta", status_code=303)
    d = pedidos.detalle(pedido_id, c.id)
    if not d:
        return RedirectResponse("/cuenta", status_code=303)
    if elegido:     # vino de la pantalla de elegir: solo las líneas que quedaron tildadas
        if not lineas:
            request.session["carrito_msg"] = "Tildá al menos un producto para sumarlo al carrito."
            return RedirectResponse(f"/cuenta/pedido/{pedido_id}/repetir", status_code=303)
        d["lineas"] = [l for l in d["lineas"] if l["id"] in set(lineas)]
    disponibles = catalogo.obtener_varios([l["producto_id"] for l in d["lineas"]])
    agregados = sin_stock = 0
    for l in d["lineas"]:
        if l["producto_id"] in disponibles:
            # se copia solo la nota de la persona: la marca «RESERVA (...)» se vuelve a poner al confirmar, segun el stock de hoy
            carrito_mod.agregar(request.session, l["producto_id"], l["cantidad"], catalogo.sin_marca_reserva(l["observacion"]))
            agregados += 1
        else:
            sin_stock += 1
    msg = f"Sumamos {agregados} producto{'s' if agregados != 1 else ''} de tu pedido #{pedido_id} al carrito."
    if sin_stock:
        msg += f" {sin_stock} no está{'n' if sin_stock != 1 else ''} disponible{'s' if sin_stock != 1 else ''} ahora."
    request.session["carrito_msg"] = msg
    return RedirectResponse("/carrito", status_code=303)


@app.post("/cuenta/entrar", response_class=HTMLResponse)
def cuenta_entrar(request: Request, telefono: str = Form(...)):
    c = clientes.buscar_por_telefono(telefono)
    if c:
        request.session["cliente_id"] = c.id
        return RedirectResponse("/cuenta", status_code=303)
    # todavía no pidió por la web, pero puede ya ser cliente (local/ERP): no
    # tiene pedidos para mostrar, pero al menos la reconocemos y la invitamos
    # a hacer el primero en vez de decirle "no te encontramos".
    sugerido = clientes.buscar_en_erp(telefono)
    if sugerido and sugerido["nombre"]:
        return render(request, "cuenta_login.html", telefono=telefono, mostrar_catalogo=True,
                      saludo=f"¡Hola {sugerido['nombre']}! Ya te conocemos, pero todavía no "
                             f"hiciste ningún pedido por acá.")
    return render(request, "cuenta_login.html", telefono=telefono,
                  error="No encontramos pedidos con ese celular. Revisá el número o hacé tu primer pedido.")


@app.get("/cuenta/salir")
def cuenta_salir(request: Request):
    request.session.pop("cliente_id", None)
    request.session.pop("checkout_cliente_id", None)
    _sync_reservas(request)        # las reservas bloqueadas del cliente que se va salen del carrito
    return RedirectResponse("/", status_code=303)


# --------------------------------------------------------------------------- otros

@app.post("/newsletter")
def newsletter(request: Request, email: str = Form(...)):
    ok = contenido.suscribir_newsletter(email)
    if request.headers.get("HX-Request"):
        return HTMLResponse('<p class="ok-box">¡Listo! Te vas a enterar de las novedades.</p>'
                            if ok else '<p class="err">Revisá el email.</p>')
    return RedirectResponse("/", status_code=303)


@app.get("/salud")
def salud():
    return {"ok": True, "entorno": S.entorno, "escribe_pedidos": S.permitir_escribir_pedidos}
