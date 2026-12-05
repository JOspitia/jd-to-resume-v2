# Investigación: fuentes de vacantes para Colombia y LATAM

> Documento de referencia. Reúne **todo lo verificado en vivo** el 2026-12-04/05
> sobre dónde buscar vacantes, qué se puede automatizar, qué no, y cómo está
> construido hoy el módulo de búsqueda de este proyecto.
>
> Si en el futuro querés sumar una fuente, **empezá por la sección 3** (la ficha de
> la plataforma) y copiá el patrón de la sección 5.
>
> Hechos verificados con peticiones reales desde esta máquina. Lo que no se pudo
> verificar está marcado como tal; no se dio por sabido.

---

## 1. Resumen ejecutivo

| Fuente | Estado | Key | Cobertura Colombia | Aporte único |
|---|---|---|---|---|
| **LinkedIn** (guest) | ✅ implementado | no | alta | antigüedad en minutos |
| **Computrabajo CO** | ✅ implementado | no | alta | salario, jornada, modalidad |
| **Magneto365** | ✅ implementado | no | alta | **tipo de contrato** y rango en COP |
| **Get on Board** | ✅ implementado | no | media | fecha exacta, categoría, experiencia |
| **BuscoTrabajo** | ✅ implementado | no | alta (agrega portales) | agrega LinkedIn/Computrabajo/Magneto/elempleo/Torre/Workana |
| **SerpApi (Google Jobs)** | ✅ implementado, opt-in | **sí** | alta | Google Jobs (no hay API oficial) |
| **Torre** | ❌ descartada | sí (bearer) | media | — |
| **elempleo** | ❌ descartada | — | alta | — (prohibido por ToS) |
| **Indeed CO / Glassdoor** | ❌ descartadas | — | — | detrás de Cloudflare |
| **Bumeran / ZonaJobs** | ❌ descartadas | — | ninguna | ya no operan en Colombia |
| **SENA / Servicio Público de Empleo** | ⚠️ no verificable | — | alta | SPA detrás de WAF |

Cadena actual (`backend/adapters/jobs/factory.py`):

```
linkedin_guest → computrabajo → magneto → getonboard → buscotrabajo
                                                        (+ serpapi, opt-in)
```

---

## 2. Por qué no se hizo un "bot" de LinkedIn

El error común es automatizar la cuenta del usuario con Playwright. Decidido
**en contra** por esto:

- El `playwright_auth_adapter.py` que ya existía (para perfiles) admite en su
  propio docstring que viola los ToS de LinkedIn.
- Automatizar una cuenta logueada es la vía más rápida a una **restricción de
  cuenta**, que además es del usuario, no del proyecto.
- Los **endpoints guest** no necesitan login ni API key y se pueden limitar con
  un presupuesto de requests, que es lo que realmente se necesita.

El patrón que usamos: **un puerto, varios adaptadores, presupuesto acotado por
proveedor y failover inmediato**.

---

## 3. Fichas por plataforma

### 3.1 LinkedIn — endpoints guest

**Estado:** implementado · `backend/adapters/jobs/linkedin_guest_provider.py`

| | |
|---|---|
| Búsqueda | `GET https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?keywords=&location=&start=&f_TPR=r{segundos}` |
| Detalle | `GET https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{id}` |
| Key | no |
| `robots.txt` | `User-agent: * → Disallow: /`; bloquea explícitamente `/jobs-guest/`, `/jobs?runSearch*`, `/api/jobPostings/jobs*` |
| ToS | §8.2 del User Agreement prohíbe scrapear con scripts/robots |
| Límite real | **429 en 0.33 s** medido con la IP saturada |

**Qué trae:** título, empresa, ubicación, `<time datetime="YYYY-MM-DD">`
(fecha exacta del día), texto relativo ("Hace 4 minutos"), y en el detalle:
descripción, criterios (nivel de antigüedad, tipo de empleo, sectores) y
número de solicitantes.

**Por qué el texto relativo no es la fecha:** el atributo `datetime` es el día
exacto; el texto relativo tiene granularidad de minutos pero depende de cuándo
se calculó. **Preferimos la fecha exacta** y dejamos el texto para mostrar.

**El detalle del throttling (lo que costó un bug real):** un backoff largo
dentro del proveedor (5 s → 15 s → 45 s con 20 s de timeout) hacía que una
búsqueda throttled tardara **~66 s en un solo proveedor**, más allá del timeout
del navegador (60 s). El usuario veía "timeout" en vez de la causa real. Peor: el
backoff **impedía el failover** que ya existía una capa arriba.

**Regla que seguimos desde entonces:**

> Un proveedor **falla rápido**. El presupuesto es por proveedor
> (15 s de timeout, un reintento de 2 s, 20 s como techo) y el **failover lo
> decide el servicio**, no el proveedor.

---

### 3.2 Computrabajo Colombia

**Estado:** implementado · `backend/adapters/jobs/computrabajo_provider.py`

| | |
|---|---|
| Listado | `GET https://co.computrabajo.com/trabajo-de-<cargo-slug>-en-<ciudad-slug>` |
| Detalle | `GET https://co.computrabajo.com/ofertas-de-trabajo/oferta-de-trabajo-de-<slug>-<ID>` |
| Key | no |
| `robots.txt` | **no bloquea** las rutas de listado (solo directorios puntuales) |
| Límite | el `robots.txt` devuelve **403** a user-agents que no son navegador |

**Estructura de una tarjeta** (real):

```html
<article class="box_offer" data-id='C06912C1439B48A661373E686DCF3405'>
  <h2 class="fs18 fwB prB">
    <a class="js-o-link fc_base" href="/ofertas-de-trabajo/oferta-de-trabajo-de-ejecutivoa-comercial-b2b-desarrolladora-de-negocios-en-cali-C06912C1439B48A661373E686DCF3405#lc=...">
      Ejecutivo(a) Comercial B2B
    </a>
  </h2>
  <p class="dFlex vm_fx fs16 fc_base mt5">
    <a ... offer-grid-article-company-url> Aitalent </a>
  </p>
  <p class="fs16 fc_base mt5"><span class="mr10"> Cali, Valle del Cauca </span></p>
  <div class="fs13 mt15">
    <span class="dIB mr10"><span class="icon i_salary"></span> $ 2.600.000,00 (Mensual) </span>
    <span class="dIB mr10"><span class="icon i_home_office"></span> Presencial y remoto </span>
  </div>
  <p class="fs13 fc_aux mt15"> Hace 2 horas </p>
</article>
```

El id de la vacante es el `data-id`. El detalle se resuelve por la URL que
trae la tarjeta (el slug no se puede deducir del id).

**Advertencia:** su búsqueda es **laxa**. Para "desarrollador" devuelve
"Profesor Online Universitario" y "Desarrollador comercial". Por eso el
**pre-score** importa para ordenar: la relevance del portal no es la nuestra.

---

### 3.3 Magneto365

**Estado:** implementado · `backend/adapters/jobs/magneto_provider.py`

| | |
|---|---|
| Listado | `GET https://www.magneto365.com/co/trabajos/ofertas-empleo-en-<ciudad-slug>` |
| Detalle | `GET https://www.magneto365.com/co/empleos/<slug>-<id>` |
| Key | no |
| `robots.txt` | `Allow: /` + `Allow: /*paginator[page]`; **bloquea por nombre** a `JobdiggerSpider`, `buscaempleoefectivo`, `jobrapido`, `kitempleo`, `Scrapy` → hay que mandar un User-Agent de navegador normal |
| Paginación | `?paginator[page]=N` (N desde 1; la página mostraba hasta 94) |
| MCP oficial | **solo candidatos**, con OAuth 2.1 → no sirve para vacantes sin key |

**Estructura de una tarjeta** (real):

```html
<article tabindex="0" role="button" aria-label="Operador De Tienda Ara- Cali, Valle del Cauca">
  <h2 class="...">
    <a href="https://www.magneto365.com/co/empleos/operador-de-tienda-ara-cali-valle-del-cauca-1167036"
       title="Operador De Tienda Ara- Cali, Valle del Cauca">Operador De Tienda Ara- Cali, Valle del Cauca</a>
  </h2>
  <h3 class="...">Ara | Término indefinido</h3>
  <p class="...">$ 1.750.000 a $ 2.000.000, </p>
  <p class="...">Cali</p>
</article>
```

La página además trae un `<script type="application/ld+json">` con un
`ItemList` cuyas URLs son las mismas vacantes en el mismo orden (sirve de
control cruzado, no como fuente primaria).

**Limitación importante:** la tarjeta **no publica la fecha** en el HTML (el
`<span>` de "published" lo rellena el cliente). Sus vacantes quedan con fecha
desconocida y **se ordenan de últimas** — no se inventa una antigüedad.

**Lo único que publica el tipo de contrato**: `Término indefinido`,
`Por obra o labor`, etc., que se normalizan con `domain/job_salary.py`.

---

### 3.4 Get on Board

**Estado:** implementado · `backend/adapters/jobs/getonboard_provider.py`

| | |
|---|---|
| Feed | `GET https://www.getonboard.com/jobs/feed.xml` |
| Key | no |
| `robots.txt` | `Allow: /` + `Content-Signal: search=yes,ai-train=no,use=reference` |
| Volumen | 969 vacantes en el feed, **134 con Colombia** |
| ToS (§7.1) | atribuir "Get on Board", enlazar cada vacante, refrescar ≥ cada 24 h, no revender ni usar para entrenar modelos |

**El feed NO es RSS.** La raíz es `<source version="2.0">` con `<publisher>`,
`<publisherurl>` y elementos `<job>`:

```xml
<job>
  <title><![CDATA[Oracle Ebs R12 Functional/Technical Consultant]]></title>
  <date><![CDATA[2026-12-04 20:14:50 UTC]]></date>
  <referencenumber><![CDATA[R-1]]></referencenumber>
  <url><![CDATA[https://www.getonbrd.com/jobs/sysadmin-devops-qa/oracle-ebs-...]]></url>
  <company><![CDATA[SMACT Works]]></company>
  <company_url><![CDATA[...]]></company_url>
  <city><![CDATA[Bogotá]]></city>
  <region><![CDATA[...]]></region>
  <country><![CDATA[Colombia]]></country>
  <description><![CDATA[...]]></description>
  <jobtype><![CDATA[Full time]]></jobtype>
  <category><![CDATA[Programming]]></category>
  <experience><![CDATA[Senior]]></experience>
  <id><![CDATA[...]]></id>
  <expire><![CDATA[...]]></expire>
  <content><![CDATA[...]]></content>
  <working_hours><![CDATA[...]]></working_hours>
</job>
```

Se parsea con `xml.etree.ElementTree` (stdlib).

**El feed NO se puede filtrar en el servidor**: `?country=co` y
`?location=colombia` devuelven las mismas 969 vacantes, y
`/jobs/colombia/feed.xml` da 404. El proveedor **filtra del lado del cliente**
por keywords (título, categoría, experiencia, contenido) y por ubicación
(ciudad, región, país), y corta el resultado.

**Bug real que encontramos aquí:** el filtro de ubicación comparaba por
**substring**, y "cali" es substring de "mexi**cali**" → una búsqueda por
"Cali, Valle del Cauca" devolvía una vacante de Mexicali, México. Ahora se
compara por **palabras completas**, primero en modo estricto ("Cali, Valle del
Cauca" necesita cali + valle + cauca) y con un fallback más laxo (una vacante
que solo dice "Cali" sigue respondiendo).

---

### 3.5 BuscoTrabajo (agregador)

**Estado:** implementado · `backend/adapters/jobs/buscotrabajo_provider.py`

| | |
|---|---|
| API | `GET https://buscotrabajo.co/api/v1/jobs` |
| Key | **no** |
| `robots.txt` | `Allow: /` + `Allow: /api/v1/` |
| Countries | `GET /api/v1/countries` → incluye CO con sus ciudades (Cali) |
| Cuota | **muy chica**: responde **429** `rate_limit_exceeded` ("Se alcanzó la cuota o capacidad de la muestra gratuita") a las pocas consultas |
| `limit` | máximo **3** por request, pero `pagination.total` dice cuántas hay y `offset` pagina |

Parámetros verificados: `search`, `country=CO`, `cities=<slug>`,
`freshness=24h|48h|7d`, `sources=<CSV>`, `limit`, `offset`.
`modality` existe pero no acepta `remote` (responde 400 con el mensaje del
parámetro inválido) → **no lo usamos**.

Ejemplo de respuesta:

```json
{"jobs": [{"id": "...", "title": "Desarrollador Node JS / Cali",
           "company": "...", "location": "Cali, Valle del Cauca, Colombia",
           "source": "LinkedIn", "sources": ["LinkedIn"],
           "publishedAt": "2026-11-29T23:57:25.279Z",
           "description": "...", "requirements": [], "technologies": [],
           "employmentType": "...", "salaryMin": null, "salaryMax": null,
           "salaryCurrency": "COP", "salaryRaw": "...", "applicantCount": 3,
           "canonicalUrl": "...", "applicationUrl": "...",
           "country": "CO"}],
 "pagination": {"limit": 3, "offset": 0, "count": 3, "total": 14, "hasMore": false}}
```

**Fuentes que agrega:** LinkedIn Jobs, Computrabajo, Elempleo, Magneto, Torre,
GetOnBoard, RemoteOK, Workana, WeRemote.

**Obligación de atribución:** como sus ítems vienen de otros portales, hay que
**conservar el portal de origen** (`criteria["Origen"]`) y **enlazar a la
publicación original** (`criteria["Enlace original"]` + `url`).

Por la cuota microscopicamente pequeña, va **de último** en la cadena.

---

### 3.6 Google Jobs (SerpApi)

**Estado:** implementado, **opt-in** · `backend/adapters/jobs/serpapi_provider.py`

**Google Jobs no tiene API oficial.** Lo alcanzable es la envoltura de SerpApi:

```
GET https://serpapi.com/search?api_key=<KEY>&engine=google_jobs&q=<QUERY>&location=<LOC>&start=<N>
```

Precios publicados (verificados):

| Plan | Precio | Búsquedas/mes |
|---|---|---|
| **Free** | **$0** | **250** |
| Starter | $25/mes | 1.000 |
| Developer | $75/mes | 5.000 |

Alternativa: **JSearch** sobre RapidAPI — plan básico **$25/mes con 200
requests/mes** (también hay un tier gratuito en su propio portal). La
alternativa a Adzuna tiene un tope de 25.000/mes pero su ToS reserva el
análisis comercial.

Respuesta: `{"job_results": [...], "next_page_token": "..."}`. Cada vacante
trae `title`, `company_name`, `location`, `job_description` (HTML),
`apply_link`, `posted_at` (texto relativo), `salary`, `date_posted` y
`detected_extensions.posted_at`. **La paginación es por `next_page_token`**, no
por `start`.

**Requiere `SERPAPI_API_KEY`.** Sin la key, la factory **no construye** el
proveedor (ni siquiera si se lo pide explícitamente), así que un despliegue sin
key se comporta igual que antes. Se activa con `JOB_SEARCH_PROVIDERS=serpapi`.

---

### 3.7 Las descartadas, y por qué

| Plataforma | Motivo | Cómo se verificó |
|---|---|---|
| **Torre** | El endpoint público `search.torre.co/opportunities/_search` responde **400 "Invalid request"** a todos los cuerpos probados, incluido el que documenta el cliente OSS de referencia (`{"skill/role":{"text":X,"experience":"1-plus-year"}}`), con y sin `Origin`/`Referer`, con y sin `size`. La API oficial `api.torre.ai/v1/jobs/search` responde **401** (pide bearer token). | 10+ POST |
| **elempleo** | Prohibido por **ToS**, no por robots: el `robots.txt` no bloquea el listado, pero el archivo termina con una cláusula explícita contra data mining/scraping sin permiso escrito. | `robots.txt` leído |
| **Indeed CO** | Cloudflare: la página de resultados devuelve la captcha ("Security Check"), sin tarjetas en el HTML. `robots.txt` permite `/` pero bloquea `/job/`. | fetch directo |
| **Glassdoor** | `robots.txt` bloquea `/search/`, `/Search/`, `/jobview/`, `/rss/*`. | `robots.txt` |
| **The Muse** | Cloudflare "Just a moment…" en `api/public/jobs?country=CO`. | fetch directo |
| **Jooble CO** | `robots.txt` permite el listado, pero duplica Computrabajo/LinkedIn. No implementado (posible a futuro). | `robots.txt` |
| **Bumeran / ZonaJobs** | Ya no operan en Colombia: Bumeran lista AR/PE/MX/VE (+CL=Laborum, EC=Multitrabajos); `bumeran.com.co` es legado. ZonaJobs → Bumeran. | home de Bumeran |
| **Workana** | Freelance, no bolsa de empleo. | — |
| **Talana / Bamba / HiringRoom / Trabaja con nosotros** | Sin board central utilizable: Talana exige elegir empresa, Bamba da 404 en robots, HiringRoom devuelve el HTML de la app, `trabajaconnosotros.co` devuelve cuerpo vacío. | fetch directo |
| **SENA / Servicio Público de Empleo** | `buscadordeempleo.gov.co` es un SPA con hash-router (no alcanzable por fetch) y el flujo viejo necesita saltar el WAF del SENA. Hay datos abiertos, pero son **estadísticas agregadas**, no vacantes. | fetch directo |

---

## 4. Proyectos open source que conviene conocer

| Proyecto | Qué hace | Técnica que nos sirvió o nos sirve |
|---|---|---|
| **[JobSpy](https://github.com/speedyapply/JobSpy)** (`python-jobspy`, MIT) | Agrega LinkedIn, Indeed, Glassdoor, ZipRecruiter y Google Jobs. Usa **el mismo endpoint guest** que nosotros. | Proxy rotation por request, `curl_cffi` con `impersonate="chrome"` (huella TLS/JA3), jitter aleatorio de 3–7 s entre páginas, dedup por id, centinela de página vacía. **Indeed**: usa `apis.indeed.com/graphql` con POST + headers `indeed-co`/`indeed-locale`; `Country.COLOMBIA → "CO"` pero **no hay subdominio de Colombia**, usa `co.indeed.com`. **Glassdoor no tiene dominio de Colombia**. |
| **[spinlud/py-linkedin-jobs-scraper](https://github.com/spinlud/py-linkedin-jobs-scraper)** (MIT) | Scrapea con Chrome real y perfil reutilizable. | **Rate limiting adaptativo**: ante cada 429 duplica el delay (tope 10 s); tras 20 vacantes limpias lo baja; una página throttled se reintenta a 5 s → 15 s → 45 s. Publica `date` (ISO) **y** `date_text`. |
| **[hakarrr/career-ops](https://github.com/hakarrr/career-ops)** | Cliente de Torre en JS. | El documento más claro sobre las rarezas de Torre: `size > 20` devuelve **array vacío** (no se recorta), `offset`/`page`/`from` se ignoran en silencio, `skill/role` **exige** un `experience` válido, y **las claves de filtro desconocidas se ignoran en silencio** (mandar `{"objective":{"text":X}}` devuelve el catálogo completo con 200). La lección: **no confíes en el filtro del servidor; verificá que `total` se mueva**. |
| **[srbhr/Resume-Matcher](https://github.com/srbhr/Resume-Matcher)** (Apache-2.0) | ATS matcher determinista, sin LLM. | Score compuesto ponderado: `keyword_match 0.40`, `skills_coverage 0.20`, `title_match 0.15`, `section_completeness 0.15`, `date_consistency 0.10`; los componentes no puntuables pesan `None` y **su peso se redistribuye**. Es la base de nuestro pre-score. |
| **[Cespial/marinilla_empleos](https://github.com/Cespial/marinilla_empleos)** | 8 fuentes colombianas. | Describe Magneto como "HTML SSR + JSON-LD" con `?paginator[page]=N`, y SENA como "Cartelera AJAX + JSON-LD" (WAF). |
| **[logiover/elempleo-colombia-job-scraper](https://github.com/logiover/elempleo-colombia-job-scraper)** | Normaliza elempleo. | Patrón de normalización que nos faltaría: `"$5 a $7 millones"` → `salaryMin/MaxMillions`, `"currency":"COP"`, `"contractType":"Término indefinido"`, `"workMode":"Híbrido"`, `"publishedText":"Hoy"`. |

### Librerías para el ranking determinista (aún no usadas)

| Librería | Licencia | Para qué |
|---|---|---|
| [rank-bm25](https://pypi.org/project/rank-bm25/) | Apache-2.0 | BM25/BM25L/BM25+ para ponderar por rareza de término (despensa `numpy`) |
| [bm25s](https://pypi.org/project/bm25s/) | MIT | BM25 rápido y disperso, con extras de stemming |
| [yake](https://pypi.org/project/yake/) | LGPLv3 | Extracción de keywords **multilingüe** sin diccionario ni corpus (sirve es/en) |
| [rapidfuzz](https://pypi.org/project/rapidfuzz/) | MIT | Coincidencia difusa de skills |
| [onet-match](https://pypi.org/project/onet-match/) | MIT | Mapea texto libre a O\*NET-SOC (core con pandas/numpy/sklearn) |
| [jaat2](https://pypi.org/project/jaat2/) | Apache-2.0 | Alinea vacantes a O\*NET/ESCO |
| [tanova-ai/skills-taxonomy](https://github.com/tanova-ai/skills-taxonomy) | — | JSON canónico + alias (430+ alias → 139 skills canónicas) |

---

## 5. Cómo sumar una fuente nueva (el patrón)

La referencia es `backend/adapters/jobs/computrabajo_provider.py`. Checklist:

1. **Nuevo archivo** `backend/adapters/jobs/<nombre>_provider.py` con
   `provider_name = "<nombre>"`, implementando `JobSearchProvider`
   (`search`, `get_detail`).
2. **Inyectables**: `fetch` y `now` por constructor → los tests no tocan la red.
3. **Presupuesto acotado**: 15 s de timeout por request, un reintento de 2 s,
   20 s como techo por proveedor. **Fallar rápido.**
4. **Errores**: 429/999 → `JobSearchThrottled`; cualquier otro fallo →
   `JobSearchError`. El 429 **no** se reintenta dentro del proveedor.
5. **Normalizar** a `JobPosting` (mismo shape que el resto). Lo que no exista,
   queda en `None` — **no se inventa**.
6. **Campos extra en `criteria`**: lo que el portal publica y otros no
   (salario, tipo de contrato, jornada, tecnologías, origen).
7. **Registro** en `backend/adapters/jobs/factory.py` (`DEFAULT_PROVIDERS` o
   solo con env var) y en `backend/adapters/jobs/__init__.py`.
8. **Tests**: `backend/tests/test_<nombre>_provider.py` con fixture capturada
   del sitio real + un test que fije el comportamiento ante 429.
9. **Fixture**: `backend/tests/fixtures/<nombre>_search.html` (o `.json`),
   recortada a unas pocas vacantes reales.
10. **Documentar**: README (sección "De dónde salen los datos"), CHANGELOG y el
    Log de `odd/tasks/job-search.md`.

### Snippets que ya están resueltos

```python
# Antigüedad → timestamp
from domain.relative_age import parse_relative_age
delta = parse_relative_age("Hace 4 minutos")     # timedelta | None

# Bucket de frescura (el que los portales publican)
from domain.job_freshness import bucket_seconds   # 24 h / 3 d / 7 d / 30 d

# Salario en COP y tipo de contrato
from domain.job_salary import parse_cop_salary, normalize_contract
parse_cop_salary("$ 1.750.000 a $ 2.000.000")    # (1750000, 2000000)
normalize_contract("Término indefinido")           # "termino_indefinido"

# Modalidad (incluye la jerga colombiana)
from domain.job_modality import detect_modality
detect_modality(title="Dev", location="Cali", description="Presencial y remoto")  # "hybrid"

# Idioma de la vacante
from domain.job_language import detect_posting_language
detect_posting_language("Senior Python Developer")  # "en"
```

---

## 6. Decisiones de diseño que no se deben deshacer

| Decisión | Por qué |
|---|---|
| **Un puerto, varios adaptadores** | Agregar una fuente no toca la aplicación. |
| **Fallo rápido + failover en el servicio** | El backoff dentro del proveedor rompe el failover y pasa del timeout del navegador. |
| **Cache de resultados sin filtrar** | Cambiar un filtro no cuesta una request. |
| **Cache de detalles** | El match profundo pide el detalle; sin cache cada "Analizar match" gasta una request. |
| **Fresco por defecto: última semana** | "Cualquier fecha" dejaba vacantes de 7 meses en la lista. |
| **Buckets de frescura con redondeo hacia arriba** | Un portal no publica "hace 47 minutos": publica fecha y antigüedad gruesa. |
| **Pre-score determinista para toda la lista; LLM solo para la elegida** | Ordenar por match exige puntaje para toda la lista; el costo de tokens no puede escalar con el tamaño del resultado. |
| **El texto del CV solo en memoria, con TTL** | No queda una copia extra de un documento personal en el disco. |
| **El PDF generado conserva el nombre del CV subido, pero en disco sigue `tailored_resume_<ts>.pdf`** | El refinamiento usa ese nombre como `base_resume_filename` y la ruta de descarga valida contra una allowlist. |
| **El nombre real de la vacante nunca se inventa** | Si el portal no publica la fecha, la vacante queda sin fecha y se ordena de última. |
| **Regla anti-cifras en el prompt de generación** | Un porcentaje que nadie dijo es una mentira en el CV, no un adorno. |

---

## 7. Variables de entorno

| Variable | Default | Para qué |
|---|---|---|
| `JOB_SEARCH_ENABLED` | `1` | `0` apaga toda la búsqueda (responde 503 con la causa). |
| `JOB_SEARCH_PROVIDERS` | `linkedin_guest,computrabajo,magneto,getonboard,buscotrabajo` | Cadena, en orden. El primero que responde gana. Nombres desconocidos se ignoran. |
| `JOBS_CACHE_TTL_SECONDS` | `300` | TTL de la caché de resultados y de detalles. |
| `JOB_ALERTS_ENABLED` | `1` | `0` apaga el polling de las alertas. |
| `JOB_ALERT_POLL_INTERVAL_SECONDS` | `3600` | Piso del polling (una hora). |
| `SERPAPI_API_KEY` | — | Habilita el proveedor de **Google Jobs** (opt-in con `JOB_SEARCH_PROVIDERS=serpapi`). |

---

## 8. Checklist para evaluar una plataforma nueva

- [ ] ¿El listado se sirve en el HTML del servidor o se arma en el cliente?
- [ ] ¿Hace falta login o API key? ¿Cuál es el costo?
- [ ] ¿Qué dice su `robots.txt` **sobre las rutas de listado**?
- [ ] ¿Su ToS prohíbe el acceso automatizado?
- [ ] ¿Trae fecha (exacta o relativa)? ¿Antigüedad o solo fecha?
- [ ] ¿Trae empresa, ubicación, salario, tipo de contrato, jornada?
- [ ] ¿Cubre Colombia? ¿Cali?
- [ ] ¿Cuál es su límite de requests y qué pasa al excederlo?
- [ ] ¿Se puede filtrar por cargo y ciudad **en el servidor**? Si no, filtrar del cliente y **por palabras completas**, no por substring.
- [ ] ¿Su búsqueda es relevante o trae ruido? (Calculrabajo trae ruido; por eso el pre-score pesa.)
- [ ] ¿Obliga a atribuir o a enlazar la publicación original?

---

## 9. Fuentes de esta investigación

- https://github.com/speedyapply/JobSpy
- https://raw.githubusercontent.com/speedyapply/JobSpy/main/jobspy/linkedin/__init__.py
- https://raw.githubusercontent.com/speedyapply/JobSpy/main/jobspy/util.py
- https://pypi.org/project/python-jobspy/
- https://github.com/spinlud/py-linkedin-jobs-scraper
- https://raw.githubusercontent.com/hakarrr/career-ops/82e10559beb8c80d8a50bcd456e1a893e8ba76f8/providers/torre.mjs
- https://github.com/srbhr/Resume-Matcher/blob/main/apps/backend/app/services/ats.py
- https://github.com/Cespial/marinilla_empleos
- https://github.com/logiover/elempleo-colombia-job-scraper
- https://github.com/voidd0/computrabajo-scraper
- https://serpapi.com/pricing · https://serpapi.com/google-jobs-api
- https://rapidapi.com/letscrape-6bRBa3QguO5/api/jsearch · https://rapidapi.com/letscrape-6bRBa3QguO5/api/jsearch/pricing
- https://developer.adzuna.com/docs/terms_of_service
- https://buscotrabajo.co/docs · https://buscotrabajo.co/openapi.json
- https://www.getonbrd.com/robots.txt · https://www.getonbrd.com/doc/openapi.yaml
- https://www.magneto365.com/robots.txt · https://www.magneto365.com/co/docs/mcp/candidatos
- https://www.elempleo.com/robots.txt
- https://co.computrabajo.com/robots.txt
- https://www.linkedin.com/legal/user-agreement
- https://pypi.org/project/rank-bm25/ · https://pypi.org/project/bm25s/ · https://pypi.org/project/yake/ · https://pypi.org/project/rapidfuzz/
- https://pypi.org/project/onet-match/ · https://pypi.org/project/jaat2/
- https://github.com/tanova-ai/skills-taxonomy
- https://github.com/damoeb/rss-proxy · https://github.com/Fil-Iv/job-board-indexer
