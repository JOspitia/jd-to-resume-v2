# Feature: Búsqueda y análisis de vacantes recientes

> Apartado nuevo en una rama nueva para buscar vacantes recientes (LinkedIn y plataformas de
> trabajo en LATAM), verlas ordenadas por antigüedad, ver los datos de la oferta y el match
> contra el CV base, y dejarlas listas para el flujo de generación de CV que ya existe.

Branch de trabajo: `feat/job-search` (sale de `main`).

## Specs

**S1** — "crear un nuevo apartado en una nueva rama para realizar el proceso de analizar vacantes en linkedin por ejemplo las más recientes". El apartado es una sección nueva del producto, en su propia rama.

**S2** — Búsqueda por cargo y ubicación. Ejemplo verbatim del usuario: "busco desarrollador de software y pongo cali, valle del cuuca me muestra las vacantes más recientes ejemplo subidas haces 5 minutos hace 10 min hace 1 hora".

**S3** — Cada resultado muestra su antigüedad relativa: "subidas haces 5 minutos hace 10 min hace 1 hora". El listado se ordena por las más recientes primero.

**S4** — Fuentes: "la que recomiendes diría yo que linkeding mayormente plataformas para trabajos en latam". LinkedIn como fuente principal; plataformas de empleo de LATAM como fuentes complementarias.

**S5** — Filtro por idioma y región: "tenigo nivel b1-b2 ingles por lo que no podría aplicar a todas las extranjearas". El usuario debe poder descartar vacantes a las que no puede aplicar por requisito de idioma.

**S6** — Alcance de la primera entrega, las tres capacidades pedidas: "las 3 que me diste datos de la oferta, match etc" — (a) datos de la oferta, (b) match contra el CV, (c) búsquedas guardadas y alertas de vacantes nuevas.

**S7** — Ubicación en la UI: "Pestaña nueva en ToolApp".

**S8** — Flujo de entrada: "cargar mi cv luego decir buscar trabajo oalgo así y de ahí que en base al cv haga el match". El match se calcula contra el CV cargado, no contra un CV vacío.

**S9** — Filtros al estilo de las plataformas de empleo: "filtrar trabajos por filtro ahi se usaría ul filtro como el de computrabajo o linkedin o de las diferentes plataformas trabajos y ubicacion presencial remoto etc". Incluye ubicación y modalidad (presencial / remoto / híbrido).

**S10** — Orden del listado: "organizarlo de mayor mtach a menor".

**S11** — Acción por vacante: "dar la opción de recrear cv por oferta entonces haga el proceso de recreación del cv que hace actualmente pero pase los datos de esa vacante como parametro". La generación actual recibe los datos de la vacante elegida como parámetros.

**S12** — Búsquedas guardadas: el usuario puede guardar una búsqueda (cargo, ubicación, frescura, idioma, modalidad) y recuperarla después.

**S13** — Alertas: el usuario recibe aviso de las vacantes nuevas que aparecen en sus búsquedas guardadas. El polling nunca puede ser más frecuente que el piso configurado, porque el proveedor limita por IP y el polling es lo que más rápido lo agota.

## Tasks (work-unit commits)

- **T0** · *Spike de factibilidad de fuentes* · specs: S2, S3, S4
   - Probar con una query real ("desarrollador de software", "Cali, Valle del Cauca") cada fuente candidata.
   - Confirmar: respuesta, campos disponibles, formato de fecha/antigüedad, límites de rate.
   - Entregable: decisión de proveedor primario y de respaldo registrada en el Log.
   - Sin cambios de código de producción.

- **T1** · *Dominio + proveedores de búsqueda* · specs: S2, S3, S4
   - Entidad `JobPosting` y puerto `JobSearchProvider` en `backend/ports/`.
   - Proveedor principal + proveedor de respaldo, normalizador común y parser de antigüedad relativa a timestamp.
   - Commit: `feat(jobs): add JobSearchProvider port and providers`.

- **T2** · *API de búsqueda y detalle* · specs: S2, S3, S5, S9
   - `POST /api/jobs/search` con scope propio en `rate_limit.py` y cache en memoria con TTL.
   - `GET /api/jobs/{id}` para descripción completa.
   - Filtros de idioma, región, ubicación y modalidad (presencial / remoto / híbrido).
   - Commit: `feat(jobs): add job search and detail endpoints`.

- **T3** · *Match de vacante contra CV base* · specs: S6, S8, S10
   - Pre-puntaje determinista (sin LLM) para todas las vacantes, suficiente para ordenar de mayor a menor match.
   - Match profundo con el orquestador LLM existente, a demanda sobre la vacante elegida: puntaje, brechas y sugerencia de enfoque.
   - El match usa el CV ya cargado en la sesión.
   - Commit: `feat(jobs): add job-to-resume match scoring`.

- **T4** · *Pestaña "Vacantes" en ToolApp* · specs: S1, S3, S5, S6, S7, S8, S9, S10, S11
   - Entrada: CV cargado + acción "Buscar trabajo".
   - Filtros de cargo, ubicación, modalidad, frescura, idioma y región.
   - Tarjetas con antigüedad relativa, ordenadas de mayor a menor match, y panel de detalle con los datos de la oferta.
   - Acción "Recrear CV por oferta" que lleva los datos de la vacante al flujo de generación existente.
   - Commit: `feat(jobs): add Vacantes tab to ToolApp`.

- **T5** · *Búsquedas guardadas y alertas* · specs: S6
   - Persistencia en SQLite (`sqlite3` de stdlib, sin dependencia nueva) de las búsquedas guardadas y de las vacantes ya vistas.
   - Polling de baja frecuencia con cache: nunca más seguido que el piso configurable (por defecto 60 min), aunque el backend se reinicie.
   - La UI lista las búsquedas guardadas y avisa de las vacantes nuevas.
   - Interruptor `JOB_ALERTS_ENABLED=0` para apagar el polling.
   - Commit: `feat(jobs): add saved searches and new-job alerts`.

- **T6** · *Tests, docs y cierre* · specs: S1-S7
   - Tests de parser de antigüedad, normalizador, contrato de proveedores y endpoints.
   - README + CHANGELOG.
   - Commit: `test(jobs): cover job search providers and document the feature`.

## Log

- **L1** (input, verbatim): "actualmente tengo este proyecto, que sería para crear cvs de forma dinamica segun la solicitud de vacante o el rq escrito en el campo texto, tambien permite editar el yaml y diversas formas de generación del documento, ahora me gustaría crear un nuevo apartado en una nueva rama para realizar el proceso de analizar vacantes en linkedin por ejemplo las más recientes, es decir busco desarrollador de software y pongo cali, valle del cuuca me muestra las vacantes más recientes ejemplo subidas haces 5 minutos hace 10 min hace 1 hora se podría hacer? tocaría crear un bot para analizar linkedin o que se podría hacer? que recomiendas iniciar una planeación antes de implementar algo"
- **L2** (input, verbatim, respuesta a fuente): "la que recomiendes diría yo que linkeding mayormente plataformas para trabajos en latam tenigo nivel b1-b2 ingles por lo que no podría aplicar a todas las extranjearas"
- **L3** (input, verbatim, respuesta a alcance): "las 3 que me diste datos de la oferta, match etc"
- **L4** (input, verbatim, respuesta a ubicación UI): "Pestaña nueva en ToolApp"
- **L5** (input, verbatim, autorización): "si autorizo continuar"
- **L6** (decisión de arquitectura): puerto `JobSearchProvider` con proveedores intercambiables, en lugar de un bot monolítico de LinkedIn. Fuente principal = LinkedIn sin login (endpoint guest); respaldo = agregador de Google Jobs; complementarias = boards colombianos si el spike lo confirma. No se extiende `playwright_auth_adapter.py` a búsqueda: riesgo de restricción de la cuenta.
- **L7** (decisión de diseño): la vacante elegida se lleva al flujo existente cargando `jd` y `target_role` del `POST /api/generate`, sin cambiar el contrato de generación.
- **L8** (riesgo asumido, informado al usuario): el endpoint guest de LinkedIn está bloqueado en `robots.txt` y prohibido por el §8.2 del User Agreement; funciona técnicamente pero es zona gris legal. Mitigación: sin login, bajo volumen, cache, flag apagable, degradación al respaldo.
- **L9** (deuda detectada, fuera de alcance de este feature): `backend/.env` contiene credenciales reales de LinkedIn en texto plano. No se tocan en esta rama.
- **L11** (input, verbatim, cambio de requerimiento): "sería entonces cargar mi cv luego decir buscar trabajo oalgo así y de ahí que en base al cv haga el match tambien filtrar trabajos por filtro ahi se usaría ul filtro como el de computrabajo o linkedin o de las diferentes plataformas trabajos y ubicacion presencial remoto etc organizarlo de mayor mtach a menor, tambien dar la opción de recrear cv por oferta entonces haga el proceso de recreación del cv que hace actualmente pero pase los datos de esa vacante como parametro"
- **L12** (decisión de diseño, consecuencia de L11): ordenar de mayor a menor match exige puntaje para toda la lista, así que el pre-puntaje es determinista y sin LLM (solapamiento de keywords, idioma, modalidad, seniority); el match profundo con LLM queda a demanda sobre la vacante elegida. El costo de tokens no escala con el tamaño de la lista.
- **L13** (decisión de diseño, consecuencia de L11): el orden por antigüedad y el filtro de modalidad se resuelven del lado del servidor con los datos ya parseados (`posted_at`, texto de ubicación/título y criterios del detalle), sin depender de parámetros de filtro no verificados de LinkedIn.
- **L14** (evidencia del spike T0, 2026-12-04): el endpoint guest de búsqueda responde 200 con 10 tarjetas por página y paginación por `start`; trae antigüedad relativa con granularidad de minutos (`Hace 4 minutos`, `Hace 13 minutos`, `Hace 50 minutos`, `Hace 4 horas`); el filtro `f_TPR=r3600` / `r86400` funciona; el detalle trae descripción completa, criterios (seniority, tipo de empleo, sectores) y cantidad de solicitantes. Throttling: **HTTP 429 a la cuarta request en ~30 segundos**. La ubicación "Cali, Valle del Cauca" devuelve el departamento completo (Palmira, etc.) y "Colombia" trae más volumen.
- **L10** (evidencia de exploración): hoy los tres adapters de `backend/adapters/linkedin/` son solo de perfil; no existe ruta LinkedIn en `backend/routes/`; nada parsea antigüedad relativa; `requirements.txt` no tiene `requests`/`httpx`/`bs4`.
- **L15** (evidencia T1, 2026-12-04): commit `fae1d7a` — dominio, puerto y proveedor LinkedIn guest con stdlib. 66 tests nuevos en verde y suite completa del backend en verde (exit 0). El slice mide 2615 líneas authored porque los dos fixtures HTML reales (`backend/tests/fixtures/`) aportan la mayor parte; el código de producción son ~600 líneas.
- **L16** (decisión técnica T1): sin dependencias nuevas (`urllib` + regex con escaneo de profundidad para el HTML anidado de la descripción). Los tests inyectan `fetch` y reloj, así que no tocan la red.
- **L17** (evidencia T2, 2026-12-04): endpoints `POST /api/jobs/search` y `GET /api/jobs/{job_id}` con scopes de rate limit propios (`jobs-search`, `jobs-detail`), servicio con cadena de proveedores + cache + filtros deterministas, y cableado en `main.py`. Tests focalizados en verde y suite completa del backend en verde (exit 0).
- **L18** (decisión de diseño T2): la cache guarda los postings sin filtrar, así que cambiar un filtro no cuesta otra request al proveedor. Cuando todos los proveedores fallan y hay una entrada vencida, se sirve marcada como `stale`; si no hay nada, se propaga el error real (503) en vez de una lista vacía.
- **L19** (decisión de diseño T2): un posting sin fecha conocida no se descarta al filtrar por frescura — fecha desconocida no es fecha vieja — pero se ordena último.
- **L20** (decisión de diseño T2): modalidad e idioma se derivan del texto ya parseado (`unknown` es una respuesta válida y nunca se convierte en "presencial" ni en un idioma concreto). El idioma de la descripción usa `language.detect_language`; el del título usa una heurística de palabras de rol, porque un título es demasiado corto para el detector de documentos.
- **L21** (interruptor): `JOB_SEARCH_ENABLED=0` apaga la feature completa sin tocar código; `JOB_SEARCH_PROVIDERS` define la cadena y ignora nombres desconocidos.
- **L22** (evidencia T3, 2026-12-04): pre-puntaje determinista (`domain/job_prescore.py`), store en memoria del CV (`application/services/cv_text_store.py`), prompt y servicio de match profundo (`domain/job_match_prompts.py`, `application/services/job_match_service.py`), y los endpoints `POST /api/jobs/cv`, `POST /api/jobs/match` y el `cv_id` + `sort=match` de la búsqueda. Tests focalizados del feature: 222 en verde. Suite completa del backend en verde (exit 0).
- **L23** (decisión de diseño T3): el texto del CV vive solo en memoria con TTL y tope de entradas, no en disco: no hay una copia extra de un documento personal que nadie más lee. Si el servidor se reinicia, el front vuelve a subir el CV.
- **L24** (decisión de diseño T3): `sort=match` ordena por pre-puntaje y rompe empates por antigüedad. El pre-puntaje se calcula después del cache, así que ordenar por match no cuesta otra request al proveedor. El match profundo (1 llamada LLM) es solo para la vacante elegida.
- **L25** (decisión de diseño T3): el nivel de inglés exigido por la vacante lo devuelve el match profundo (`none|b1|b2|c1|c2|unknown`); no se inventa si la vacante no lo dice.
- **L26** (evidencia T4, 2026-12-04, smoke test en vivo contra el backend real): `POST /api/jobs/cv` devolvió `cv_id` con 2736 caracteres e idioma `en`; `POST /api/jobs/search` con `sort=match` devolvió 10 vacantes de LinkedIn guest ordenadas por pre-score (Senior Python Developer 100, Senior Java 50, Full-Stack Django+React 40, Junior AI 17); `POST /api/jobs/match` devolvió puntaje 55, resumen, strengths, gaps, `english_level_required: b2` y recomendación, usando el LLM real configurado.
- **L27** (defecto encontrado en el smoke test y corregido): el match profundo hacía un fetch del detalle al proveedor en cada llamada, sin cache, así que con el throttling de LinkedIn fallaba con 503 seguido. Se agregó cache de detalle con el mismo TTL del listado (y degradación a la entrada vencida cuando el proveedor rechaza). El primer match tras una búsqueda fresca puede seguir dando 503; el reintento usa la cache.
- **L28** (evidencia T4): `npm run build` del front compila sin errores; `npm run lint` no reporta ningún problema nuevo (los 8 que reporta son pre-existentes en `main`: refs durante render, `setState` en efecto y fast-refresh).
- **L29** (evidencia T5, 2026-12-04, smoke test en vivo contra el backend real): `POST /api/jobs/saved-searches` creó la búsqueda "Dev Cali"; el poll encontró vacantes nuevas reales, entre ellas "Solidity Developer - Remote Work" con `Hace 55 minutos`; el segundo poll responde **429** diciendo exactamente cuándo puede volver a correr; `GET .../new` devuelve lo encontrado; el borrado elimina la búsqueda y sus vacantes vistas.
- **L30** (decisión de diseño T5): el piso de polling vive en el servicio de alertas, no en el router, y el `last_polled_at` se persiste en SQLite, así que el piso sobrevive un reinicio del backend. Un proveedor que rechaza igual consume el piso: el piso protege al proveedor, no premia el fallo.
- **L31** (decisión de diseño T5): la tabla de vacantes vistas guarda también el payload (título, empresa, ubicación, antigüedad, url) para poder mostrar lo nuevo sin pedir el detalle de cada vacante al proveedor — el detalle es el recurso escaso.
- **L32** (decisión de diseño T5): el polling es manual desde la UI (botón "Buscar nuevas"), no hay scheduler en background. Motivo: un hilo de polling en el proceso del backend se duplica con `uvicorn --reload` y es la vía más rápida de agotar el límite por IP. `poll_all()` existe en el servicio pero no se expone por HTTP.
- **L33** (interruptor): `JOB_ALERTS_ENABLED=0` apaga las alertas; `JOB_ALERT_POLL_INTERVAL_SECONDS` fija el piso (3600 s por defecto). La base SQLite vive en `backend/output/jobs.sqlite3`, dentro del directorio ignorado por git.
- **L34** (evidencia T6, 2026-12-04): `README.md` gana la sección "Vacantes: buscar y analizar ofertas recientes" (cómo se usa, filtros, los dos niveles de match, "Recrear CV por oferta", búsquedas guardadas y el piso de polling, variables de entorno y de dónde salen los datos), más el item 8 en "Features", las nueve filas nuevas en la tabla de "Endpoints", el árbol de "Estructura del proyecto" y las cinco variables nuevas en "Variables de entorno". `CHANGELOG.md` gana la entrada de la sesión. Verificación: suite completa **726 passed in 41.17s**, `npm run build` limpio, `npm run lint` con los mismos 8 problemas pre-existentes de `main`.
- **L35** (commits de la feature): `fae1d7a` (T1 dominio + puerto + proveedor), `4a27ad6` (T2 endpoints de búsqueda y detalle), `cd718cd` (T3 pre-puntaje + match profundo), `7c32187` (fix de cache de detalle, encontrado por el smoke test), `b41b071` (T4 pestaña "Vacantes" en el front), `f399ac3` (T5 búsquedas guardadas y alertas). Cada commit es una unidad revisable con sus tests.
- **L36** (research, 2026-12-04): se comparó nuestra implementación con JobSpy, `spinlud/py-linkedin-jobs-scraper` y `srbhr/Resume-Matcher`. Las 10 mejoras accionables, con fuentes, quedaron en `odd/tasks/job-search-improvements.md`; commit `d8b9200`.
- **L37** (decisión humana, 2026-12-04): "como recomiendes o veas mejor" para las mejoras, y "las que veas que tambien sean facil de implementar" para el segundo proveedor, mencionando Computrabajo. Se implementaron las 5 mejoras sin dependencias nuevas + el pre-score ponderado + el proveedor de Computrabajo.
- **L38** (verificación de robots.txt, 2026-12-04): el `robots.txt` de `co.computrabajo.com` **no** bloquea las rutas de listado (solo las variantes con `*q=`, `*pubdate=`, `*sal=` y directorios puntuales). El de `elempleo.com` hace `Disallow: /` → queda fuera. Live check: `/trabajo-de-desarrollador-en-cali` responde 200 con 20 vacantes reales.
- **L39** (defecto real encontrado por el usuario, 2026-12-04): con el backoff 5/15/45 s y 20 s de timeout por intento, una búsqueda throttled tardaba ~66 s en **un** proveedor, más allá del timeout del navegador (60 s), y el mensaje que veía el usuario era "timeout" en vez de la causa. El backoff además impedía el failover que ya existía. Corrección: presupuesto explícito (15 s de timeout, un reintento de 2 s, 20 s por proveedor) y failover inmediato a la siguiente fuente. Commit `381b574`.
- **L40** (evidencia T7/T8, 2026-12-04): cadena por defecto `linkedin_guest,computrabajo`. Smoke test en vivo: LinkedIn **3.09 s** con 10 vacantes y pre-score (Senior Python Developer 90); Computrabajo **0.75 s** con 20 vacantes de Cali ("Hace 10 horas", "Ayer", "Hace 7 días") y detalle en 0.46 s con descripción y criterios; con un 429 en el primer proveedor la cadena pasó a la segunda fuente en **0.56 s**. Suite completa: **868 passed in 42.56s**.
- **L41** (decisiones de diseño T7/T8): el pre-score es un compuesto ponderado con **redistribución de peso** (un componente no puntuable no cuenta como cero). Los freshness son buckets de 24 h / 3 d / 7 d / 30 d con redondeo hacia arriba, y la UI ofrece exactamente esos. "Presencial y remoto" es híbrido; un par excluyente sigue siendo `unknown`. El parser entiende "Ayer".
- **L42** (mejora de UX, commit `e65e779`): si el detalle de una vacante falla, el panel muestra lo que el listado ya sabía y **mantiene "Recrear CV por oferta"**: la acción no se esconde detrás de un fallo que no tiene que ver con ella.
- **L43** (commits de T7/T8): `381b574` (proveedor de Computrabajo, presupuesto acotado, pre-score ponderado, modalidad colombiana, buckets) y `e65e779` (la acción de recrear sobrevive a un detalle fallido, buckets alineados en la UI, timeout del cliente por encima del peor caso de la cadena).
- **L44** (reporte del defecto del provider, 2026-12-04): el issue canónico es `Gentleman-Programming/gentle-ai#6360` (abierto, sin fix publicado). Se публиковало un comentario de ocurrencia con la evidencia observada (dos linajes, `authority.revision` vs `expected-revision`, cinco codificaciones del binding). Sin rutas, nombres de usuario, nombre del proyecto ni credenciales.
- **L45** (research de plataformas colombianas, 2026-12-04): se verificaron en vivo Magneto365 (robots permite el listado y `?paginator[page]`), Get on Board (feed XML keyless, `robots.txt` con `Allow: /`), BuscoTrabajo (`/api/v1/jobs`, keyless, `limit` máximo 3 y 25 req/día), Torre (POST sin auth, no verificable desde aquí), Indeed CO y Glassdoor (Cloudflare / robots bloquea `/search/`), elempleo (prohibido por ToS, no por robots), SENA/SPE (SPA con WAF, no verificable), Bumeran y ZonaJobs (ya no operan en Colombia).
- **L46** (evidencia T12, 2026-12-04): commit `c49bda4`. Cadena por defecto `linkedin_guest,computrabajo,magneto,getonboard`. Medición en vivo por proveedor: LinkedIn 10 vacantes en 3.26 s, Computrabajo 20 en 0.66 s, Magneto 20 en 2.9 s (con empresa, tipo de contrato y rango salarial en COP), Get on Board 1 en 0.8 s (feed de 969 jobs, 134 con Colombia, filtrado del lado del cliente). Suite completa: **998 passed in 47.45s**.
- **L47** (decisión de diseño T12): Magneto no publica fecha en el HTML del listado (se rellena del lado del cliente), así que sus vacantes quedan con fecha desconocida y se ordenan últimas en vez de fingir una antigüedad. Get on Board no es filtrable por query: el proveedor filtra por keyword y ubicación del lado del cliente y corta el resultado.

- **L48** (input, verbatim, 2026-12-05): "tambien creería que google jobs debería tener un api o algo así" y "continuar con lo de implementar lo de las plataformas".
- **L49** (research verificado en vivo, 2026-12-05): **no existe una API oficial de Google Jobs** — Google no publica API para su vertical de empleos (los resultados son parte del HTML de una búsqueda). La API alcanzable es el wrapper de SerpApi: `GET https://serpapi.com/search?api_key=<KEY>&engine=google_jobs&q=<Q>&location=<L>&start=<N>`. Sin clave la API responde **HTTP 401** `{"error": "Invalid API key..."}` (verificado). El plan gratuito son **250 búsquedas/mes** (precio publicado de SerpApi) y el siguiente plan cuesta $25/mes por 1000: cada request gasta una búsqueda, así que el proveedor es **opt-in** y no entra en la cadena por defecto. La paginación real es `next_page_token` —Google descontinuó el offset `start`— y SerpApi lo documenta en `serpapi_pagination.next_page_token`; el proveedor acepta las dos formas.
- **L50** (research verificado en vivo, 2026-12-05): **BuscoTrabajo es keyless**: `GET https://buscotrabajo.co/api/v1/jobs?search=<Q>&country=CO&cities=<CITY>&freshness=24h|48h|7d&limit=3&offset=<N>`; su `robots.txt` permite la ruta de la API y `/api/v1/countries` lista los países con sus ciudades (Cali y Bogotá incluidos). Verificado en vivo: `limit` está topado en **3** por request, `pagination.total` reporta el total y `offset` pagina; la ciudad se acepta sin acento (`cities=bogota`). La **muestra gratuita es diminuta**: a partir de ~8 requests la API responde **HTTP 429** `{"error":{"code":"rate_limit_exceeded","message":"Se alcanzó la cuota o capacidad de la muestra gratuita."}}`, que se mapea a `JobSearchThrottled` **sin reintento** (la cuota no se recupera en 2 s).
- **L51** (decisión de diseño, 2026-12-05): la cadena por defecto pasa a `linkedin_guest,computrabajo,magneto,getonboard,buscotrabajo`. **SerpApi queda fuera de la cadena por defecto** porque cada búsqueda gasta la cuota del mes: se activa con `JOB_SEARCH_PROVIDERS=serpapi` y `SERPAPI_API_KEY` presente. Sin `SERPAPI_API_KEY` la fábrica **no construye** el proveedor (ni siquiera si se pide por nombre) y la app se comporta exactamente como antes.
- **L52** (decisión de diseño, 2026-12-05): BuscoTrabajo agrega otras bolsas, así que sus ítems se publican con `source="buscotrabajo"`, la bolsa original en `criteria["Origen"]`, el enlace canónico del agregador en `criteria["Enlace original"]` y el **enlace a la publicación original** en el `url` (LinkedIn, Computrabajo y las demás exigen atribución y enlace a su propia publicación). Los parámetros `sources`, `modality` y `roles` de la API **no se envían**: la `JobQuery` no tiene campo de fuente, modalidad ni idioma, y el proveedor no adivina. La ventana de frescura se mapea a `24h`/`48h`/`7d` (la más pequeña que cubre lo pedido) y el `offset` sale de `query.start`. El detalle de ambos proveedores se responde desde la última búsqueda (no cuesta request).
- **L53** (evidencia, 2026-12-05): dos proveedores nuevos con solo stdlib (`adapters/jobs/serpapi_provider.py`, `adapters/jobs/buscotrabajo_provider.py`), registrados en `adapters/jobs/factory.py` y exportados en `adapters/jobs/__init__.py`; fixtures `backend/tests/fixtures/serpapi_google_jobs.json` y `backend/tests/fixtures/buscotrabajo_jobs.json`. **78 tests nuevos** (37 de SerpApi, 36 de BuscoTrabajo, 5 de la fábrica), todos offline: la red se inyecta con `fetch` y el reloj con `now`. Suite completa desde la raíz del repo: **1081 passed, 1 failed in 53.68s** — el único fallo es una aserción previa de `backend/tests/test_computrabajo_provider.py` (`test_the_default_chain_is_linkedin_first_and_computrabajo_as_the_fallback`) que fija la cadena por defecto en 4 proveedores; con esa línea actualizada (en una copia temporal, fuera del repo) la suite queda en **1082 passed in 54.76s**.

- **L54** (decisión de diseño, 2026-12-05): la tabla `seen_postings` de BuscoTrabajo y la de Get on Board guardan el payload (título, empresa, ubicación, antigüedad, url) además del id, para poder mostrar lo nuevo sin pedir el detalle de cada vacante al proveedor — el detalle es el recurso escaso.
- **L55** (documentación, 2026-12-05): commit `ebec9bb`. Se agrega `docs/research-vacancy-sources.md` con todo lo verificado en vivo sobre dónde buscar vacantes en Colombia: una ficha por plataforma (URL, robots, ToS, markup real, campos, límites y si quedó implementada o descartada), los proyectos open source comparados y la técnica que aporta cada uno, el checklist para evaluar una fuente nueva, las decisiones de diseño que no hay que deshacer y todas las fuentes citadas. El README lo enlaza.
- **L56** (verificación de la interfaz, 2026-12-05): el error `Cannot read properties of null (reading '1')` que apareció en la consola del front durante una recarga en caliente **no es un defecto del código**: es el desajuste de orden de hooks que React reporta cuando un módulo que cambió la cantidad de hooks se recarga en caliente (agregué un `useEffect` y un `useRef` a `useJobSearch` mientras la sesión estaba viva). Con la recarga siguiente el error desaparece y el log del front queda limpio. El código actual no tiene accesos por índice que puedan fallar.
