# Bitácora del proyecto — tienda

Cronología de decisiones, parámetros y ajustes conversados con Claude Code.
Esto **no** reemplaza al historial de git (ahí están los diffs) — acá queda
el *por qué* y el *qué se decidió*, para no tener que releer toda la
conversación la próxima vez.

---

## 2026-09-24 — Verduras/Frutas mostraban "Agotado"/"Reservar" por error

Adriana pidió revisar por qué Verduras y Frutas seguían mostrando el cartel
"Agotado" y el botón "Reservar" cuando se quedan sin stock, cuando ese aviso
debería ser exclusivo de Granja/Tambo (únicos rubros con reposición real por
proveedor que Adriana consolida a mano).

**Decisión:** `RUBROS_SIN_AVISO_STOCK = {1, 2}` (Verduras, Frutas) en
`catalogo.py` — sin ningún aviso de stock, se muestran siempre como
cualquier producto activo. Solo Granja conserva el cartel/reserva.

---

## 2026-09-24/25 — Analítica: Microsoft Clarity

Pedido: poder ver por qué los clientes nuevos de la tienda recién lanzada
tienen fricción, sin depender de que se logueen.

**Decisión:** se sumó Microsoft Clarity (heatmaps + grabaciones de sesión),
gratis, gatillado solo si la persona acepta el aviso de cookies (mismo gate
que ya usaba el Pixel de Meta). Project ID: `ynmqxyg5i5` (Adriana lo creó
en clarity.microsoft.com, cuenta con su Google adrilazo2008@gmail.com).

---

## 2026-09-25 — Baja de Donweb (masorganicos.online)

Adriana avisó que va a dar de baja el servicio de Donweb (el sitio viejo,
`masorganicos.online`) y subir fotos solo a la tienda nueva de ahora en
más. La base de datos **nunca estuvo** en Donweb (aclaración de Adriana),
solo las fotos de producto y el sitio viejo en sí.

**Verificado:** la tienda nueva no depende de Donweb para nada — las fotos
se sirven desde `masorganicos.com.ar/claude2026/assets/...` (mismo hosting
cPanel). Se encontró que **`stock/app.py` sí subía cada foto a los dos
lados** (tienda nueva + Donweb/Ferozo) — se sacó esa segunda subida para
que no tire error de FTP contra un servidor que ya no existe.

Se agregó filtro `linkify` para que las URLs sueltas en la descripción de
un producto (ej. "más info en https://...") se muestren como links
clickeables en la ficha de producto.

---

## 2026-09-26/27 — Sesión larga + "Vistos recientemente"

Adriana planteó que la tienda no guarda datos sensibles ni de pago, así que
no tiene sentido hacer re-loguear seguido a un cliente que repite compra.
También quería poder personalizar la experiencia de clientes nuevos/
anónimos sin pedirles login.

**Decisiones:**
- Sesión de **2 años** (antes 30 días) — mientras no borre cookies, el
  cliente no vuelve a ver el login.
- Se arrancó a juntar navegación anónima: cookie de sesión con
  `visitante_id` (UUID), tabla `vistas_producto` en la base de la tienda.
  Sección "Vistos recientemente" en home y ficha de producto, para
  anónimos y logueados por igual. Base para, a futuro, sumar "otros
  clientes también vieron esto".

---

## 2026-09-27 — Diagnóstico técnico de Adriana (Clarity + Meta Ads)

Adriana guardó un documento propio (`tienda/# Diagnóstico técnico —
Tienda online.txt`, no versionado) con el análisis de por qué las campañas
de Meta Ads no estaban convirtiendo: 93 add-to-cart, 2-3 pedidos
confirmados. Encontró el error JS `stepCant is not defined` (14,89% de
dead clicks) y que ~57% del tráfico entra por el browser in-app de
Instagram/Facebook.

**Causa real encontrada:** `tienda.js` se cargaba con un `<script>` sin
`defer` al final de cada página (duplicado en 7 templates), mientras que
`htmx.min.js` sí usaba `defer` desde el `<head>`. En conexiones lentas
(típico del webview de Instagram) quedaba una ventana donde el usuario ya
podía tocar los botones pero las funciones todavía no existían.

**Decisiones:**
1. `tienda.js` centralizado en `base.html` con `defer`.
2. Redirect 301 de `http://` a `https://` a nivel app (Clarity mostraba el
   mismo catálogo en los dos esquemas, rompiendo cookies de sesión/carrito
   — no hay `.htaccess` versionado en este repo, Passenger/cPanel).
3. Al tocar "Confirmar pedido" desde el webview de Instagram/Facebook en
   **Android**, se abre la misma URL del checkout en Chrome vía `intent://`
   (con fallback), sin ningún aviso visible. **En iOS no hay forma
   confiable de forzar el navegador externo desde JS** (restricción de
   Apple/WebKit) — se decidió aceptar esa limitación y no hacer nada
   especial ahí.
4. El botón "Detectar" (buscador de dirección) se sacó de adentro del
   formulario de entrega — Adriana confirmó que es la **misma pieza
   reubicada** (no dos features separadas): ahora es una opción colapsada
   ("¿Llegamos a tu zona?") visible **solo para clientes sin sesión
   guardada** — un cliente recurrente ya tiene zona/dirección
   autocompletada desde sus datos guardados.

---

## 2026-09-27/28 — Meta Conversions API (CAPI), server-side

Pedido explícito de Adriana: complementar el Pixel del navegador ("Pixel
PaginaWeb MO") con eventos server-side, porque el webview de Instagram
bloquea cookies y el Pixel solo no registra bien ahí.

**Decisiones:**
- Eventos: `InitiateCheckout` (al entrar a `/checkout`) y `Purchase` (al
  confirmar el pedido).
- Deduplicación con el mismo `event_id` que ya usa la llamada de `fbq()`
  del navegador (el `token` del formulario de checkout para
  InitiateCheckout, `f"purchase-{numero}"` del pedido para Purchase) — así
  Meta reconoce que es un solo evento, no dos.
- Módulo nuevo `app/meta_capi.py`, solo librería estándar (`urllib`), sin
  agregar dependencias nuevas al proyecto.
- Token de acceso (`META_CAPI_TOKEN`) generado por Adriana en Meta Events
  Manager (Pixel PaginaWeb MO → Configuración → Conversions API → Generar
  token de acceso, con Dataset Quality API) — cargado directo en el `.env`
  de producción por cPanel File Manager, nunca en el repo.
- Pendiente: verificar en la pestaña "Test Events" del Events Manager que
  el evento server-side aparece deduplicado contra el del navegador.

---

## 2026-09-28/29 — Landing institucional en masorganicos.com.ar

Planificación larga en la carpeta `C:\MO-IA\Landing` (copy consolidado en
`Landing/COPY-LANDING.md`), después implementación acá. Objetivo de
Adriana: una landing "previa" para tráfico frío (Meta Ads), distinta del
home de catálogo de la tienda, con cada sección empujando a comprar.

**Arquitectura de dominios (aclarado por Adriana):**
- `www.masorganicos.com.ar` → hoy tiene la tienda vieja (ASP.NET,
  `PublicWeb/login`). La landing nueva la reemplaza.
- `www.tienda.masorganicos.com.ar` → esta app (FastAPI), ya en producción,
  es la que recibe todos los CTA de la landing.
- Mismo cPanel/hosting para ambos dominios — se resuelve con un **segundo
  despliegue Git** de este mismo repo a un document root distinto, no un
  proyecto aparte. El código reusa `sitio.py`/plantillas institucionales,
  que hasta ahora existían solo en el working tree, nunca comprometidas a
  git (confirmado al ver `git status`: `sitio.py`, `sitio_base.html`,
  `sitio_nosotros.html`, `blog_*.html`, `_pie.html`, `_pixel_head.html`
  aparecen como `??`, no como `M`).
- Diferenciación de contenido entre los dos despliegues: setting nuevo
  `LANDING_HOME` (`app/config.py`) — si es `true`, la ruta `/` sirve
  `landing.html` en vez de `home.html` (el catálogo). El deploy de
  `masorganicos.com.ar` necesita `LANDING_HOME=true` en su `.env`; el de
  `tienda.masorganicos.com.ar` lo deja en `false`/sin setear.

**9 bloques** (copy completo en `Landing/COPY-LANDING.md`): Hero (eje
frutas/verduras, granja/tambo como plus) → Problemas que resolvemos →
Cara humana (historia real de Adriana y su hermana Clau — diagnóstico de
salud, nodo UTT, heladeras en casa, primer local) → Cómo funciona (online
+ local de Pacheco, único local vigente — Benavidez cierra fin de
sep-2026) → Testimonios → Zona de cobertura → FAQ → Productores → Cierre.

**Decisiones de implementación:**
- Voz de copy regida por `prospección y ventas/MANUAL DE IDENTIDAD
  VERBAL.docx` (mentora cercana, nunca urgencia falsa, nunca "somos los
  mejores") — headline final elegida con Adriana tras descartar 2 rondas
  de opciones más genéricas del rubro.
- Bloque 5 (testimonios) queda **vacío a propósito**
  (`app/data/testimonios.json = []`, función `contenido.testimonios()`) —
  nunca completar con texto inventado; el bloque se oculta solo mientras
  esté vacío (`{% if testimonios %}`).
- Bloque 6 reusa el verificador de zona ya existente (`/envios`,
  `verificador-zona.js`, Leaflet) en vez de reinventar un widget nuevo;
  se agregó un `<details>` con el detalle de zonas/días como respaldo por
  si el geocoder no encuentra la dirección escrita.
- Fotos: banco nuevo en `Marketing/MO - Creativos (10-sep-2026)/otras
  fotos/` (más fresco que el que ya usa el carrusel de la tienda) — 4
  elegidas y copiadas a `_migracion/fotos/landing/` (mismo patrón que
  `/productores`, `/producto`). Detectado: el cartel físico del local dice
  "+Orgánicos" (isologo sin la palabra completa), convive a propósito con
  "Más Orgánicos" en todo lo escrito — no es un error a corregir.
- Pendientes antes de producción: reseñas reales (Bloque 5), foto del
  interior del local, foto de huevos, y que Adriana arme el segundo
  deploy Git en cPanel con su `.env` propio (`LANDING_HOME=true`,
  `URL_WEB`/`URL_TIENDA` apuntando a cada dominio).

---

## 2026-09-30 — Landing: preview local, ajustes de imagen/texto y primer commit

Sesión de revisión de la landing corriendo en local (`LANDING_HOME=true`,
`uvicorn --app-dir` sobre este repo desde `C:\MO-IA\Landing`, ver
`Landing/.claude/launch.json`). Adriana miró el resultado y pidió ajustes
puntuales; quedan aplicados y confirmados en el preview:

- **Hero (Bloque 1) rediseñado a dos columnas** — antes era solo texto
  sobre fondo degradado. Ahora tiene la foto de verduras a contraluz
  (`verduras-luz.jpg`, con tomates en primer plano) al lado del título,
  para que lo primero que se vea sea más atractivo. Esa foto estaba antes
  en el Bloque 3 ("Detrás de cada pedido"); ahí se puso en su lugar
  `hero-canasta.jpg` (una canasta de cosecha que ya estaba guardada sin
  usar). Layout nuevo: clases `.hero-landing`/`.hero-landing-texto`/
  `.hero-landing-img` en `landing.css`, se apila en mobile (`≤640px`).
- **Foto del local (Bloque 3) reemplazada dos veces:**
  1. La original mostraba una botella de yogurt de un proveedor (**La
     Recría**, marca visible) — se sacó porque no tiene sentido mostrar
     marca de un proveedor puntual (pueden cambiar, ver ya documentado
     más abajo en el FAQ del bloque 7).
  2. Reemplazo final: foto que mandó Adriana de la entrada del local
     (cartel "Alimentos Reales" + neón "+Orgánicos", con las flores de
     afuera) — es la que queda.
  - Se agregó también, dentro de la misma tarjeta, un link directo de
    WhatsApp con ícono al **11 2395-8723** (el celu del local), además
    del botón "Escribinos por WhatsApp" que ya estaba más abajo en el
    bloque — clase nueva `.local-whatsapp` en `landing.css`.
- **Texto del origen (Bloque 3, historia)** — a pedido de Adriana, se
  sacó la mención a "mi hermana Clau" de la primera frase ("Empezamos
  con mi hermana Clau, buscando comer mejor..." → "Empezamos, buscando
  comer mejor..."); el resto del párrafo (mención al equipo, "Clau como
  pionera") sigue más abajo sin tocar.
- **Botón "Ir a la tienda" del pie** — antes era un link de texto plano
  en el footer; ahora es un botón verde (misma clase `.btn-grande`) para
  que tenga la misma jerarquía visual que el resto de los CTA.
- **Bug de CSS encontrado y corregido:** el botón "Ir a la tienda" del
  encabezado (`.btn-tienda.btn-grande`) se veía con letra casi negra en
  vez de blanca — la regla `.cab-acc a` (clase+elemento, más específica)
  le ganaba a `.btn-grande` (una sola clase) sin importar el orden en el
  archivo. Se agregó `.cab-acc a.btn-tienda{color:#fff}` en `estilo.css`
  para forzarlo. Este bug es anterior a esta sesión (ya estaba en el nav
  institucional existente), recién se notó ahora al mirar la landing con
  atención.
- **Bug de caché encontrado y corregido:** `_asset_ver()` en `main.py`
  (el `?v=...` que se le pega a CSS/JS para romper caché del navegador)
  sólo miraba `estilo.css`/`tienda.js`/`verificador-zona.js` — no
  `landing.css`, así que un cambio de estilo en la landing no rompía el
  caché y quedaba invisible hasta reiniciar el server. Se agregó
  `landing.css` a esa lista. Además, las `<img>` de la landing no tenían
  ningún parámetro de versión — un cambio de foto (mismo nombre de
  archivo) quedaba cacheado indefinidamente en el navegador aunque el
  archivo en el server ya fuera otro. Se les agregó `?v={{ V }}` a las 4
  imágenes de `landing.html` para que sigan el mismo mecanismo.
- **Primer commit de la landing** — hasta ahora todo esto (`sitio.py`,
  `landing.html` y el resto de las plantillas institucionales) vivía sin
  commitear, según la vieja convención de "sitio institucional pausado,
  sacarlo antes de cada commit". Esa convención queda **obsoleta a partir
  de este commit**: la landing es justamente lo que se va a desplegar en
  `masorganicos.com.ar`, así que `sitio.py`, los globals
  `URL_WEB`/`URL_TIENDA` y las rutas `/nosotros` `/blog` `/blog/{slug}`
  quedan en el repo de forma permanente, no hay que volver a sacarlos.
- **Pendiente para Adriana antes de que esto se vea en producción:**
  1. Las 4 fotos de la landing (`_migracion/fotos/landing/*.jpg`) están
     gitignoradas (igual que el resto de `_migracion/`) — no viajan con
     el commit. Hay que subirlas a mano al mismo host de imágenes que ya
     usan `/productores` y `/producto` (`IMG_BASE_URL` de producción),
     dentro de una carpeta `landing/`.
  2. Armar el segundo deploy Git en cPanel apuntando al document root de
     `masorganicos.com.ar`, con su propio `.env`: `LANDING_HOME=true`,
     `URL_WEB=https://masorganicos.com.ar`,
     `URL_TIENDA_PUBLICA=https://tienda.masorganicos.com.ar` — **ojo con el
     nombre**, el campo en `config.py` es `url_tienda_publica`, no
     `url_tienda` (pydantic-settings arma el nombre de la variable de
     entorno a partir del nombre exacto del campo) — si se pone
     `URL_TIENDA` a secas queda silenciosamente vacío (`extra="ignore"`
     no tira error) y los links "Ir a la tienda" del sitio institucional
     quedan relativos en vez de apuntar al subdominio. Verificado con un
     test rápido de `pydantic_settings.BaseSettings` (más todo lo demás
     que ya tiene el `.env` del deploy de la tienda — DB, WhatsApp, etc.).
  3. Reseñas reales (Bloque 5) y foto del interior/huevos siguen
     pendientes, sin fecha (no bloquean el deploy).

---

## 2026-09-29 — Hotfix: 500 en checkout al no elegir zona (regresión de Meta CAPI)

Una clienta escribió por WhatsApp con el carrito completo y un "código para
contarnos" (`1790689747` — resultó ser el timestamp que genera el handler
de error 500, `app/main.py`). Se bajó `app/logs/errores.log` por cPanel
File Manager y se encontró el traceback exacto a esa hora.

**Causa:** el commit de Meta Conversions API (2026-09-27/28) agregó
`{eventID: token|tojson}` al `fbq('track','InitiateCheckout', ...)` en
`checkout.html`. La rama de `checkout_confirmar()` que muestra "Elegí una
zona de envío" (cuando se confirma sin haber seleccionado zona) reusa ese
mismo template pero **no pasaba `token`** al re-renderizar — Jinja2 no
puede serializar un `Undefined` a JSON, tira `TypeError`, y eso se
capturaba como 500 genérico. Cualquiera que llegara a esa validación
(no eligió zona) se quedaba sin poder cerrar el pedido, sin selección de
producto de por medio — no es un caso raro.

**Fix:** pasar `token` en esa rama (igual que las otras dos), y además
blindar el template con `(token or '')|tojson` para que un problema de
tracking/analítica nunca vuelva a poder tirar abajo el checkout. Verificado
en producción con un POST simulando el caso exacto: `200` con el mensaje de
error en vez de `500`.

**Aprendizaje para la próxima vez que se toque `checkout.html`:** cualquier
variable nueva que se agregue a ese template (sobre todo dentro de un
`|tojson`) tiene que revisarse contra **las tres** ramas que renderizan
ese mismo template en `checkout_confirmar()`, no solo la ruta feliz.

---

## 2026-09-29 — Observación editable en cada línea del carrito

Adriana notó el caso más claro donde molestaba: al "Repetir pedido" desde
"Mi cuenta", las notas del pedido anterior se copian al carrito nuevo (a
propósito, para no perder ese dato) pero quedaban fijas — se mostraban como
texto de solo lectura (`<span class="cl-obs">`), sin forma de corregirlas o
borrarlas sin sacar la línea entera y volver a buscar el producto de cero.

**Fix:** cada línea del carrito tiene ahora su propio `<input>` de
observación (`_carrito_cuerpo.html`), en un `<form>` aparte del de
cantidad pero contra el mismo endpoint (`/carrito/actualizar`) — así
cambiar una no pisa a la otra. `carrito.actualizar()` distingue
`observacion=None` (no tocar, es el caso de las flechas +/- de cantidad)
de un string explícito (cambiarla, incluso a `""` para borrarla).
Verificado en producción: el valor persiste después de recargar la página
desde cero.

---

## 2026-10-01 — Tienda "inteligente": cross-sell real + receta de la semana (en curso)

Adriana quiere que la tienda deje de ser solo catálogo y empiece a vender
más sola: cross-sell/upsell basado en lo que cada visitante mira o compra,
y algún gancho visual (ícono animado) tipo "receta de la semana" para que
abran algo más que el catálogo. Pidió explícitamente **no** pagar un SaaS
de personalización (Nosto, Dynamic Yield, Algolia Recommend, etc.) — son
caros para esta escala y mandarían datos de clientes a un tercero justo
después de independizarnos de Donweb. Se decidió construir todo adentro de
`tienda`, con SQL simple sobre la base propia, sin ML ni librerías nuevas.

**1. Cross-sell real, ya implementado y verificado en datos reales
(28.835 líneas de `transacciones`):** `pedidos.comprados_junto_a(ids)`
calcula, por cada producto del carrito, qué otros productos aparecieron
más veces en el MISMO pedido histórico (`JOIN transacciones` contra sí
misma por `grupo`, excluyendo el mismo producto) — "frecuentemente
comprados juntos", no una lista fija. Ejemplo probado: Zanahorias →
Limones, Tomate perita, Calabaza, Papa, Peras.

Se integró en `/carrito` (`main.py`, `_sugeridos_carrito()`) con esta
prioridad, sin repetir productos entre niveles ni con lo ya en el carrito:
1. `_habituales()` — lo que ESE cliente ya compró antes (si está
   identificado). Ya existía.
2. Cross-sell nuevo — sirve también para visitante anónimo/nuevo sin
   historial propio, porque mira TODO el histórico de pedidos.
3. `catalogo.destacados()` — relleno genérico, solo si todavía falta.

Cacheado por producto individual (`cross:{id}`, TTL 180s) y no por
combinación de carrito completo — a propósito, para que el cache no
crezca sin límite con cada carrito distinto y se reaproveche entre
carritos que compartan productos.

**2. "Receta de la semana", implementada y probada en local (falta
pushear/deployar):** Adriana eligió la Variante A (franja chica, discreta,
arriba del hero) con el ícono de libro (lo balancea con una animación
suave) y el punto naranja que titila — descartó la ollita y otras 2
alternativas que se le mostraron. Arrancamos con el tipo de enlace PDF
(deja preparado Instagram y blog para más adelante; blog queda sin usar
hasta reactivar el sitio institucional, hoy pausado).

Se maneja 100% desde `/admin/receta` (mismo panel con contraseña única que
ya existía, nuevo ítem de menú en `admin_base.html`), sin tocar la base de
datos — mismo patrón que "Avisos"/"Carrusel" (JSON en `app/data/`, ver
`contenido.py` → `receta_semana()` / `receta_semana_admin()` /
`guardar_receta_semana()`). El formulario (`admin_receta.html`) tiene: un
switch "Mostrar la receta de la semana en la home" (si está apagado, o si
falta título/archivo, `receta_semana()` devuelve vacío y la tarjeta no
aparece en ningún lado — guardado como prioridad: nunca romper la home por
un campo a medio cargar), título, selector de tipo de enlace (pdf /
instagram / blog), subida del PDF (reusa `_guardar_archivo()` y
`_dir_imagenes()` que ya usaba el carrusel, ahora contra la subcarpeta
`recetas/`) y un campo de URL para Instagram/blog.

La tarjeta vive en `home.html` justo después del hero (`.receta-semana` en
`estilo.css`), con el ícono de libro, el punto naranja animado (`rsPunto`,
`prefers-reduced-motion` respetado) y el texto de la acción cambia solo
según `tipo_link` ("Descargar PDF" vs "Ver en Instagram"). Probado en
local con un PDF real subido a mano: el switch prende/apaga la tarjeta
correctamente y el link resuelve bien contra `{IMG_BASE}/recetas/`.

Detalle técnico que vale la pena recordar: la home real de la tienda
(`home.html`, donde vive esta tarjeta) solo se ve cuando
`LANDING_HOME=false` — con `true` (como está hoy en el `.env` local, igual
que en el dominio `masorganicos.com.ar`), `/` sirve `landing.html` en su
lugar y esta tarjeta no se renderiza ahí. Para probarla en local hubo que
apagar `LANDING_HOME` temporalmente. En producción esto se ve en el
deploy de la tienda propiamente dicha (`tienda.masorganicos.com.ar`), no
en la landing institucional.

---

## Convención adoptada (2026-09-28): esta bitácora

Adriana armó la skill `bitacora-proyecto-code` desde Cowork (vive del lado
de claude.ai, no la reconoce el `Skill` tool de Claude Code en este
entorno) para que **todos** sus proyectos con Claude Code mantengan un
`BITACORA.md` así: cronología de decisiones/parámetros/ajustes
conversados, no diffs de código. Replicar este mismo criterio (archivo
`BITACORA.md` en la raíz) en `conectar`, `dashboard`, `finanzas` y `stock`
a medida que se trabaje en cada uno.

---

## 2026-10-01 — Incidente: la tienda entera cayó al deployar (no fue el cross-sell/receta)

Al deployar el commit de cross-sell + receta de la semana, la tienda
quedó totalmente caída (Passenger: "Web application could not be
started") en `tienda.masorganicos.com.ar` — no solo la pantalla nueva,
**todo el sitio**, incluido el catálogo. Diagnóstico completo, para que
quede claro que no fue el feature nuevo:

**Causa real:** el commit `25b5599` ("Landing institucional", de otra
sesión/actividad, 2026-09-30) agregó `import markdown` a nivel de módulo
en `app/sitio.py` (lo usa el blog para convertir `.md` a HTML) y sumó
`markdown==3.7` a `requirements.txt`. Pero `.cpanel.yml` **no corre
`pip install`** en el deploy (solo copia `app/`, `passenger_wsgi.py` y
`requirements.txt`) — así que ese paquete nunca se instaló en el
virtualenv de producción. Nadie lo notó porque nadie había vuelto a
deployar desde el 29/09 (último commit probado: `090c757`) hasta hoy: mi
deploy fue el primero en traer `25b5599`, y como `main.py` importa
`sitio` incondicionalmente, el `ModuleNotFoundError` reventó el arranque
de **toda** la app, no solo del blog.

**Cómo se encontró:** `passenger_wsgi.py` ya tenía (de antes, commit
`ad57bdb`) un `try/except` que escribe el traceback real en
`$DEPLOYPATH/startup_error.log` cuando falla el arranque — muy útil
porque Passenger normalmente solo muestra una pantalla genérica "algo
salió mal" sin detalle. Se leyó ese archivo vía la API `UAPI
Fileman::get_file_content` (`fetch` desde la consola del navegador ya
logueado en cPanel) cuando la navegación manual por el File Manager
resultó demasiado inestable para encontrar el archivo a tiempo.

**Secuencia de la resolución (todo vía cPanel Git Version Control, Update
from Remote + Deploy HEAD Commit):**
1. Revert del commit de cross-sell/receta (`0c63020`) ante la duda inicial
   — PERO el sitio siguió caído después de deployar el revert, lo que
   probó que el feature nuevo no era la causa.
2. Encontrado el `ModuleNotFoundError` real en `startup_error.log`.
3. Hotfix (`517d785`): el `import markdown` se movió de nivel de módulo
   a adentro de `sitio._parsear()` — así, si el paquete falta, solo
   falla `/blog` al pedirse, no el arranque de toda la tienda. Se
   re-aplicó el revert del revert (cross-sell + receta quedaron activos).
4. Verificado en producción: home, `/carrito` y `/admin/receta` responden
   bien.

**Lección para el ecosistema:** cualquier commit que agregue una
dependencia nueva a `requirements.txt` de `tienda` necesita, además del
deploy de Git, un `pip install -r requirements.txt` manual en el
virtualenv de producción — `.cpanel.yml` no lo hacía solo.

**Fix permanente (commit `f095093`):** se agregó al `.cpanel.yml` una
tarea que corre
`/home3/iebbbhrt/virtualenv/public_html/claude2026/tienda/3.11/bin/pip install -r $DEPLOYPATH/requirements.txt`
en cada deploy, para que esto no se repita — se confirmó que ese es el
`pip` real del virtualenv de producción (encontrado vía `UAPI
Fileman::list_files`, sin necesitar SSH). Ya está pusheado a GitHub.

**Pendiente — el pull de este último commit quedó trabado en cPanel:**
"Update from Remote" trajo bien los commits anteriores (desde el
incidente hasta `517d785`), pero a partir de ahí `refs/remotes/origin/main`
en el repo de cPanel sí avanzó hasta `f095093` (confirmado leyendo
`.git/FETCH_HEAD` y `.git/refs/remotes/origin/main` directo por
`UAPI Fileman::get_file_content`), **pero `refs/heads/main` (la rama
local que de verdad se deploya) se quedó pisada en `517d785`** pese a
varios reintentos, tanto por la UI como llamando directo a
`execute/VersionControl/update`. No se pudo determinar la causa exacta
sin acceso a shell/SSH (podría ser un conflicto local en el working copy
del repo de cPanel). **La tienda sigue funcionando bien igual** — el
`pip install` nuevo todavía no se aplicó, pero tampoco hace falta: hoy
`/blog` simplemente da 500 si se lo pide (ver fix de `sitio.py` arriba),
sin afectar el resto del sitio. Para terminar esto: la próxima vez que
alguien entre a cPanel → Git Version Control → tienda → Pull or Deploy,
probar "Update from Remote" de nuevo (puede que ya funcione solo) y
recién ahí "Deploy HEAD Commit"; si sigue sin avanzar, revisar con SSH
si el working copy del repo en `/home3/iebbbhrt/repositories/tienda`
tiene cambios locales sin commitear que bloqueen el fast-forward.

---

## 2026-10-01 — Deploy trabado resuelto + landing activada en producción

Cierre de los dos pendientes de la sección anterior, mismo día.

**Deploy trabado:** se resolvió solo, reintentando "Update from Remote" +
"Deploy HEAD Commit" desde la pantalla de manage del repo (`Git Version
Control → tienda → Pull or Deploy`) — como ya se sospechaba, bastaba con
reintentar. `refs/heads/main` avanzó hasta `1e3ba07` y el deploy corrió el
`pip install` nuevo del `.cpanel.yml` sin errores. Confirmado que
`markdown` quedó instalado en el virtualenv de producción: `/blog` dejó
de dar 500 y ahora lista las notas correctamente.

**Landing activada en `tienda.masorganicos.com.ar` (que es donde apunta
`masorganicos.com.ar` desde el incidente del 2026-09-30):** se agregó
`LANDING_HOME=true` al `.env` de producción (no está en git — vive solo
en el servidor, a propósito, como el resto de credenciales de ese
archivo). Se usó el editor de código de cPanel File Manager (no una
escritura ciega por API) para no arriesgar los secrets ya presentes en
el archivo. Nota para la próxima vez: el toolbar de File Manager tiene
"Editar" y "Permisos" muy pegados — conviene seleccionar el archivo y
usar el buscador de elementos antes de clickear por coordenadas, porque
un click mal calculado abre "Cambiar permisos" en vez del editor.

Como Passenger solo lee `.env` al arrancar el proceso, hubo que forzar un
reinicio tocando `tmp/restart.txt` (mismo mecanismo que usa el propio
`.cpanel.yml` en cada deploy) — un primer intento de "guardar sin
cambios" no alcanzó (el editor no sube el archivo si no detecta contenido
distinto), hubo que efectivamente cambiar el contenido para que el mtime
se actualizara.

Verificado en producción: `/` muestra la landing con el botón "Ir a la
tienda", `/catalogo` y el resto de la tienda siguen funcionando sin
cambios (el toggle `LANDING_HOME` solo afecta la home).

---

## 2026-10-01 — Popup de bienvenida administrable + campos del panel más grandes

Pedido de Adriana: una imagen/propaganda al entrar que el cliente cierra con
una X, activable o no desde el panel.

**Decisiones:**
- Mismo patrón que Receta/Avisos: JSON en `app/data/popup_home.json`, sin
  tocar la base. Se maneja desde `/admin/popup`.
- Solo imagen (sin video por ahora). Se sube a `{IMG_BASE}/popup/`. Link
  opcional al tocarla.
- Se activa/apaga con un switch general, y con dos casillas se elige dónde
  sale: **landing** (`masorganicos.com.ar`) y/o **home de la tienda**. Ojo:
  mientras producción tenga `LANDING_HOME=true`, la home del catálogo no se
  ve en `/`, así que ahí hay que tildar "landing".
- Frecuencia: una vez por visita (default, `sessionStorage`), una sola vez
  por persona (`localStorage`; cada guardado cambia `version`, así un popup
  nuevo vuelve a salir) o cada vez.
- Se muestra recién cuando la imagen cargó (nunca un popup vacío); cierra
  con X, click afuera o Esc. Apagado/sin imagen → no se renderiza nada.
- Parcial `_popup.html`, incluido en `home.html` y `landing.html`.

**Panel:** los inputs/textarea/select del admin no tenían estilo (tamaño
mínimo del navegador). Se agregó CSS en `admin_base.html`: ancho completo
(máx. 640px), más relleno, textarea alto y redimensionable. Afecta a todas
las pantallas del admin salvo la tabla de Zonas.

**Aprendizaje de testing local:** el server del puerto 8010 (con `--reload`)
vigilaba otra carpeta y no recargaba cambios de este repo; y el `.env` local
tiene `LANDING_HOME=true`, así que para ver la home de la tienda hay que
correr con `LANDING_HOME=false`.

---

## 2026-10-02 — Fix: tienda.masorganicos.com.ar mostraba la landing

Adriana notó que `tienda.masorganicos.com.ar` (y `www.tienda.…`) llevaba a la
landing en vez de a la tienda. **Causa:** el 2026-10-01 se puso
`LANDING_HOME=true` en el `.env` de producción para que `masorganicos.com.ar`
muestre la landing, pero landing y tienda comparten el mismo despliegue y el
mismo `.env`, así que el interruptor afectaba a los dos dominios.

**Fix:** `home()` en `main.py` ahora sirve la landing solo si
`LANDING_HOME=true` **y** el host no empieza con `tienda.` / `www.tienda.`.
Sin cambios de `.env`. Probado con curl y distintos `Host`. Consecuencia
buena: la casilla "En la home de la tienda" del popup ahora sí se ve en
producción.

---

## 2026-10-02 — Landing en su propio dominio (masorganicos.com.ar) + deploy que no pisa el panel

Adriana eligió que `masorganicos.com.ar` muestre la landing y `tienda.*` la
tienda. **Hallazgo en cPanel:** `masorganicos.com.ar` (document root
`public_html`) ya tenía una app Passenger propia en
`public_html/claude2026/landing` (con `.env` correcto: `LANDING_HOME=true`,
`URL_WEB`, `URL_TIENDA_PUBLICA`, token CAPI) pero con una copia VIEJA del
código (sin `sitio.py` ni la landing nueva), y una regla en
`public_html/.htaccess` (`RewriteRule ^/?$ … tienda…`) que redirigía la raíz a
`tienda.*`. Por eso la landing "se veía" solo porque ese redirect caía en
tienda con `LANDING_HOME=true` (ver fix del mismo día en `main.py`).

**Cambios:**
- `.cpanel.yml` ahora despliega a **las dos apps** (tienda y landing) con un
  script compartido `deploy/desplegar.sh <carpeta> <pip>`.
- El script **respalda y restaura los JSON editables desde /admin**
  (`carrusel_home`, `home`, `integraciones`, `receta_semana`, `popup_home`):
  antes, cada deploy los pisaba con la copia del repo (habría apagado el popup
  y la receta en cada deploy). El resto de `app/data/` sí se actualiza.
- **Hecho (2026-10-02, con autorización de Adriana):** se sacaron de
  `public_html/.htaccess` las dos líneas (`RewriteCond %{HTTP_HOST} ^.*$` +
  `RewriteRule ^/?$ … tienda…`) que redirigían la raíz de `masorganicos.com.ar`
  a `tienda.*`. Respaldo del archivo original: `public_html/.htaccess.bak-redirect`.
  Verificado: `masorganicos.com.ar/` sirve la landing sin redirigir. **Ojo:**
  el 301 viejo queda cacheado en navegadores que ya lo vieron (hay que probar
  con otra URL, ej. `/?x=1`, o ventana privada).

---

## 2026-10-03 — Reservas automáticas para proveedores marcados "siempre reservar"

**Pedido (Adriana):** leche y yogures de cabra y de la recría se piden para la
entrega fresca de la próxima semana, pero si el producto tiene stock la tienda
no generaba fila en `reservas` (solo lo hacía para Granja agotado). Caso
concreto: Claudia Balcaza pidió un yogur natural con stock y había que
tratarlo como reserva igual.

**Decisión:** transparente para el cliente (lo agrega al carrito y compra
normal, sin cartel "Agotado" ni botón "Reservar"); internamente se registra
igual que cualquier reserva. Se marca **por proveedor** (más fácil que por
producto).

**Cómo quedó:**
- Tabla `reservas_proveedores (proveedor_codigo)` en el ERP, creada y
  administrada desde `conectar` (pantalla Reservas). Si no existe todavía, la
  tienda asume que no hay ninguno marcado (no rompe nada).
- `reservas.productos_reserva_siempre()` trae los ids de producto de esos
  proveedores (join `mprimas.Proveedor`), con cache de 60 s para no consultar
  la base en cada línea del carrito; `es_reserva_siempre(id)`.
- `catalogo.es_reserva(producto)` = (agotado y Granja) **o** proveedor
  marcado. Reemplaza la condición vieja en los tres lugares donde se decidía:
  `pedidos.agregar_item` (editar un pedido), y en `main.py` tanto la marca de
  la observación de cada línea como el loop que llama a `reservas.crear`
  al confirmar el checkout.
- La observación de la línea queda "RESERVA (entrega próxima del proveedor)"
  cuando hay stock (`TEXTO_RESERVA_PROXIMA_ENTREGA`), distinta de "RESERVA
  (sin stock, encargar a proveedor)", para que en la comanda/VB6 no diga que
  falta stock cuando no es así.
- Un fallo al crear la reserva sigue sin romper el checkout (queda en
  `errores.log`, igual que antes).

**Ojo:** requiere deploy manual por cPanel, y que Adriana marque los
proveedores en `conectar`. Los pedidos hechos antes no se reservan solos.
**Sin probar contra la base real** al momento de escribir esto.

## 2026-10-04 — Combos/bolsones con plantilla: sin cartel de stock

Los artículos que tienen plantilla de composición (tabla `combo_componentes` del
ERP, la mantiene `stock`: bolsones, combo ensalada, etc. — hoy 9) **se arman al
momento de la venta**, así que no tienen stock propio y nunca mostraban un
número útil. Adriana pidió que no muestren "Pocas unidades" ni "Agotado": están
disponibles o no (según `Activo` / `noweb`), nada más.

- `catalogo.Producto.es_combo` (se marca al cargar el catálogo con
  `_codigos_combo()`); `agotado` y `poco_stock` dan siempre falso para combos y
  `_filtrar_por_stock` no los saca de la tienda aunque su stock sea 0, sea cual
  sea su rubro (antes dependía de que fueran de Verduras/Frutas).
- Si falla la consulta de `combo_componentes`, la tienda se comporta como antes.
- Verificado con el catálogo real: los 9 combos salen con `agotado=False` y
  `poco_stock=False`.
- Deploy manual en cPanel (Update from Remote + Deploy HEAD Commit).

## 2026-10-05 — Cambios a partir del informe de Clarity (25/9–4/10)

Informe armado con Cowork (~100 sesiones con carrito + 11 grabaciones).
Resuelto en código:
- **Carrito +/−:** antes cada clic hacía `form.submit()` (recarga completa; con
  red lenta los clics parecían muertos). Ahora `stepCarrito` espera 450 ms tras
  el último clic y manda UN pedido por HTMX; `/carrito/actualizar` y
  `/carrito/quitar` devuelven badge + cuerpo del carrito por OOB (sin recarga).
  Verificado: 5 clics rápidos → cantidad 6, sin recarga de página.
- **Tarjeta:** el texto de detalle (cortado con "…") ahora es un link a la ficha.
- **Host único:** el redirect 301 ahora cubre `www.tienda.*` → `tienda.*`
  (además de http → https, que ya estaba). Pendiente confirmar en producción
  que carrito/sesión persisten tras el redirect.
- **Navegador interno de Instagram/Facebook:** aviso arriba ("abrí en
  Chrome/Safari"), cerrable; en Android el checkout ya escapaba a Chrome.
- **Búsqueda sin resultado:** si el producto existe pero está sin stock → "Agotado
  hoy: …" + botón de WhatsApp; si no existe, mensaje + WhatsApp. Los términos
  quedan en la tabla nueva `busquedas_sin_resultado` (`termino`, `agotado`,
  `creado_en`; se crea sola).
- **Clarity:** `?interno=1` marca el navegador como visita interna (tag
  `visita=interna`; `?interno=0` lo quita); eventos `agregar_al_carrito` y
  `pedido_confirmado` (en `/checkout/ok`, no en modo prueba). Solo si la persona
  aceptó cookies (igual que antes).
No tocado (decisión de Adriana / investigación): costo de envío antes del
carrito, pantalla de zonas (alguien cargó datos dos veces), recarga cada ~5 min
(no se encontró ningún `setInterval`/refresh en la tienda; hipótesis: pestaña en
segundo plano o extensión), pedido completo de prueba dentro de Instagram.

### 2026-10-05 (después) — "¿Cuánto sale el envío a tu zona?"
Idea de Adriana para el punto de costo de envío: link chico debajo de "Agregar
al carrito" (ficha de producto) y en el resumen del carrito. Abre un campo para
barrio/dirección; detecta la zona (barrios conocidos → si no, geocodificación +
polígonos, igual que el checkout) y muestra precio a coordinar, precio el día de
reparto, envío gratis desde, compra mínima, todo de la tabla `zonas`
(`/envios/zonas.json`). Si no la encuentra: link a `/envios` (lista de zonas y
valores) y a WhatsApp. Recuerda la zona en el navegador (`mo-zona`). Evento
Clarity `consulta_envio_abrir`. Probado en local: Nordelta (barrio), Vicente
López (geocodificada) y dirección inexistente (cae al mensaje de ayuda).

### 2026-10-05 (más tarde) — Fix: zona mal detectada ("pacheco" → CABA Norte)
Causas encontradas probando "pacheco" en la consulta de envío:
1. Nominatim tomaba "pacheco" como la calle homónima de Villa Urquiza (CABA).
2. **Polígonos superpuestos:** el de "Pacheco" está dentro del grande de "Don
   Torcuato" y el código tomaba el *primero* que contenía el punto. Ahora gana el
   de menor área (`zonaMasEspecifica` en `tienda.js`; mismo criterio en
   `verificador-zona.js`, /envios y landing). Corrige también el checkout.
Reglas de la consulta de envío: 1) barrio conocido (`barrios.json`); 2) texto que
coincide con título de zona(s) — si hay varias (Pacheco / Pacheco Barrios
Privados) se listan todas; 3) con número de altura se geocodifica; 4) sin número
y sin coincidencia NO se geocodifica (devuelve el centro del partido, zona
arbitraria) y se pide calle y altura.
Pendiente: `zonas.geojson` solo trae 10 polígonos de 17 zonas (faltan, p. ej., la
13 Martínez/Olivos/Vicente López y la 5 Nordelta): esas zonas solo se detectan
por barrio/título; direcciones de Vicente López caen en "Virreyes, Beccar, San
Isidro".

### 2026-10-05 (noche) — `barrios.json` ampliado (localidades + barrios privados de Pacheco)
Idea de Adriana: resolver primero por la tabla de barrios y recién después por
el mapa. Quedó así (consulta de envío y checkout): 1) `barrios.json`, 2) título
de zona, 3) mapa solo con altura. `barrioCoincidente()` en `tienda.js`: sin
tildes, gana la coincidencia más larga, soporta `excluir` (ej. "tigre" no vale si
dice "pacheco"). Entradas nuevas (26 → 46): Benavidez/Maschwitz → 7; Garín/
Tortuguitas/Ricardo Rojas → 8; Dique Luján → 9; Tigre/San Fernando → 4; Martínez/
Olivos/Vicente López → 13; barrios privados de Pacheco → 2 (Pacheco Golf Club,
Santa Bárbara, Talar del Lago 1 y 2, Barrancas de Santa María y San José, Solares
del Talar, Laguna del Sol). **Cambio:** "Santa Bárbara" pasó de zona 5 (Nordelta) a
2 por pedido de Adriana. "Talar del Lago" a secas sigue en zona 17.
"Talar" solo → muestra Talar y Talar (cercano al local).

### 2026-10-05 — Búsquedas sin resultado con cliente
`registrar_busqueda_sin_resultado` guarda también, si hay cliente logueado,
`user_id`, `cliente_codigo`, `nombre` y `telefono` (columnas agregadas con ALTER
la primera vez). Se lee desde `conectar` → "Búsquedas sin resultado".

### 2026-10-05 — Registro de accesos de clientes logueados
Nuevo `app/accesos.py` + tabla `accesos_clientes` (`fecha`, `user_id`, `primera`,
`ultima`, `paginas`; PK fecha+user_id). Se llama desde `render()` (páginas GET
completas, no HTMX) con el cliente de la sesión; escribe en un hilo aparte y
traga cualquier error (nunca demora ni rompe una página). Se ignoran visitas con
cookie `mo_interno=1` (la pone `tienda.js` al entrar con `?interno=1`; `?interno=0`
la saca). Se lee desde `conectar` → "Accesos a la tienda".

### 2026-10-05 — Contador de visitantes anónimos
`accesos.py` ahora también escribe `accesos_visitantes` (`fecha`, `visitante_id` =
UUID de la cookie de sesión, `logueado`, `primera`, `ultima`, `paginas`). Un
dispositivo es "anónimo" ese día si nunca inició sesión (`logueado` = GREATEST).
Por dispositivo, no por persona. Se descartan robots (user-agent), visitas HTMX e
internas (`mo_interno=1`). Lo muestra `conectar` → "Accesos a la tienda" (totales
y desglose por día).

### 2026-10-05 (prueba real desde Instagram, Android)
Adriana probó un pedido completo en el navegador interno de Instagram (Android).
Hallazgos y arreglos:
1. **El escape forzado a Chrome al confirmar era dañino:** Instagram muestra "Estás
   saliendo de nuestra app", el botón quedaba en "Enviando…" (el `onsubmit` inline lo
   deshabilita antes de que corra el JS), y al continuar abría Chrome con otra sesión
   (cookies separadas; cayó en el cliente SBREDES) y sin carrito. **Se eliminó**
   `escaparSiEsWebviewMeta()`: ahora el pedido se hace dentro de Instagram (que es la
   prueba que faltaba) y el aviso del banner queda como sugerencia. Además
   `pageshow` destraba el botón si se vuelve a la página.
2. **Se podía confirmar un envío sin calle ni barrio:** ahora el servidor lo rechaza
   ("…completá la calle o el barrio"; alcanza con uno de los dos, la altura no es obligatoria). Había quedado guardada una dirección vacía
   (user 4530, ADRIANA LAZO) que el checkout mostraba como "dirección guardada"
   vacía: `clientes.direcciones()` ahora ignora las direcciones sin calle ni barrio.
3. **Consulta de envío para clientes logueados:** si el cliente tiene dirección guardada
   con zona, se muestra directamente el costo de SU zona y el botón pasa a "¿Enviás a
   otra dirección?" (`zona_cliente()` en `main.py`).
Pendiente: repetir la prueba completa dentro de Instagram con estos cambios.
Decisión (Adriana): el costo de envío de un cliente logueado con zona guardada se
muestra SOLO en el carrito; en las fichas de producto la consulta aparece únicamente
para quien no está logueado o no tiene zona guardada.

### 2026-10-05 — Email como contacto de respaldo
Pedido de Adriana: un cliente real dejó un teléfono por el que no se pudo contactar
por WhatsApp y no había otra vía. El campo de email ya existía pero era opcional y
decía "para enviarte el resumen" (la tienda no manda resúmenes) y, vacío, se grababa
un email falso `sinmail_<tel>@masorganicos.local` (6 usuarios hoy; 2 pedidos del
05/10). Ahora: etiqueta "Email (opcional)" + aviso "lo usamos solo si no logramos
comunicarnos con vos por WhatsApp"; un cliente reconocido cuyo email falte o sea
`sinmail*` ve el campo (visible) en vez del hidden; el sugerido no precarga el falso.
Sigue siendo opcional a propósito (no frenar pedidos).

### 2026-10-05 (noche) — Prueba completa en Instagram: OK (pedido #22330)
Pedido #22330 hecho de punta a punta dentro del navegador de Instagram (Android):
cliente 4530, zona Pacheco, envío "el día" $1.500, dirección Zapiola 1422. Quedó
oculto como prueba (`status=2, activo=0`, sin borrar). De la prueba salieron dos
mejoras: 1) el aviso de "falta dirección" aparecía arriba de la página y la persona
no lo veía → ahora `confirmarCheckout()` valida zona y calle/barrio en el
navegador y muestra el aviso pegado al botón (el servidor sigue validando);
2) el desplegable de zona mostraba "Título — envío $X" largo y confuso en el celular →
ahora solo el nombre de la zona (el costo ya se ve en el resumen al elegirla); los
títulos cortados por el `varchar(45)` (p. ej. "CABA Norte (Devoto, Villa del
Parque, Villa C") se muestran sin el paréntesis abierto (`zonas._titulo_limpio`).

## Pendientes (a 2026-10-06) — recordárselos a Adriana al retomar la tienda
1. **Pantalla de seguimiento del embudo (Clarity)**: visita → ficha → agregar → carrito →
   checkout → pedido confirmado, por origen (UTM) y sin visitas internas. Piezas listas:
   eventos de Clarity, `accesos_clientes`, `accesos_visitantes`, `busquedas_sin_resultado`.
   Ella quiere hacerla, "no hoy".
2. **Polígonos de zonas** (faltan 9 de 17): lo deja para más adelante; hoy se resuelve por
   `barrios.json` y por el polígono más chico.
3. Error `postMessage` de Clarity: sin investigar.
(Hecho 2026-10-06: eliminada la ficha de prueba duplicada `PRUEBA Web Nueva`, user 3975.)

### 2026-10-06 — Pedido con líneas "fantasma" en el VB6 (#22318)
Una clienta editó su pedido ya hecho y sacó 6 productos; ella veía 12 y a Adriana
le llegaron 18. Causa: la tienda "sacaba" una línea con `transacciones.activo = 0`,
pero **el VB6 baja todas las líneas de `transacciones` sin mirar `activo`** (la tienda
y `conectar` sí lo filtran). Arreglo: sacar una línea ahora la **archiva y la borra**
(`pedidos.quitar_item` → tabla `transacciones_quitadas`: id, grupo, producto, cantidad,
precio, observación, creada_en, quitada_en). Se limpiaron los pedidos Nuevos pendientes
(#22326: 3 líneas). Mismo cambio en `conectar` (`preparacion_guardar`). Pedidos ya
bajados al VB6 quedan como estaban: #22318 (había que sacar a mano en Visual:
Espinaca 1, Boniato 0,5, Bananas 0,75, Manzana roja PINK 0,75, Leche entera La Recría
1, Yogur Skyr Natural Noma 1) y #22258 (28/9, ya facturado, 3 líneas).
Además: un producto que ya no se muestra en la tienda (sin stock/oculto) aparecía como
"Producto #6990" en el pedido de la clienta; ahora muestra el nombre real
(`catalogo.nombres_por_id`).
Pendiente a futuro (no se tocó): las vistas `pedidosWebMO` (total de la grilla) y
`productoPedido` también suman líneas sin filtrar `activo`; ya no importa mientras
nunca queden líneas con `activo = 0`.

## 2026-10-07 - Checkout: la localidad es obligatoria para envios
Si se elige envio y la localidad esta vacia o es solo provincia/pais ("Buenos Aires Argentina"), el checkout vuelve con el mensaje "Para el envio necesitamos tu localidad". Motivo: pedidos con localidad basura (autocompletado) que salian asi en el ticket y en el ERP. Requiere deploy manual en cPanel.

## 2026-10-10 - Landing para Meta Ads: eventos, UTM y atribución de pedidos
Landing lista para tráfico pago: `fbq` Lead (enlaces a la tienda) y ClickWhatsApp (enlaces a wa.me); cookie `_fbc` desde `fbclid` en `.masorganicos.com.ar` (solo con consentimiento); consentimiento de cookies compartido landing↔tienda en la cookie `mo-cookies` del dominio raíz (`static/js/consentimiento.js`); cartel de cookies compacto en celular y popup que espera a que se elija; hero sin el bug de alto en celular; pedido mínimo de envío visible; texto "Más de 1.200 familias compran con nosotros" en landing, home y Quiénes somos.
Atribución: los enlaces de la landing a la tienda llevan `utm_source/medium/campaign/content` y `fbclid` (`static/js/seguimiento-meta.js`). `app/atribucion.py` los guarda en la sesión al entrar a la tienda y `/checkout/confirmar` los graba en `grupos` (columnas nuevas `utm_source`, `utm_medium`, `utm_campaign`, `utm_content`, `fbclid`, creadas solas). Es "último anuncio de la sesión", vale 30 días, y no pisa una atribución ya grabada. Pedidos anteriores al 10/10/2026 no tienen dato. `conectar` → Pedidos web muestra la columna "Anuncio".

## 2026-10-19 — Reserva fija + pedido web: ya no se duplica la reserva (caso Rocío Andrada, leche entera)
- Problema: Rocío tiene una reserva fija semanal de leche entera (regla en `reservas_recurrentes`, la administra `conectar`) y, al pedir la leche por la web, `reservas.crear()` sumaba **otra** reserva (origen `tienda`) además de la fija: en Reservas aparecía como si pidiera dos.
- Ahora (`app/reservas.py`, `crear`): si el cliente tiene una regla fija activa para ese producto (se busca por cliente ERP y, si el pedido no lo tiene vinculado, por teléfono), el pedido **no suma una reserva más**:
  - si ya existe la reserva de la semana de esa regla (generada por el job de los sábados, abierta —pendiente o encargada— y sin pedido asignado, de los últimos 8 días) se la **vincula al pedido** (`pedido_grupo_id`): queda «dentro del pedido» y la comanda no la repite en «tiene reservado». Si pide más cantidad que la fija, solo se crea una reserva normal por lo que excede;
  - si todavía no existe (el pedido se hizo antes de que corriera el job o ya la usó otro pedido), la reserva que crea el pedido queda **marcada con `regla_recurrente_id`**, así el job del sábado ve una reserva de la regla de los últimos 6 días y no genera otra encima.
  Sin regla fija, todo igual que antes; si las tablas/columnas de las reservas fijas no existen o fallan, se comporta como antes (nunca rompe el checkout).
- Datos: en producción la reserva 372 (pedido 22448, pendiente) se marcó con `regla_recurrente_id = 24`; era el único caso de reglas activas con dos reservas abiertas del mismo producto.
- Probado contra copias de las dos tablas: fija existente y pide 1 (se vincula, no se crea otra), pide 2 (se vincula y se crea 1 por el excedente), no hay fija de la semana (queda marcada como de la regla), la fija ya atada a otro pedido, producto sin regla (normal) y cliente sin ERP con el mismo teléfono. **Falta desplegar a cPanel** (deploy manual desde el Chrome de Adriana).

## 2026-10-19 — Encuesta «¿Cómo nos conociste?» en el pedido enviado
- Pedido de Adriana: saber de dónde llegan los clientes nuevos (los UTM de `grupos` solo cubren anuncios de Meta; esto cubre orgánico, recomendación, Google).
- `app/encuesta.py` + `checkout_ok.html`: tras confirmar, en «Pedido recibido» aparece (a los 1,2 s) un cartel con Instagram / Facebook / Me recomendaron / Google / Otro (texto corto opcional) y «Ahora no». Cerrar (×, Escape, tocar afuera, «Ahora no») graba `omitido` y no se vuelve a preguntar. Se guarda por `fetch` en segundo plano (`POST /checkout/encuesta`), que siempre responde 200: nunca frena el pedido ni toca el token anti-duplicados.
- Criterio de **cliente nuevo** (`encuesta.debe_preguntar`): ese pedido es el primero (ningún `grupos` anterior `activo=1` del mismo usuario) y, si `users.cliente_codigo` existe, ningún FC/PT previo en `cptescli` (alguien que ya compraba en el local no es «nuevo»). Nunca en modo simulado. Cualquier error → no se muestra.
- Tabla nueva `como_nos_conocio` (`user_id` UNIQUE, `cliente_codigo`, `grupo_id`, `respuesta`, `texto`, `creado_en`), se crea sola. `respuesta`: instagram|facebook|recomendacion|google|otro|omitido.
- Probado contra la tienda local con un usuario y pedido de prueba (borrados al final): aparece el cartel, graba una sola vez, la segunda respuesta no pisa. **Falta desplegar a cPanel** (deploy manual, pedir confirmación).

### 2026-10-19 (luego) — Encuesta: más opciones
Pedido de Adriana: se suman «WhatsApp» y «Pasé por el local»; «Otro» pasa a decir «Otro (contanos)» (sigue abriendo el campo de texto opcional). Nuevas claves en `como_nos_conocio.respuesta`: `whatsapp`, `local`.

## 2026-10-20 — Artículos sin stock propio en la tienda (receta y «usa el stock de»)
- Pedido de Adriana: los artículos con receta («se elabora al momento»: zanahoria rallada, jugos) y los cortes vinculados al stock de otro (pollo) no deben figurar «Agotado» ni ocultarse por falta de stock propio. Se definen en `stock` (ficha del artículo → «Receta / origen del stock», tabla `articulo_origen` del ERP).
- `catalogo._marcar_origen_stock` (se aplica en `_todos_los_productos`, `obtener` y `obtener_varios`): **receta** (y combo) → `es_combo=True`: nunca «Agotado»/«Pocas unidades» ni se ocultan, quedan disponibles mientras estén Activo y habilitados para la web. **Vinculado** → su stock pasa a ser el del artículo base en Central ÷ factor: figura «Agotado» solo cuando se termina el base (y se oculta como cualquier artículo si su rubro lo controla). Los códigos se comparan en minúscula.
- Antes `obtener`/`obtener_varios` no marcaban los combos (solo la lista): ahora sí, mismo criterio.
- Probado contra la base real: el jugo detox (rubro 4, antes oculto con stock 0) y la zanahoria rallada quedan visibles; `60014` muestra 48,276 (50,69 ÷ 1,05). Limitación: el stock reservado por pedidos web sin bajar se descuenta por cada corte por separado, no del base compartido. **Falta deploy** (cPanel manual).

## 2026-10-21 — Búsqueda inteligente (plural/singular, género, tildes)
- Pedido de Adriana: una clienta buscó «morrón rojo» y el artículo es «morrones rojos» → «no encontramos». La búsqueda era un `LIKE` literal.
- `catalogo.coincide_busqueda`: ignora mayúsculas y tildes, reduce cada palabra a una raíz (saca plural `s`/`es` y terminación `a/o/e`), y exige que **cada palabra buscada** sea comienzo de alguna palabra del nombre o detalle, en cualquier orden. Se usa en `listar` (catálogo y buscador rápido) y en `agotados_que_coinciden`.
- Probado: morron rojo↔Morrones rojos, rojo morrones↔Morrón rojo, limon↔Limones, zanahorias↔Zanahoria; «papa» no trae Zapallo. Límite: no corrige errores de tipeo ni sinónimos. **Falta deploy** (cPanel manual).

## 2026-10-22 — Reservas: pedir por la web algo ya reservado NO crea otra reserva
- Caso Sartori: la clienta ya tenía reservado un yogur, hizo un pedido web y puso ese mismo yogur (se acordó de lo que tenía reservado). La tienda creó una reserva NUEVA para el renglón del pedido y la clienta quedó con dos.
- Regla nueva en `reservas.crear`: si el cliente (por código ERP o teléfono) ya tiene una reserva abierta (pendiente/encargado/recibido, sin pedido asignado, no extra) de ese producto, el renglón del pedido **es** esa reserva: se vincula al pedido y solo se crea una reserva nueva por lo que EXCEDA a lo reservado. Mismo criterio que ya existía para las reservas fijas. Cubre la reserva al confirmar el pedido y al sumar renglones. **Falta deploy en cPanel.**

## 2026-10-23 — Un solo host para las rutas de compra (carrito partido por cookie)
- El carrito vive en la cookie de sesión de cada host. La landing (`masorganicos.com.ar` y `www.`) comparte código con la tienda y también servía `/catalogo`, `/carrito`, etc. con su propia cookie. `www.tienda.*` y http→https ya redirigían a `https://tienda.masorganicos.com.ar`; `masorganicos.online` está dado de baja (no responde).
- `forzar_https` (`main.py`) ahora manda con 301, en un solo salto, las rutas de compra (`/catalogo /producto /carrito /checkout /cuenta /envios /faq`, solo GET/HEAD) de los hosts de la landing a `tienda.*`, conservando ruta y query (`utm_*`, `fbclid`). La landing (`/`, `/nosotros`, `/blog`, `/privacidad`) no se toca: los anuncios siguen entrando ahí. Adriana aclaró que nadie entra directo a `masorganicos.com.ar/catalogo`; es solo seguro contra enlaces compartidos o buscadores.
- Verificado con TestClient (entorno production). No hay `sitemap.xml`, `robots.txt` ni envío de emails; todos los CTA usan `URL_TIENDA`. Pendiente: lista de los otros sitios que ve el píxel de Meta.
- Mismo día: el píxel de Meta veía tráfico de `localhost` (15 eventos en 28 días, más `mas-org-nicos-landing.vercel.app` con 3). Ahora en localhost/127.0.0.1 no se carga el píxel del navegador (`ctx` en `main.py` pasa `meta_pixel` vacío) ni se manda a la Conversions API (`meta_capi.es_host_local`). Hosts que ve el píxel (28 días): tienda 11,6 mil, www.tienda 2,1 mil, masorganicos.com.ar 154, www 120. `www.tienda.*` ya redirigía con 301 desde antes.

## 2026-10-26 - Celular validado y aviso del WhatsApp al cerrar el pedido
- Pedido de Adriana (para el WhatsApp con Kapso en `conectar`): al confirmar el pedido se verifica que el celular sea usable (código de área 11 + número = 10 dígitos, sin relleno tipo 1111111111). Se avisa en el navegador pegado al botón (`celularValido` en `tienda.js`) y el servidor lo vuelve a verificar antes de grabar nada (`clientes.celular_valido`, mismo criterio: el teléfono se guarda como INT y las zonas son AMBA).
- En el pedido enviado, junto a «¿Cómo nos conociste?» (solo en el primer pedido), aparece «Tu número de WhatsApp va a ser utilizado para contactarte» (primero decía «…y coordinar la entrega de tu pedido»; Adriana lo dejó sin explicar el motivo para que no quede limitado a la entrega). Al mostrarse queda constancia en la tabla `aviso_whatsapp` (base de la tienda: `user_id` único, `cliente_codigo`, `telefono`, `texto`, `mostrado_en`), que puede leer `conectar` como consentimiento.
- Texto amplio a propósito (cubre entrega, postventa y avisos). Si algún día Meta o un reclamo piden más claridad para marketing, se puede sumar el nombre del negocio o un tilde aparte.

## 2026-10-27 - Checkout: cuentas fusionadas, sesion y zona vs CABA
- Error 500 del pedido de una clienta: su cuenta duplicada se habia desactivado al unificar clientes y el checkout intento crear otra con el mismo email (1062). `clientes.crear` ahora usa la cuenta activa con el mismo `cliente_codigo` (o reactiva la fila si no hay).
- Con sesion iniciada, el pedido va siempre a la cuenta logueada (antes mandaba el celular tipeado). El celular tipeado NO actualiza la cuenta.
- Una direccion de CABA con zona que no es de CABA ya no se puede confirmar (`clientes.es_caba`); el caso real cobro el envio de menos (pedido #22533).

## 2026-10-29 - Atribución a anuncios más robusta y encuesta de un toque
- Pedido de Adriana (pasado desde el asesor de Meta): que cada pedido guarde de qué anuncio vino sin depender de lo que conteste el cliente. Ya existía la captura en sesión (`atribucion.py`); se reforzó.
- Captura: `static/js/atribucion.js` (en `base.html`) guarda utm_source/medium/campaign/content y fbclid en cookie `mo_atrib` (dominio raíz) Y localStorage, 30 días; una URL sin parámetros nunca pisa lo guardado, solo una URL nueva con UTM. Al enviar el checkout agrega 5 campos ocultos; `/checkout/confirmar` los toma (si no vino ninguno, cae a la sesión como antes). Motivo: el navegador interno de Instagram pierde el estado y el cliente puede pedir horas después.
- Columnas de `grupos` ampliadas a varchar(150) (utm_*) y (200) (fbclid); `atribucion._asegurar_columnas` las ensancha sola.
- Encuesta (`checkout_ok.html`): título «Un último dato: ¿cómo nos conociste?», cinco botones de un toque (Anuncio en Instagram o Facebook / Perfil o publicaciones de Instagram / Recomendación de alguien / Google / Otra), sin campo de texto. Claves nuevas en `como_nos_conocio.respuesta`: `anuncio`, `perfil_instagram` (las viejas siguen válidas). Sigue después de enviar y solo a clientes nuevos.
- `conectar` → Cómo nos conocieron: sección «Por medio de llegada» (utm_source=meta + utm_medium=paid cuenta como «Por anuncio» aunque haya contestado otra cosa; lista con campaña, anuncio y lo que respondió).
- Parámetros para los anuncios activos (test y retargeting): `utm_source=meta&utm_medium=paid&utm_campaign={{campaign.name}}&utm_content={{ad.name}}`. Ojo: `utm_source` debe ser exactamente `meta` y `utm_medium` `paid`.
- Probado: lectura del formulario y lógica JS (con y sin UTM). NO probado con un pedido real (escribiría en producción).

## 2026-10-29 - Aviso para sumar el carrito a un pedido todavía editable
- Caso Melina Leiva: hizo el pedido #22565 (17:05) y 47 min después el #22566 con 3 productos, porque carrito→checkout siempre crea un pedido nuevo (editar es solo desde Mi cuenta → Editar).
- `pedidos.pedido_abierto(cliente_id)`: último pedido del cliente en status Nuevo y activo. Si hay uno, `/carrito` y `/checkout` muestran «Tenés el pedido #N todavía sin preparar. ¿Querés sumar estos productos a ese pedido?» con botón → `POST /carrito/sumar-a-pedido`, que usa `pedidos.agregar_item` (misma lógica que editar: reservas, recalcula envío), saca del carrito lo sumado y lleva a la edición del pedido. Lo que no se pueda sumar queda en el carrito con aviso. Confirmar como pedido nuevo sigue disponible.
- Probado: el aviso aparece en /carrito y /checkout con sesión de un cliente con pedido abierto y no aparece sin sesión. El POST no se probó con datos reales (escribiría en producción).

## 2026-10-29 - Foto de un artículo subida y la tienda muestra la vieja (caché NGINX)
- Código 0010: el archivo nuevo estaba bien subido (Last-Modified 29/10 19:36 UTC), pero `.../assets/img/producto/0010.jpg` seguía devolviendo la copia del 22/10 por la caché NGINX del hosting; con `?x=...` sale la nueva. Se arregla con cPanel → NGINX Caching → Clear Cache (mismo caso que ya figura en el CLAUDE.md raíz).

## 2026-11-02 - Mapa de zonas de la landing no cargaba las zonas (CORS por el redirect del 23/10)
- Desde el 23/10 `forzar_https` manda con 301 las rutas de compra de `masorganicos.com.ar` a `tienda.*`, incluido `/envios/zonas.geojson`: el `fetch` del mapa de la landing terminaba en otro origen, el navegador lo bloqueaba por CORS y salía «No pudimos cargar el mapa» (mapa de fondo sí, sin polígonos de zonas), en iPhone y Android. Reproducido con WebKit simulando iPhone y escritorio.
- Arreglo: los archivos `.json`/`.geojson` bajo las rutas de compra no se redirigen; la landing los sirve en su mismo origen. `/envios`, `/catalogo`, etc. siguen redirigiendo.
- Aparte: el reclamo «ningún botón anda en iPhone desde Instagram» NO se pudo reproducir (WebKit iPhone + UA de Instagram: cookies, links y carrito andan). Pendiente: versión de iOS y captura de la clienta, prueba en un iPhone real abriendo el link desde Instagram, y las 15 sesiones con clics muertos de Clarity.

## 2026-11-02 — Pidió más de lo que hay: se le pregunta si reserva el resto
- Caso: una clienta pidió 2 de un dulce con 1 en stock y la tienda lo tomó sin avisar. La tienda solo comprobaba que quedara algo (`disponible > 0`), nunca que alcanzara para la cantidad. Los productos de Verduras/Frutas/Granja/Tambo, combos y los «siempre reservar» siguen igual (no controlan stock).
- Ahora, en el carrito, una línea con más cantidad que el stock disponible (el de Central menos lo reservado por pedidos web sin bajar) muestra «Pediste N y solo queda M. ¿Querés reservar las que faltan?» con dos botones: «Sí, reservar» (la línea queda con lo disponible y se agrega otra línea marcada `reserva`, que al confirmar va con la observación «RESERVA (sin stock, encargar a proveedor)» y crea la fila en `reservas`, igual que Granja agotado) o «No, llevar solo M». Mientras haya una pregunta sin responder, «Cerrar pedido» está bloqueado y `/checkout` y `/checkout/confirmar` vuelven al carrito.
- Código: `LineaCarrito.disponible/faltante/reserva` y `resolver_faltante()` en `carrito.py`, ruta `POST /carrito/faltante`, bloque en `_carrito_cuerpo.html`. Pendiente (no cubierto): «sumar al pedido abierto» (`/carrito/sumar-a-pedido`) y la edición de un pedido ya hecho no hacen esta pregunta.

## 2026-11-02 (2) — La misma pregunta al sumar a un pedido abierto y al editar un pedido ya hecho
- Completa lo anterior. **Sumar el carrito al pedido abierto** (`/carrito/sumar-a-pedido`): no deja pasar con una pregunta de stock sin responder (vuelve al carrito) y las líneas ya marcadas como reserva entran como reserva (`agregar_item(..., forzar_reserva=True)`).
- **Editar un pedido en «Mi cuenta»** (`/cuenta/pedido/<id>/editar`): al agregar un producto con más cantidad que el stock libre, o al subir la cantidad de una línea, se muestra el cartel «solo podemos darte N más, ¿reservás las que faltan?» (Sí / No) dentro del propio editor; «Sí» deja lo disponible en el pedido y agrega una línea marcada reserva (crea la fila en `reservas`); «No» deja solo lo disponible. Para subir cantidad cuenta solo lo que suma de más (el pedido ya reservaba lo anterior). Si el producto ya está todo reservado (libre ≤ 0) también pregunta, en vez de dejarlo subir en silencio.
- Código: `faltante_de()`/`disponible_de()`/`controla_stock()` en `carrito.py`, `catalogo.obtener_con_disponible()` (producto aunque esté oculto por falta de stock), `pedidos.agregar_item(forzar_reserva)`, parámetro `reservar` en `/editar/agregar` y `/editar/cantidad`. No se probó con un pedido real (no se tocan pedidos reales); sí la lógica de faltantes y el render del cartel.

## 2026-11-04 — Productos apartados para un cliente (reservas «recibido») dejaban de estar disponibles en el catálogo

Caso: prepizza (cód. 60028): stock 4 en Central, 3 apartadas por reservas «recibido» cargadas a mano y 2 en un pedido web nuevo; la tienda mostraba 2 disponibles (solo restaba el pedido) y dejaba sumar al carrito. Ahora `pedidos.stock_reservado()` suma también las reservas en estado `recibido` (mercadería que ya llegó y espera al cliente), salvo las que viajan en un pedido web `status 0` (esas ya se cuentan por sus líneas). Con eso el artículo queda en 5 reservado contra 4 de stock y se oculta (o no deja pedir más de lo libre). Ese mismo día también se suman los pedidos en preparación (`status 1`).

## 2026-11-04 (2) — Pedidos en preparación también descuentan stock en la tienda

El sistema viejo ya no se usa, así que `grupos.status = 1` (En preparación) es un pedido todavía sin facturar: el stock no salió de movstock. `stock_reservado()` ahora cuenta `status 0` y los `status 1` de los últimos 10 días (hay 13 huérfanos viejos con status 1 que nunca pasaron a facturado y no deben contar). Al facturar desde `conectar` el pedido pasa a `status 2` y deja de descontarse acá.


## Cartel de cookies, privacidad y envío a Meta (2026-11-05)

Decisiones de Adriana (sin publicar todavía; cambios locales sin commitear):

- **No tocar nada cuenta como aceptar; "Rechazar" no manda nada a Meta.** El píxel del navegador ahora carga salvo que `mo-cookies` sea `no` (`base.html` y `_pixel_head.html`), y `meta_capi.enviar_evento` no envía nada si la cookie `mo-cookies` es `no`. Antes el servidor mandaba a Meta email y teléfono (hasheados), IP, navegador y fbp/fbc con cada pedido aunque la persona hubiera rechazado. **Clarity sigue siendo opt-in** (solo carga con `si`). Riesgo asumido por Adriana: tratar el silencio como aceptación; pendiente consulta a un abogado de protección de datos (Ley 25.326, art. 5: consentimiento libre, expreso e informado; envío de datos al exterior).
- **Cartel más corto y botones idénticos** (`base.html` y `_cierre.html`): «Usamos cookies propias para el funcionamiento de la tienda, y cookies de Meta y Microsoft Clarity para medir campañas. Más información.» Los dos botones usan `.cookie-btn` (antes Aceptar era el grande y Rechazar el secundario, asimetría que las autoridades de la UE tratan como diseño engañoso). Posición abajo a la izquierda en escritorio, ancho completo en celular (`estilo.css`).
- **Contador de la tasa de aceptación:** `app/cookies_conteo.py` + `POST /cookies/conteo`; tabla `cookies_conteo` (`dia`, `evento` = visto|si|no, `n`), se crea sola, sin datos personales, no cuenta localhost ni visitas internas.
- **`/privacidad` corregida:** decía que a Meta iban «acciones anónimas» y solo con aceptación, y no era cierto. Ahora describe lo que se manda, aclara que «si tocás Rechazar no le enviamos ningún dato tuyo a Meta» y se sacó «ni cedemos» de la frase de no venta (zona gris).
- Para medir ventas por anuncio no hace falta Meta: `atribucion.js` guarda `utm_*` y `fbclid` en `grupos` sin depender del cartel.
- Pendiente: probar en un navegador, publicar, y las etiquetas UTM del retargeting (hoy copia `test_landing`/`tie03` de Test landing).

## 2026-11-05 - Celulares del interior (caso Claudia Pintos, 3484 376906)
- La validación de celular del 26/10 solo aceptaba área 11, y `users.telefono` era INT(11) (tope 2.147.483.647): un celular del interior no pasaba el checkout y, si pasaba, se cortaba (dos usuarias habían quedado con 2147483647: Claudia Pintos #4546 y Yamila Roman #4238).
- `users.telefono` pasó a BIGINT (2026-11-05, en producción). Claudia (#4546) quedó con 3484376906, el de su ficha del ERP (5159). Yamila (#4238, ERP 4178) sigue con 2147483647: el número real hay que pedírselo (lo carga Adriana).
- `clientes.celular_valido` y `celularValido` (tienda.js): 10 dígitos, área 11 o interior (empieza con 2 o 3), sin números de relleno. `normalizar_telefono` ya no recorta a 9 dígitos. Ojo: el formato viejo del interior con 15 ("0348 15-437690") no se normaliza (solo se reconoce el 15 de AMBA); se le pide reescribirlo con área + número.

## 2026-11-05 — La marca «RESERVA (...)» de una línea ya no se apila

`marcar_reserva_en_obs` antepone la marca cada vez que la línea se arma de nuevo (pedido editado, vuelto a confirmar): un pedido llegó a tener cuatro seguidas y el campo las cortó a la mitad. Ahora primero saca las marcas que ya traía y deja una sola, la que corresponde al momento (agotado o proveedor «siempre reservar»). Las líneas ya grabadas con marcas apiladas no se tocan; la comanda de `conectar` las limpia al imprimir.

## 2026-11-05 (2) — «Repetir pedido» ya no arrastra la marca de reserva

Origen real de las marcas apiladas: «Repetir pedido» (`/cuenta/pedido/<id>/repetir`) copiaba la observacion de cada linea CON la marca «RESERVA (...)» al carrito y el checkout le anteponia otra: cada repeticion sumaba una (un cliente que repite semana a semana llego a cuatro). Ahora al repetir se copia solo la nota de la persona (`catalogo.sin_marca_reserva`); la marca la pone el checkout segun el stock del momento.

## 2026-11-05 - Fotos de producto: «Refrescar en la tienda» (salto de la caché NGINX)
- Problema: al cambiar una foto, la tienda seguía mostrando la anterior un buen rato (caché NGINX del hosting + navegador), salvo que se limpiara a mano en cPanel.
- Ahora las fotos llevan `?v=<versión>` (URL nueva = no hay caché que vencer). `app/fotos.py` lee la tabla `fotos_version` del ERP (`codigo` en minúscula, `version` = momento; `'*'` = todas), cacheada 1 minuto; sin fila, la URL queda igual que siempre. `img_producto` (main.py) la usa en catálogo, ficha, carrito y editar pedido.
- La tabla la crea y escribe `stock`: al subir/reemplazar una foto desde «Fotos de productos» (automático) y con los botones nuevos «↻ Refrescar en la tienda» (por artículo) y «↻ Refrescar todas las fotos en la tienda» (para cuando se cambian fotos por FTP/administrador de archivos). Tarda hasta ~1 minuto en verse.
- Las fotos de la landing/blog/etiquetas no se versionan (no pasan por `img_producto`).


## Segundo pixel de Meta para la cuenta publicitaria en USD (2026-11-05)

Meta bloquea por unas semanas compartir pixeles entre portfolios nuevos (aviso en "Asignar activos y permisos"), asi que la cuenta `MasOrganicos USD` (act 1116110881065005, portfolio `Adriana monica lazo`, id 2213323272862560) usa un **segundo pixel**: el conjunto de datos `2213323272862560`, id `1696893095389963`, ya conectado a esa cuenta. El pixel viejo (`1101405808098438`, portfolio Masorganicos, cuenta `Mas Organicos`) sigue igual.

- El navegador inicializa los dos (`meta_pixel_id_2` en `app/data/integraciones.json`; campo opcional en /admin/pixel) y todo evento va a ambos.
- `meta_capi.enviar_evento` manda a cada pixel con su token: `META_CAPI_TOKEN` (viejo) y `META_CAPI_TOKEN_2` (nuevo, **lo carga Adriana a mano en el .env del cPanel**; sin el, el pixel nuevo solo recibe los eventos del navegador). El rechazo del cartel de cookies sigue valiendo para los dos.
- A verificar: que el Administrador de eventos del conjunto nuevo reciba visitas del sitio; si no, ese conjunto no sirve como pixel web y se crea uno con Agregar.
- Idea de Adriana: mas adelante cerrar el portfolio viejo y dejar el USD independiente; antes pasar pagina, Instagram y publicos, y esperar a que el pixel nuevo junte datos.

## 2026-11-06 — Hotfix: 500 al confirmar con altura en texto ("1541 o 1547")

Clienta con carrito de pollo/leche de avena, código `1793978635` (= timestamp del 500, 12:23 ART).
Log del cPanel (`public_html/claude2026/tienda/app/logs/errores.log`): `ValueError: invalid literal for int()
with base 10: '1541 o 1547'` en `checkout_confirmar` (`int(altura or 0)`). La altura es campo de texto libre.

**Arreglo:** al entrar a `checkout_confirmar`, si la altura no es solo dígitos se toma el primer número y el texto
original se antepone a `info_adicional` ("Altura: ..."), así no se pierde la aclaración para el reparto.
Pedido de la clienta: no se guardó; hay que cargárselo / contestarle por WhatsApp.

## 2026-11-06 — Las reservas ya hechas entran solas al carrito (bloqueadas)
- Pedido de Adriana: el cliente no veía en la tienda lo que ya tenía reservado, y a veces lo pedía y a veces no. Si alguien tiene una reserva abierta (`reservas` sin pedido: `pedido_grupo_id IS NULL`, estado pendiente/encargado/recibido, no extra), al armar un pedido se agrega solo al carrito y **no se puede quitar ni bajar** (si no la quiere, que avise en la observación o por WhatsApp: así queda registro de que había una reserva).
- Código: `reservas.abiertas_sin_pedido()`, `carrito.sincronizar_reservas()` (línea con `reservada` = cantidad mínima, `auto` = la agregó el sistema; si la reserva desaparece, la línea automática se va), `main._sync_reservas()` en carrito, checkout, identificación por celular y confirmación. Se identifica por sesión o por el celular tipeado en el checkout (`checkout_cliente_id`, se limpia al salir).
- Al confirmar, la reserva se vincula al pedido (`reservas.crear` ya lo hacía); lo que el cliente pida de más sobre un producto que no reserva solo NO genera reserva nueva. También al «sumar a pedido abierto» (`agregar_item(..., cantidad_reserva=)`).
- El stock no la frena: se muestra aunque el producto esté sin stock; solo lo que exceda lo reservado se compara contra el stock.
- Pendiente (acordado con Adriana): botón «Reservar para mi próximo pedido» en productos marcados, marcado de productos sueltos en `conectar`, «Saltear esta semana» de la reserva fija y recordatorio por WhatsApp (jueves).

## 2026-11-06 — Botón «Reservar para mi próximo pedido»
- En productos que se reservan (`catalogo.es_reserva`: Granja agotado o proveedor «siempre reservar»): tarjeta y ficha muestran «Se encarga con anticipación: te avisamos cuando llega» y, si hay stock, un botón secundario **Reservar para mi próximo pedido** además de «Agregar». Si está agotado, el botón «Reservar» de siempre pasa a anotar la reserva directo cuando el cliente tiene sesión (sin sesión sigue agregando al carrito como antes).
- `POST /reservar` → `reservas.crear_suelta()`: fila en `reservas` sin pedido (origen `tienda`, estado `pendiente`, `tipo_entrega` NULL). Misma pendiente del mismo producto → se suma la cantidad; segundo clic en menos de 5 s se ignora. Sin sesión: toast con link a «ingresá con tu celular». El toast no cuenta como AddToCart del pixel (`data-sin-evento`).
- Al armar su próximo pedido, el carrito se la suma sola (bloqueada), ver entrada anterior.
- Prueba en producción: dejó una fila de prueba (id 879, tel 1100000001) porque el `CREATE TABLE IF NOT EXISTS` interno corta la transacción y el rollback no alcanzó; se borró a mano. Para probar escrituras contra `reservas`, usar siempre un teléfono ficticio y borrar después.

## 2026-11-13 - Carrito: avisos de reserva más claros
- Causa del «raya roja» confusa: en el carrito el cartel de reserva usaba la clase `.etq` (pensada para las tarjetas del catálogo, `position:absolute`), así que los carteles de TODOS los productos reservados se apilaban en el mismo lugar y tapaban un nombre. Ahora cada línea reservada lleva un punto rojo + «Reservado» (`.cl-reservado`) dentro de su propia fila, y los nombres largos se muestran hasta en 3 renglones.
- El aviso al reservar desde el catálogo pasó a ser corto: «✓ Reserva tomada» (antes repetía el nombre y una explicación larga); el globito ya no se deforma con textos largos (`max-width`).
- Botones verdes un poco más grandes (`.btn-grande` 1.1rem) y «Confirmar pedido» a todo el ancho con letra de 1.25rem.
- Pendiente de la charla: Adriana tiene más cosas para pasar sobre la tienda.

## 2026-11-13 - Pedido pendiente visible en toda la tienda y «Mi cuenta» en tarjetas
- Problema (probando desde el celular con la cuenta de Adriana): tras confirmar un pedido nuevo (sin preparar), la tienda no avisaba en ningún lado que ese pedido seguía abierto ni que se podía seguir editando; el carrito arrancaba en cero y en «Mi cuenta» la tabla se cortaba y no se veían los botones.
- Cambios: (1) aviso fijo arriba de todas las páginas con sesión: «Tenés el pedido #N sin preparar · X productos · $total» con botón «Editar mi pedido» (`pedidos.pendiente_resumen`, contexto `pedido_pendiente`; no se muestra en checkout, carrito, edición del pedido ni admin). (2) «Mi cuenta»: los pedidos pasan de tabla a tarjetas (número y fecha arriba, estado/productos/total, botones Editar/Ver/Repetir siempre visibles; el pedido editable lleva borde verde). (3) Sección «Mis reservas» en Mi cuenta con las reservas abiertas que todavía no están en ningún pedido.
- Se mantiene la mecánica de siempre: lo que se agrega al carrito se suma al pedido abierto con «Sumar a mi pedido #N» en el carrito.
- No probado en pantalla. Pendiente a decidir: si al agregar un producto desde el catálogo con pedido abierto conviene sumarlo directo a ese pedido (hoy hay que pasar por el carrito).
- (mismo día, ajustes tras probar en el celular) El aviso mostraba «<built-in method items…>» porque la clave `items` del resumen chocaba con el método `.items` de los dict: se renombró a `productos`. El pedido abierto ya no se repite como tarjeta en «Mi cuenta» (queda solo el aviso de arriba, ahora con «Editar mi pedido» y «Ver»); si no hay otros pedidos, la sección «Mis últimos pedidos» no aparece. Menú de arriba: «Cómo / funciona» en dos renglones en celular y «Mi cuenta» con el nombre abajo, con forma de botón. Las reservas viven dentro de Mi cuenta (no hay ítem propio en el menú).
- (ajuste final del día) «Salir» pasó al encabezado, arriba a la derecha en la misma línea del logo (solo con sesión); se sacó el «Hola, nombre» de Mi cuenta (el botón «Mi cuenta» ya muestra el nombre). Letra del aviso de pedido pendiente y de sus botones un punto más grande.
- (2026-11-13, tras probar «sumar al pedido» con una reserva suelta) Al editar un pedido, las líneas que corresponden a una reserva ya hecha (vinculada a ese pedido, estados pendiente/encargado/recibido) ahora salen con «● Reservado» y candado: no se pueden sacar ni bajar de la cantidad reservada (`reservas.de_pedido`, control del lado del servidor en `pedidos.quitar_item`/`cambiar_cantidad` → `LineaReservada`; el mensaje manda a WhatsApp). Antes la línea quedaba sin candado y se podía quitar, dejando la reserva huérfana. Que el carrito quede en 0 después de «Sumar a mi pedido» es lo esperado (los productos pasaron al pedido).
- (ajuste) Texto fijo de las reservas con candado, en el carrito y en la edición del pedido: «Reserva hecha. Para bajar o sacar, escribinos por WhatsApp.» (también el mensaje de error del servidor). En la pantalla de editar un pedido, el número del carrito de arriba pasa a mostrar los productos del pedido que se está editando más los que haya en el carrito, y se actualiza solo al agregar o quitar.
- (ajuste) La marca interna «RESERVA (sin stock, encargar a proveedor)» ya no se le muestra al cliente en la edición del pedido, en «Ver pedido» ni en «Repetir» (filtro `obs_cliente` = `catalogo.sin_marca_reserva`): queda guardada en la observación para la comanda, y si el cliente escribió algo propio, eso sí se ve. Confirmado por Adriana: el contador de la edición suma carrito + pedido (3 + 7 = 10).

- (2026-11-14) **Accesos: se separa la web (masorganicos.com.ar) de la tienda.** La landing y la tienda son el mismo código en dos dominios y las dos escribían en `accesos_visitantes` sin distinguirse (el contador de «dispositivos que entraron» las mezclaba). Ahora la tabla tiene `sitio` ('web' | 'tienda', según el host) y `desde_web` (1 si el dispositivo entró a la tienda con el Referer de masorganicos.com.ar). Columnas creadas solas (`accesos._asegurar_tabla`); las filas anteriores quedan con `sitio` NULL (no se puede separar lo ya registrado). Cada dominio tiene su cookie de sesión, así que un mismo dispositivo cuenta una vez en cada sitio (no se puede seguir al mismo dispositivo de la web a la tienda; «desde la web» sale del Referer). `conectar` → «Accesos a la tienda» muestra las dos tarjetas nuevas. **Sin probar en producción todavía.**

## 2026-11-17 — Reservas sueltas con forma de entrega
- `reservas.crear_suelta` ya no deja `tipo_entrega` vacío: toma la del último pedido del cliente (retira → retiro, si no envío) y, sin pedidos, envío. Antes esas reservas no salían en las listas de envíos ni de retiros de `conectar`. Reparadas a mano las 1052, 1055 y 1056 (envío).

## 2026-11-18 - Freno ante pedidos idénticos a uno que todavía no se entregó
Caso (Analía Alvez Da Silva): sumó el carrito a su pedido abierto #22742 (11:10) y a los 2 minutos «repitió» ese mismo pedido y lo confirmó como nuevo (#22783, 21 de los 22 productos): salió dos veces. Las defensas anteriores no lo agarraban (`pedido_reciente_igual` mira 5 minutos; el aviso «sumar a mi pedido» se podía ignorar). Ahora: `pedidos.pendiente_similar` busca un pedido del cliente sin entregar (status Nuevo o En preparación, últimos 30 días) con ≥3 productos y ≥70 % del carrito en común; en el checkout aparece el aviso rojo con la casilla «Sí, quiero hacer otro pedido igual» (obligatoria: lo exige el JS y también el servidor, que vuelve a mostrar el checkout sin la casilla), y la pantalla «Repetir pedido» avisa cuando ese pedido todavía no se entregó.

## 2026-11-19 - Aviso de envío gratis del carrito: usa el monto de la zona del cliente
Caso (primera compra de un cliente de Virreyes/Beccar/San Isidro): el carrito le decía «Te faltan $30.000 para el envío sin cargo» (con $70.000), pero el mínimo de su zona es $150.000; llegó a $100.000, se le cobró el envío y reclamó. Causa: `zonas.umbral_envio_gratis()` devuelve el MÁS BAJO de todas las zonas ($100.000: Pacheco, Don Torcuato, Nordelta...) «antes de saber la zona» y el aviso lo presentaba como si fuera el de su zona. Ahora `_envio_gratis_info(request)`: si la persona está identificada y tiene una dirección con zona, usa el monto de ESA zona (con el nombre de la zona); si no (visitante o cliente nuevo), el aviso dice «el envío sin cargo depende de tu zona: desde $X» con link a «Ver zonas y días», sin cuenta regresiva ni barra de progreso. El checkout ya calculaba bien por zona. Quedó pendiente: un cliente nuevo que todavía no cargó dirección sigue viendo el «desde» genérico hasta elegir su zona al cerrar el pedido.

Ampliación (2026-11-19): «¿En qué zona estás?» en el carrito. Si la persona no tiene una dirección con zona, el aviso de envío sin cargo muestra «desde $X» y un selector de zona (`POST /carrito/zona`, guarda `session["zona_carrito"]`); al elegirla el aviso pasa a la cuenta regresiva y la barra con el monto de ESA zona, el selector queda para cambiarla, y el checkout trae la zona ya elegida (`zona_carrito`). Una dirección guardada con zona manda sobre la elegida.
ERRORES míos en el commit anterior (0c142a3), arreglados en el mismo día: (1) pisé `_carrito_cuerpo.html` dejando solo el aviso (sin las líneas del carrito) → restaurado en 16f04e5; (2) puse la función `_envio_gratis_info` entre el decorador `@app.get("/carrito")` y `ver_carrito`, así que el decorador quedó sobre la función nueva y `/carrito` daba error 500 → corregido. Ya probado con TestClient: agregar, ver carrito, elegir zona, checkout con la zona elegida.

## 2026-12-03 - Checkout: completa el celular de la cuenta si lo tenía vacío o inválido
Caso Viviana Gerber (users.id 4436, pedido 22948): la cuenta tenía `telefono = 0`; el checkout validaba el celular tipeado pero, con sesión iniciada, no lo guardaba en la cuenta, así que el aviso automático de WhatsApp daba «teléfono no válido». Ahora, al confirmar el pedido, si el celular guardado de la cuenta no es válido (`celular_valido`) se reemplaza por el que acaba de escribir (que ya pasó la validación). Se corrigió a mano `users.telefono` de esa clienta (1155285929). Quedan 22 cuentas con teléfono 0 y cliente vinculado (se arreglan solas cuando hagan un pedido; o se pueden completar desde el ERP).

## 2026-12-05 — Direcciones repetidas en el checkout
- `clientes.guardar_direccion` insertaba una fila nueva en `direccion` en CADA pedido con envío, aunque fuera la misma dirección (algunos clientes llegaron a 16 iguales). Ahora, si el cliente ya tiene activa la misma dirección (calle, altura, localidad, barrio y lote, sin importar mayúsculas), se reusa esa fila: se la deja como principal y se actualizan zona e indicaciones. Las filas repetidas que ya existen siguen ahí hasta limpiarlas aparte.

- 2026-12-05: limpieza de direcciones repetidas existentes (a pedido, sin revisión manual): 116 grupos, 438 filas dadas de baja (`activo = 0`, no borradas), 922 pedidos reapuntados a la fila que se conservó (la principal, o la más nueva), copia de las filas dadas de baja en la tabla `direccion_dup_backup_20261205` de la base de la tienda. Quedan 2 grupos repetidos que no tienen calle (solo barrio). Ningún cliente quedó con dos direcciones principales.

## 2026-12-08 — Google Ads: etiqueta y conversión «Compra»
- Cuenta de Google Ads propia (modo experto, masorganicos@gmail.com, facturación en pesos como responsable inscripto). Conversión «Compra» creada (AW-18621522125). Los IDs viven en `app/data/integraciones.json` (`google_ads_id`, `google_ads_compra`), igual que Meta y Clarity.
- `base.html` y `_pixel_head.html` cargan gtag.js (`cargarGoogleAds`) salvo que la persona haya tocado «Rechazar» (misma regla que Meta); `checkout_ok.html` manda el evento `conversion` con importe en ARS y `transaction_id = pedido-<número>`. No se carga en host local ni en pedidos simulados.
- Campaña «Tienda - Búsqueda general» publicada el mismo día: solo red de búsqueda, 25 palabras clave en concordancia de frase (verduras agroecológicas/orgánicas, huevos pastoriles, pollo y carne de pastura, lácteos de tambo, bolsón), 15 títulos + 4 descripciones, ARS 5.000 por día, ubicaciones de Zona Norte sin Escobar/Pilar/Matheu/Del Viso y sin CABA (por lejanía; se evalúa sumarla). IA Max apagado.
- Sin fondos hasta pagar la referencia de Banelco; promo: gastar ARS 300.000 antes del 2027-02-05. Primeras 1-2 semanas: mirar términos de búsqueda y clics, no ventas; evaluar costo por pedido desde la semana 3.

## 2026-12-28 — «Otros datos» visible y stock de Granja descuenta lo pedido
- La tienda nunca leía `mprimas.OtrosDatos` (nunca estuvo en el SELECT): ahora se muestra en la tarjeta y la ficha (`Producto.otros_datos`).
- Granja (rubro 3, sin control de stock) no restaba lo ya pedido por la web sin facturar: la suprema de gaucho verde con 2 en stock y 4 pedidos no figuraba agotada. Ahora `_filtrar_por_stock` le resta lo reservado (sigue sin ocultarse) y aparece «Agotado»/«Reservar».

## 2026-12-29 — Pedidos sin terminar (registro del checkout)
Pedido de Adriana: saber quién llega a confirmar y no termina, para escribirle. Tabla `checkout_sin_terminar` (`app/checkout_sin_terminar.py`): se anota al abrir `/checkout`, al escribir el celular, al elegir zona y con cada aviso de error; queda con `grupo_id` al confirmar. No cuenta visitas internas ni localhost. Bajo el celular se avisa que podemos escribirle. Se ve en `conectar` -> Marketing -> Pedidos sin terminar. Próximo: pantalla de entrada para quien no inició sesión, con productos marcados «primera compra» desde el panel (idea de Adriana).

## 2026-12-29 — Pantalla de entrada `/empeza` (en prueba)
Para quien llega por primera vez. NO está enlazada ni es destino de avisos todavía: con la sesión iniciada manda a /catalogo (para revisarla: /empeza?ver=1&interno=1). Productos: panel -> Primera compra (tabla `productos_primera_compra`, base tienda). Zona elegida pasa al carrito. Pendiente: OK de Adriana, fotos/texto propio, y decidir si la ve quien no inició sesión al entrar a la home.

## 2026-12-29 — Envío sin cargo de primera compra (en prueba)
Desde $60.000, 24 h desde la primera visita a `/empeza` (queda en la sesión); solo lo ve quien pasó por ahí. «Primera compra» = sin pedidos web ni FC/PT en el ERP con ese celular; si al confirmar ya compró, se avisa antes de grabar. Vale en las dos modalidades. La marca en `grupos.observacion` hace que se respete al editar el pedido. Módulo `app/envio_primera.py`.

## 2026-12-29 — La entrada queda activa para todos los que no iniciaron sesión
Decisión de Adriana (aprobó la pantalla). `/` y `/catalogo` desvían a `/empeza` a quien no tiene sesión (`_a_la_entrada` en main.py), conservando los datos del aviso. No desvía: con carrito, ya vista en las últimas 24 h, navegación interna, búsquedas/categorías. Se sacó el `noindex`. El envío sin cargo de primera compra pasa a verlo cualquiera sin sesión.

## 2026-12-29 — Carrito con envío de primera compra: aviso para actuar y sin pedir zona
Adriana lo notó mostrando la pantalla: el carrito no apuraba a confirmar y seguía preguntando la zona. Con la oferta activa: cartel con el tiempo que queda y botón («Sumar productos» / «Confirmar mi pedido»), en el resumen «Envío: Sin cargo» al llegar al mínimo, y se sacan «según tu zona» y «¿Cuánto sale el envío?». Sin la oferta, el carrito queda como antes.

## 2026-12-29 — Aviso de cookies más corto
Pedido de Adriana (menos para pensar): «Usamos cookies para que la tienda funcione mejor. Más información.» El detalle (Meta, Microsoft Clarity) sigue en la página de privacidad; botones y comportamiento sin cambios.

## 2026-12-29 — Envío sin cargo bien visible para que no se cobre
Pedido de Adriana. La marca en `grupos.observacion` pasó a «ENVÍO SIN CARGO POR PRIMERA COMPRA - NO COBRAR». Si al editar el pedido queda bajo el mínimo (se vuelve a cobrar), cambia a «PRIMERA COMPRA BAJO EL MÍNIMO - COBRAR EL ENVÍO». El cartel grande en las pantallas está en `conectar`.
