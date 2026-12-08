"""Contenido editable de la tienda (carrousel, textos, FAQ) — base de la tienda."""
from __future__ import annotations

import json
import re
from pathlib import Path

from sqlalchemy import text

from .db import engine_tienda

_DATA = Path(__file__).resolve().parent / "data"


def home_config() -> dict:
    """Config editable de la home (app/data/home.json)."""
    try:
        return json.loads((_DATA / "home.json").read_text(encoding="utf-8"))
    except OSError:
        return {}


def meta_pixel_id() -> str:
    """ID del Pixel de Meta (app/data/integraciones.json). Vacío = sin pixel."""
    try:
        data = json.loads((_DATA / "integraciones.json").read_text(encoding="utf-8"))
        return str(data.get("meta_pixel_id") or "").strip()
    except OSError:
        return ""


def meta_pixel_id_2() -> str:
    """ID de un segundo Pixel de Meta (app/data/integraciones.json). Vacío = solo el pixel principal."""
    try:
        data = json.loads((_DATA / "integraciones.json").read_text(encoding="utf-8"))
        return str(data.get("meta_pixel_id_2") or "").strip()
    except OSError:
        return ""


def clarity_id() -> str:
    """Project ID de Microsoft Clarity (app/data/integraciones.json). Vacío = desactivado."""
    try:
        data = json.loads((_DATA / "integraciones.json").read_text(encoding="utf-8"))
        return str(data.get("clarity_id") or "").strip()
    except OSError:
        return ""


# Valores por defecto: el deploy conserva el integraciones.json de producción (se edita desde /admin),
# así que los IDs nuevos del repo no llegan solos. Si el JSON no los trae, se usan estos.
GOOGLE_ADS_ID_DEFECTO = "AW-18621522125"
GOOGLE_ADS_COMPRA_DEFECTO = "AW-18621522125/IBb2COOwyccdEM3Bt69F"


def google_ads_id() -> str:
    """ID de la etiqueta de Google Ads (AW-...) en app/data/integraciones.json. Vacío = desactivado."""
    try:
        data = json.loads((_DATA / "integraciones.json").read_text(encoding="utf-8"))
        return str(data.get("google_ads_id") or GOOGLE_ADS_ID_DEFECTO).strip()
    except OSError:
        return GOOGLE_ADS_ID_DEFECTO


def google_ads_compra() -> str:
    """send_to de la conversión «Compra» de Google Ads (AW-.../etiqueta)."""
    try:
        data = json.loads((_DATA / "integraciones.json").read_text(encoding="utf-8"))
        return str(data.get("google_ads_compra") or GOOGLE_ADS_COMPRA_DEFECTO).strip()
    except OSError:
        return GOOGLE_ADS_COMPRA_DEFECTO


_TAGS = re.compile(r"<[^>]+>")


def anuncio() -> dict:
    """Barra de anuncio superior (site-wide).

    Fuente 1 (preferida): fila de `genericos` con titulo = 'BARRA_ANUNCIO' y activo = 1.
      - texto  -> el aviso (se le quitan las etiquetas HTML)
      - linkMapa -> link opcional; si es "url | texto" se parte en link + link_texto
      Para apagar la barra: activo = 0 en esa fila.
    Fuente 2 (fallback): app/data/home.json, clave "anuncio" {activo, texto, link, link_texto}.
    """
    try:
        with engine_tienda.connect() as cx:
            row = cx.execute(text(
                "SELECT texto, linkMapa FROM genericos "
                "WHERE activo = 1 AND titulo = 'BARRA_ANUNCIO' ORDER BY id LIMIT 1"
            )).first()
    except Exception:
        row = None

    if row and (row.texto or "").strip():
        texto = " ".join(_TAGS.sub(" ", row.texto).split()).strip()
        link, link_texto = (row.linkMapa or "").strip(), ""
        if "|" in link:
            link, link_texto = (p.strip() for p in link.split("|", 1))
        return {"texto": texto, "link": link, "link_texto": link_texto}

    a = home_config().get("anuncio") or {}
    if not a.get("activo") or not (a.get("texto") or "").strip():
        return {}
    return {
        "texto": a["texto"].strip(),
        "link": (a.get("link") or "").strip(),
        "link_texto": (a.get("link_texto") or "").strip(),
    }


def carrusel_home() -> list[dict]:
    """Imágenes del banner de la home ({img, alt}). Editar app/data/carrusel_home.json;
    los archivos van en {IMG_BASE}/carrousel/."""
    try:
        return json.loads((_DATA / "carrusel_home.json").read_text(encoding="utf-8"))
    except OSError:
        return []


def productores() -> list[dict]:
    """Productores/comercializadoras con los que trabaja Más Orgánicos.
    Se edita en app/data/productores.json ({nombre, logo}; logo opcional -> archivo
    en {IMG_BASE}/productores/)."""
    try:
        return json.loads((_DATA / "productores.json").read_text(encoding="utf-8"))
    except OSError:
        return []


def testimonios() -> list[dict]:
    """Reseñas reales para la landing ({texto, nombre, zona}).
    Se edita en app/data/testimonios.json — vacío hasta juntar reseñas reales
    (nunca completar con texto inventado)."""
    try:
        return json.loads((_DATA / "testimonios.json").read_text(encoding="utf-8"))
    except OSError:
        return []


def carrousel() -> list[dict]:
    sql = """SELECT nombreImg, titulo, subtitulo, link, tituloLink
             FROM carrousel WHERE activo = 1 ORDER BY id_imgCarousel"""
    with engine_tienda.connect() as cx:
        return [dict(imagen=r.nombreImg.strip(), titulo=(r.titulo or "").strip(),
                     subtitulo=(r.subtitulo or "").strip(), link=(r.link or "").strip(),
                     titulo_link=(r.tituloLink or "").strip())
                for r in cx.execute(text(sql))]


def avisos(limite: int = 2) -> list[str]:
    """Textos de `genericos` (avisos de la home: feriados, mínimos de envío, etc.)."""
    with engine_tienda.connect() as cx:
        rows = cx.execute(text(
            "SELECT texto FROM genericos WHERE activo = 1 "
            "AND titulo <> 'BARRA_ANUNCIO' ORDER BY id")).all()
    textos = [r.texto.strip() for r in rows if (r.texto or "").strip()]
    return textos[:limite]


def faq() -> list[dict]:
    sql = """
        SELECT p.titulo AS pregunta, r.respuesta AS respuesta
        FROM faq_preguntas p
        JOIN faq_respuestas r ON r.id_faq_pregunta = p.id_faq_pregunta AND r.activo = 1
        WHERE p.activo = 1
        ORDER BY p.orden, p.id_faq_pregunta
    """
    with engine_tienda.connect() as cx:
        return [dict(pregunta=r.pregunta.strip(), respuesta=r.respuesta.strip())
                for r in cx.execute(text(sql))]


def suscribir_newsletter(email: str) -> bool:
    email = (email or "").strip().lower()
    if "@" not in email:
        return False
    try:
        with engine_tienda.begin() as cx:
            cx.execute(text("INSERT IGNORE INTO newsletter (email, activo) VALUES (:e, 1)"),
                       {"e": email})
        return True
    except Exception:
        return False


# --------------------------------------------------------------------------- admin

def barra_anuncio_admin() -> dict:
    """La fila BARRA_ANUNCIO tal cual está (activa o no), para editarla en el
    panel de admin. A diferencia de `anuncio()`, no cae al fallback de
    home.json ni filtra por activo."""
    with engine_tienda.connect() as cx:
        row = cx.execute(text(
            "SELECT id, texto, linkMapa, activo FROM genericos "
            "WHERE titulo = 'BARRA_ANUNCIO' ORDER BY id LIMIT 1"
        )).first()
    if not row:
        return {"id": 0, "texto": "", "link": "", "link_texto": "", "activo": False}
    link, link_texto = (row.linkMapa or "").strip(), ""
    if "|" in link:
        link, link_texto = (p.strip() for p in link.split("|", 1))
    return {"id": row.id, "texto": row.texto or "", "link": link,
            "link_texto": link_texto, "activo": bool(row.activo)}


def guardar_barra_anuncio(texto: str, link: str, link_texto: str, activo: bool) -> None:
    """Crea o actualiza la fila BARRA_ANUNCIO de `genericos`."""
    texto = (texto or "").strip()
    link_val = f"{link.strip()} | {link_texto.strip()}" if link_texto.strip() else link.strip()
    actual = barra_anuncio_admin()
    with engine_tienda.begin() as cx:
        if actual["id"]:
            cx.execute(text(
                "UPDATE genericos SET texto=:t, linkMapa=:l, activo=:a WHERE id=:id"
            ), dict(t=texto, l=link_val, a=1 if activo else 0, id=actual["id"]))
        else:
            cx.execute(text(
                "INSERT INTO genericos (titulo, texto, linkMapa, imagen, video, activo) "
                "VALUES ('BARRA_ANUNCIO', :t, :l, '', '', :a)"
            ), dict(t=texto, l=link_val, a=1 if activo else 0))


def avisos_admin() -> list[dict]:
    """Todos los avisos de `genericos` (activos o no), menos la barra de
    anuncio, para el panel de admin."""
    with engine_tienda.connect() as cx:
        rows = cx.execute(text(
            "SELECT id, texto, activo FROM genericos "
            "WHERE titulo <> 'BARRA_ANUNCIO' ORDER BY id"
        )).all()
    return [{"id": r.id, "texto": r.texto or "", "activo": bool(r.activo)} for r in rows]


def guardar_aviso(id_aviso: int, texto: str, activo: bool) -> None:
    with engine_tienda.begin() as cx:
        cx.execute(text("UPDATE genericos SET texto=:t, activo=:a WHERE id=:id AND titulo <> 'BARRA_ANUNCIO'"),
                   dict(t=(texto or "").strip(), a=1 if activo else 0, id=id_aviso))


def crear_aviso(texto: str) -> None:
    texto = (texto or "").strip()
    if not texto:
        return
    with engine_tienda.begin() as cx:
        cx.execute(text(
            "INSERT INTO genericos (titulo, texto, linkMapa, imagen, video, activo) "
            "VALUES ('', :t, '', '', '', 1)"
        ), {"t": texto})


def guardar_carrusel_home(slides: list[dict]) -> None:
    """Reemplaza app/data/carrusel_home.json entero. `slides` = [{img, alt, link}]."""
    (_DATA / "carrusel_home.json").write_text(
        json.dumps(slides, ensure_ascii=False, indent=2), encoding="utf-8")


def receta_semana() -> dict:
    """Receta de la semana para la tarjeta de la home ({activo, titulo,
    tipo_link, pdf, url}). Editar desde /admin/receta — nunca a mano, el
    campo `pdf` es el nombre del archivo subido en {IMG_BASE}/recetas/."""
    try:
        data = json.loads((_DATA / "receta_semana.json").read_text(encoding="utf-8"))
    except OSError:
        return {}
    if not data.get("activo"):
        return {}
    if not (data.get("titulo") or "").strip():
        return {}
    tipo = data.get("tipo_link") or "pdf"
    if tipo == "pdf" and not (data.get("pdf") or "").strip():
        return {}
    if tipo != "pdf" and not (data.get("url") or "").strip():
        return {}
    return data


def receta_semana_admin() -> dict:
    """Como `receta_semana()`, pero sin filtrar por activo/completo — para
    mostrar el formulario en el panel tal cual está guardado."""
    try:
        return json.loads((_DATA / "receta_semana.json").read_text(encoding="utf-8"))
    except OSError:
        return {"activo": False, "titulo": "", "tipo_link": "pdf", "pdf": "", "url": ""}


def guardar_receta_semana(titulo: str, tipo_link: str, url: str, activo: bool,
                           pdf: str | None = None) -> None:
    """Guarda app/data/receta_semana.json. `pdf` solo se pisa si se subió un
    archivo nuevo (si viene None, se conserva el que ya estaba)."""
    actual = receta_semana_admin()
    data = {
        "activo": bool(activo),
        "titulo": (titulo or "").strip()[:120],
        "tipo_link": tipo_link if tipo_link in ("pdf", "instagram", "blog") else "pdf",
        "pdf": pdf if pdf is not None else actual.get("pdf", ""),
        "url": (url or "").strip(),
    }
    (_DATA / "receta_semana.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def popup_home(destino: str = "tienda") -> dict:
    """Popup de bienvenida de la home ({activo, imagen, alt, link, frecuencia,
    version}). Editar desde /admin/popup. Devuelve vacío si está apagado o
    no hay imagen cargada, o no está habilitado para `destino` ("landing" o
    "tienda") — nunca debe romper la home. `imagen` es el nombre del archivo
    subido en {IMG_BASE}/popup/."""
    try:
        data = json.loads((_DATA / "popup_home.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not data.get("activo") or not (data.get("imagen") or "").strip():
        return {}
    if not data.get("en_landing" if destino == "landing" else "en_tienda", True):
        return {}
    return data


def popup_home_admin() -> dict:
    try:
        return json.loads((_DATA / "popup_home.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"activo": False, "imagen": "", "alt": "", "link": "",
                "frecuencia": "sesion", "version": "",
                "en_landing": True, "en_tienda": True}


def guardar_popup_home(alt: str, link: str, frecuencia: str, activo: bool,
                       imagen: str | None = None, en_landing: bool = True,
                       en_tienda: bool = True) -> None:
    """Guarda app/data/popup_home.json. `imagen` solo se pisa si se subió una
    nueva. `version` cambia en cada guardado, así "una sola vez por persona"
    vuelve a mostrarse cuando se publica un popup nuevo."""
    from datetime import datetime
    actual = popup_home_admin()
    data = {
        "activo": bool(activo),
        "imagen": imagen if imagen is not None else actual.get("imagen", ""),
        "alt": (alt or "").strip()[:160],
        "link": (link or "").strip(),
        "frecuencia": frecuencia if frecuencia in ("sesion", "una_vez", "siempre") else "sesion",
        "version": datetime.now().strftime("%Y%m%d%H%M%S"),
        "en_landing": bool(en_landing),
        "en_tienda": bool(en_tienda),
    }
    (_DATA / "popup_home.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def guardar_meta_pixel_id(valor: str, valor2: str | None = None) -> None:
    ruta = _DATA / "integraciones.json"
    try:
        data = json.loads(ruta.read_text(encoding="utf-8"))
    except OSError:
        data = {}
    data["meta_pixel_id"] = (valor or "").strip()
    if valor2 is not None:
        data["meta_pixel_id_2"] = valor2.strip()
    ruta.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
