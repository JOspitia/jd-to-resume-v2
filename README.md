# Resume Tailor AI v2.5 — Adaptador ATS multilingüe con RenderCV + Iteración

<div align="center">

[![React](https://img.shields.io/badge/Frontend-React_19_+_Vite_+_Tailwind-61DAFB?logo=react&logoColor=black)](https://react.dev/)
[![shadcn/ui](https://img.shields.io/badge/UI-shadcn--ui_new--york_+_Radix-000?logo=shadcnui)](https://ui.shadcn.com/)
[![FastAPI](https://img.shields.io/badge/Backend-FastAPI_+_Python-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![RenderCV](https://img.shields.io/badge/PDF-RenderCV_+_Typst-0055FF?logo=python&logoColor=white)](https://github.com/sinaatalay/rendercv)
[![Multi-LLM](https://img.shields.io/badge/AI-DeepSeek_%7C_OpenAI_%7C_Gemini-FF5E00)](https://aistudio.google.com/)

**Sube tu CV base + la descripción de la vacante y la IA reescribe, reorganiza y re-empaqueta tu trayectoria real en un PDF vectorial ATS-friendly, auditable e iterativo.**

[Arquitectura](#arquitectura) · [Features](#features) · [Pipeline](#pipeline-de-generacion) · [API](#endpoints) · [Setup](#instalacion-y-configuracion) · [Variables .env](#variables-de-entorno)

</div>

---

## Qué es

`jd-to-resume` es una plataforma full-stack que **no inventa experiencia**: toma tu CV real (PDF) más la descripción de una vacante y produce un PDF nuevo, reestructurado, con palabras clave alineadas a la JD y un puntaje ATS verificable. Funciona con tres motores de LLM en cadena (proveedor primario OpenAI-compatible → fallback Gemini multi-modelo), cuatro plantillas tipográficas vectoriales y un ciclo de refinamiento preservando el último PDF generado como base.

El frontend es una SPA con shadcn/ui (estilo new-york) sobre Radix, decorada con una capa *neo-brutalist* (`rm-box` / `rm-btn` con sombra dura 4×4). Tiene dos vistas: una landing pública y la herramienta (ToolApp) donde ocurre todo el flujo.

---

## Dominios soportados (v2.6+)

El selector de la barra superior derecha de **ToolApp** te deja elegir el perfil del CV antes de subirlo. El backend compone el prompt a partir de la *игра* (juego / "game") correspondiente en `backend/domain_games/`:

| Игла | Para quién | Categorías de skills (ES) | Markers característicos |
|---|---|---|---|
| `tech` *(default)* | Ingenieros de software, full-stack, data/ML, DevOps, QA | *Lenguajes & Frameworks · DevOps & Automatización · Bases de Datos & Cloud · Testing & QA · Frontend & UX Engineering* | FastAPI · Playwright · Kubernetes · PostgreSQL · Diseñé / Implementé / Refactoricé |
| `hr_recruiting` | Analistas de selección, talent acquisition, HRBP, employer branding, onboarding | *ATS & CRM · Sourcing & Estrategia de Canales · Screening & Assessment · Legislación Laboral & Compliance · Employer Branding & CX del Candidato · Onboarding & Retención* | Workday · LinkedIn Recruiter · Greenhouse · Entrevista por Competencias · time-to-fill · Recluté / Headhunteé / Cerré ofertas |
| `psychology` | Psicólogos/as organizacional, clínico, educativo, social o forense | *Pruebas Psicotécnicas & Psicométricas · Evaluación & Diagnóstico Psicológico · Metodología de Selección · Intervención Terapéutica & Organizacional · Investigación, Docencia & Publicaciones · Ética & Deontología Profesional* | 16PF · DISC · MMPI-2 · 16PF + Wartegg · TCC · psicoeducación · BDI-II · consentimiento informado |
| `general` | Atención al cliente, ventas, caja, reposición, exhibición, impulso, almacén y operaciones | *Atención al Cliente & Ventas · Caja, Facturación & Inventarios · Exhibición & Reposición · Cumplimiento de Metas & Resultados · Trabajo en Equipo & Servicio · Herramientas & Sistemas · Disponibilidad & Mobilidad* | Atención al cliente · cierre de ventas · manejo de caja · arqueo de caja · facturación · merchandising · reposición · fidelización · cumplimiento de metas |

- **Default = `tech`** cuando no seleccionás nada: preserva exactamente la salida de v2.5 (los prompts legacy viven ahora en `backend/domain_games/tech.py` byte-for-byte).
- **API contract**: `/api/generate` y `/api/analyze-ats` aceptan `domain_game` opcional (string). Valores fuera de `{tech, hr_recruiting, psychology, general}` se rechazan con HTTP 422.
- **Audit ATS** usa la misma игра: las *actionable_tips* y los *matched/missing keywords* dejan de sugerir *“añade Docker”* sobre un CV de Psicología.
- Agregar una nueva игра (p. ej. *marketing*, *finance*, *design*) es un único archivo en `domain_games/` registrado en `__init__.py`.

### El perfil `general` (servicio, ventas y operaciones)

Es el perfil para quien **no viene de tecnología, selección ni psicología** y se postula a un cargo de atención al cliente, comercial o de operaciones: venta en tienda, mostrador, caja, reposición, exhibición, impulso, almacén o auxiliar de servicio. El prompt vive en `backend/domain_games/general.py` y sigue el mismo esqueleto de reglas que el resto de juegos, con tres reglas propias:

1. **Traducción comercial de experiencias no comerciales** (regla 22). El candidato no necesita experiencia en ventas: lo que hizo se reformula en el lenguaje del cargo sin perder un solo dato. Las cuatro traducciones por defecto son *entrevistar/evaluar candidatos → identificar necesidades y perfilar personas*, *atender usuarios → manejo de clientes, empatía y resolución de quejas*, *seguimiento de indicadores → control de metas y resultados*, y *coordinación operativa → organización, orden y cumplimiento de tiempos*.
2. **Información práctica** (regla 23). Disponibilidad de horario y de turnos (incluidos fines de semana), ciudad de residencia o disposición a desplazarse, y moto o licencia de conducción se incluyen **solo si el CV base las respalda**, en la categoría de skills *Disponibilidad & Mobilidad* y/o en el campo `location`.
3. **Checklist final** (regla 24). Los seis chequeos finales —resumen corto sin jerga ni adjetivos vacíos, vocabulario de servicio, cifras, traducción comercial, taxonomía de skills e información práctica— se repiten literalmente en el prompt para que el modelo los verifique antes de responder.

El resto del prompt aplica las reglas de siempre: **cero alucinación** (si el candidato nunca Manejó caja, “manejo de caja” no aparece en el CV), verbs de acción concretos (*Atendí, Asesoré, Cerré, Arqué, Repuse, Reposé, Fidelicé*), cifras de servicio (personas atendidas, % de meta cumplida, candidatos gestionados, tiempos reducidos) y el vocabulario que repiten las ofertas: *atención al cliente, asesoría comercial, ventas, cumplimiento de metas, manejo de caja, facturación, arqueo de caja, inventarios, exhibición de productos (merchandising), reposición, cierre de ventas, fidelización de clientes, trabajo en equipo, manejo de inconvenientes*.

---

## Editor YAML (v2.7+)

Permite revisar y editar el resultado del LLM (en formato YAML) **antes** de renderizar el CV. Sirve para hacer ajustes manuales (fechas, skills, bullets) sin gastar otra llamada al LLM.

### Flujo

1. El usuario marca el checkbox **"Editar respuesta de la IA antes de generar el CV (formato YAML)"** en la barra de opciones de `ToolApp`.
2. Click en `GENERATE TAILORED RESUME` — el backend corre el LLM como siempre, pero en lugar de renderizar el PDF emite un evento SSE:
   ```json
   {"step": "YAML Ready for Review", "progress": 100, "yaml": "<YAML completo>", "yaml_ready": true}
   ```
3. Se abre el **panel de editor** con un textarea monospace (min-h 420px, resizable) pre-poblada con el YAML, más un área de error inline.
4. El usuario edita libremente el YAML y elige una de las **3 acciones**:
   - **Generar CV** → `POST /api/render-from-yaml` con el YAML actual. Devuelve `download_url` y muestra la UI de éxito (PREVIEW, DOWNLOAD, ATS audit).
   - **Descartar y regenerar YAML** → re-invoca `/api/generate?edit_before_generate=true`. La LLM corre de nuevo y emite un nuevo `yaml_ready`.
   - **VALIDAR YAML (Sin generar CV)** → `POST /api/analyze-yaml` con el YAML actual. Muestra el resultado en el panel de AUDITORÍA ATS sin renderizar PDF.
5. **Auto-audit cuando `Validar automáticamente match ATS` también está activo:** después de `Generar CV`, el frontend descarga el PDF recién renderizado y corre `/api/analyze-ats` sobre ese mismo archivo (no sobre el upload original). Si la red falla, se swalloea silenciosamente y la tarjeta de éxito queda visible.

### Contrato del YAML

- Es el output completo de la LLM serializado con `yaml.safe_dump(allow_unicode=True, sort_keys=False)`. Unicode se preserva, el orden de inserción también (la textarea se ve human-curated, no alfabética).
- El mismo JSON que produce la LLM, pero en YAML. Tiene `name`, `summary`, `experience[]`, `skills[]`, `education[]`, `projects[]`, `achievements[]`, `section_labels`.
- Si la YAML no es válida al re-renderizar (`POST /api/render-from-yaml`), el endpoint devuelve **HTTP 400** con el error del parser; el editor no se cierra y el error aparece en el área inline.
- El flag `domain_game` propaga end-to-end: la sección de headers del PDF se compone con `game.section_labels_es` (o `en` si `force_language='en'`). Auditar un YAML de Psicología con la auditoria de Psicología (16PF, DISC, etc.), no de Tech.

### Por qué YAML y no JSON

- YAML es más legible para no-técnicos (sangría, sin comillas obligatorias).
- Comentarios con `#` son legales — el usuario puede dejar notas para sí mismo.
- Roundtrip perfecto con `yaml.safe_load` / `yaml.safe_dump` preservando el orden y los caracteres Unicode.

---

## Color de acento (v2.8+)

El CV ya no tiene que ser blanco y negro puro. Junto al selector de **Plantilla** hay un selector de **Color de acento** con seis paletas (azul marino, verde azulado, verde bosque, granate, ciruela y gris pizarra) más la opción *Sin color*, que conserva el output histórico.

El color tiñe **tu nombre, los títulos de sección y los enlaces**. Nada más.

### Por qué no rompe los filtros ATS

| Regla | Cómo se cumple |
|---|---|
| El cuerpo del texto sigue negro | La paleta solo toca `name`, `section_titles`, `links`, `headline` y los tonos secundarios. `body` es siempre `rgb(0,0,0)`. |
| Ningún fondo detrás del texto | RenderCV aplica el color como `fill:` del **texto**; la línea bajo el título es un `box` aparte. No hay bloques sombreados que traguen la capa de texto. |
| Nada depende solo del color | Los títulos de sección siguen en negrita, con cuerpo mayor (1.4em) y su línea. Impreso en B/N el CV mantiene la misma jerarquía visual. |
| Una sola columna | El color no toca la maquetación: mismo `theme`, mismos márgenes, mismos espaciados. |
| Texto seleccionable | El PDF sigue siendo vectorial con capa de texto real (0 imágenes). |
| Contraste legible | Cada tono pasa **WCAG AA (≥4.5:1)** contra blanco. Lo garantiza `backend/tests/test_design_palettes.py`. |

Verificación real: renderizando **el mismo YAML** con y sin acento, el texto extraído del PDF es **idéntico carácter por carácter** (1867 chars en ambos casos) — solo cambia la tinta.

### API

```bash
# Catálogo de plantillas + paletas (fuente de verdad del frontend)
curl http://localhost:8000/api/design-options

# Generar con acento
curl -X POST http://localhost:8000/api/generate \
  -F "file=@cv.pdf" -F "jd=..." -F "theme=sb2nov" -F "accent=navy"
```

- `accent` acepta `none` (default) o cualquiera de `navy`, `teal`, `forest`, `burgundy`, `plum`, `slate`. Un valor desconocido devuelve **HTTP 422**.
- `POST /api/render-from-yaml` acepta el mismo parámetro, así que el editor YAML también produce el CV coloreado.
- Las paletas viven en `backend/design_palettes.py`: un solo lugar con la tabla de colores, el cálculo de contraste y las variables CSS que consume el template HTML de Playwright.

---

## Cambiar solo el diseño (sin que la IA reescriba el texto)

Cada vez que el pipeline corre, la IA reescribe el CV: cambiar la plantilla y volver a generar te devolvía **otro texto**, no el mismo CV con otra piel.

Por eso la tarjeta de resultado tiene su propio botón **"🎨 Cambiar diseño (sin tocar el texto)"**. Abre un panel con la plantilla y el color, y al aplicar:

- se vuelve a renderizar **el mismo YAML** que produjo el PDF que ya tenés,
- **no se llama al LLM** (el endpoint `/api/render-from-yaml` parsea el YAML y lo pasa directo al renderer),
- el preview y el link de descarga apuntan al nuevo PDF,
- el diseño elegido queda como selección global, así una regeneración posterior usa el mismo estilo.

### Qué cambia y qué no

| | Texto | Maquetación |
|---|---|---|
| Cambiar el **color** | Idéntico, palabra por palabra | Solo la tinta |
| Cambiar la **plantilla** | Las mismas palabras; cada plantilla formatea fechas y enlaces con su propio estilo (inherente a la plantilla, no a la IA) | Cambia por completo, como es lógico |

**Medido sobre el flujo real de la UI:** el PDF generado por la IA y el rediseñado dan **1906 caracteres de texto extraído idénticos byte a byte** (258 palabras), 0 imágenes y el mismo rango horizontal (una sola columna). Solo cambian los colores: `#000000` → `#1b3a5c` (nombre y títulos) + `#49617d` (enlaces).

### API

```bash
curl -X POST http://localhost:8000/api/render-from-yaml \
  -F "yaml_content=$(cat cv.yaml)" -F "theme=sb2nov" -F "accent=navy"
```

Sin `yaml_content` no hay nada que renderizar; el endpoint nunca llama al LLM.

---

## Carta de presentación

El mismo CV y la misma vacante que producen el PDF **también producen una carta de presentación**. Es un entregable aparte, no un flag: una carta es una narrativa y un CV es un documento estructurado, así que el prompt, el contrato de respuesta y el presupuesto de rate limit son distintos.

### Cómo se usa

En `ToolApp` el primer control es **¿Qué querés generar?**:

| Opción | Qué produce | Qué se ve |
|---|---|---|
| **CV adaptado** | El PDF optimizado para ATS (el flujo original, sin cambios). | Secciones 1-4 + resultados con preview, descarga, auditoría y editor YAML. |
| **Carta de presentación** | Una carta en texto, lista para copiar y pegar en la postulación. | Secciones 1-3 (compartidas) + **Opciones de la carta** + panel con la carta, botón de copiar y descarga `.txt`. |

Las dos opciones comparten el perfil, el CV y la vacante porque leen lo mismo. Lo que cambia es el bloque de opciones (el tema y el color de acento no significan nada en un texto; el tono, la longitud, la empresa y el idioma sí) y el CTA de la barra inferior.

### Opciones de la carta

| Opción | Valores | Qué hace |
|---|---|---|
| **Empresa** | texto libre | Cuando está, la carta saluda a la empresa por nombre y arguye el match contra ella. Cuando está vacía, saluda al equipo de selección de forma neutra — **nunca** inventa un nombre. |
| **Tono** | Profesional · Persuasiva · Cercana · Directa | El registro de la carta. |
| **Longitud** | Corta (120-180) · Media (220-320) · Larga (350-450 palabras) | El presupuesto de palabras. |
| **Idioma** | Idioma de la oferta · Español · Inglés | Por defecto sigue el idioma de la vacante, igual que el CV. |
| **Diseño del PDF** | Clásica · Moderna · Lateral | Los tres miran el CV: encabezado centrado con cuerpo serif, encabezado a la izquierda con cuerpo sans, o columna de contactos a la izquierda. |
| **Color de acento** | Sin color · Azul marino · Verde azulado · Verde bosque · Granate · Ciruela · Gris pizarra | **El mismo catálogo que el CV**, con las mismas reglas: solo tiñe el nombre, la regla y los enlaces; el texto del cuerpo sigue negro. |

### Los contactos y el LinkedIn

El bloque de contactos de la carta (encabezado y firma) se arma **con datos reales, nunca con lo que diga el modelo**:

1. Lo que el usuario escribió en **LINKS (opcional)** de la sección LA VACANTE.
2. Si no, lo que se extrajo del propio PDF del CV (email, teléfono, LinkedIn, GitHub, portafolio).

El modelo solo aporta el **nombre** del candidato. El backend reescribe la firma con los contactos verificados, así que una carta no puede inventar un teléfono, un correo ni una URL.

El LinkedIn se imprime como `linkedin.com/in/<slug>` y no como la palabra "LinkedIn": los rastreadores de ATS leen la capa de texto del PDF, no las anotaciones de enlace, y una URL partida en dos se lee como una URL rota. En el PDF sale como enlace clicable.

### La carta en PDF

Es un PDF de una página, generado con el mismo Chromium headless que usa el renderizador HTML del CV, y con las mismas reglas de seguridad ATS: una sola columna, texto seleccionable, el cuerpo sin relleno de color y las URLs en su propia línea.

El archivo se guarda como `cover_letter_<timestamp>.pdf` y se sirve por la misma ruta endurecida `/api/download/{filename}` que los CV, con su regex de allowlist ampliado a los dos prefijos.

### Cómo está escrita

El prompt vive en `backend/domain/cover_letter_prompts.py` y tiene reglas propias, porque una carta falla de otra forma que un CV:

- **La carta tiene que añadir algo que el CV no dice.** El reclutador ya tiene el CV; repetir sus bullets es peor que no mandar carta. La carta escoge los **dos o tres** requisitos que más pesan en la vacante y argumenta cada uno.
- **Cero invención.** Cada frase que nombre una habilidad, una herramienta, una cifra, una empresa o una fecha tiene que ser rastreable al CV base. Si no se puede rastrear, la frase no se escribe.
- **Sin frases vacías.** "Persona dinámica y proactiva", "gran capacidad de adaptación", "excelente compromiso" y "apasionado por el servicio" están prohibidos salvo que el CV las respalde.

#### Las cifras se verifican, no se piden

El prompt pide que la carta no invente cifras, pero **el prompt no basta**: la prosa es donde un modelo se desliza. Así que el backend lo verifica.

`backend/domain/letter_facts.py` extrae todas las cifras de la carta y las compara, **normalizadas**, contra el CV y contra la vacante. Normalizar importa, porque la misma cifra se escribe de varias formas:

| En el CV | En la carta | ¿Es la misma? |
|---|---|---|
| `50K+ lines of code` | `50.000 líneas` | Sí |
| `2K+ downloads` | `2.000 descargas` | Sí |
| `4.5/5-star` | `4,5 sobre 5` | Sí |
| `200 printers` | `200 impresoras` | Sí |

Si una cifra no tiene respaldo, la carta se corrige: primero se le pide al modelo un segundo borrador sin esas cifras; si el modelo insiste, se eliminan las oraciones que las llevan. Si el cuerpo entero quedara vacío, la API responde **502** en vez de devolver una carta con datos inventados.

No se verifican: los enteros pequeños (1 a 12, que son recuentos y ordinales, no métricas), las URL, los correos, los teléfonos y las cifras que salen de la vacante (que es un documento real).

- **Cifras, no adjetivos.** Una o dos métricas reales del CV (volumen atendido, % de meta, tiempo reducido).
- **Sin metatexto.** Nunca menciona el ATS, el scoring, la IA ni "esta carta". Quien escribe es el candidato, no un robot.
- **Ángulo por dominio.** Cada perfil aporta su propio enfoque: la carta de *tech* abre con el problema que el candidato resolvió de punta a punta, la de *hr* con la escala del proceso y la calidad de las decisiones, la de *psychology* con la población atendida y el rigor del método, y la de *general* con lo que el candidato le hace al cliente y cómo lo miden.
- **El vocabulario sale del perfil elegido**, no de otra disciplina: `game.skill_taxonomy_es` entra en el prompt, así que la carta de un candidato de ventas no dice "pruebas psicotécnicas".

### API

```bash
curl -X POST http://localhost:8000/api/cover-letter \
  -F "file=@mi-cv.pdf" \
  -F "jd=Ejecutivo Comercial..." \
  -F "domain_game=general" \
  -F "company_name=Tiendas Falabella" \
  -F "tone=professional" \
  -F "length=medium" \
  -F "language=auto" \
  -F "letter_style=classic" \
  -F "accent=navy" \
  -F "linkedin_url=https://linkedin.com/in/mi-perfil"
```

Respuesta:

```json
{
  "salutation": "Estimado equipo de Tiendas Falabella:",
  "opening": "...",
  "body": ["...", "..."],
  "closing": "...",
  "signature": "Nombre\n+57 300 000 0000 | correo@example.com\nlinkedin.com/in/mi-perfil",
  "plain_text": "la carta completa, lista para copiar",
  "contact": {
    "name": "Nombre",
    "email": "correo@example.com",
    "phone": "+57 300 000 0000",
    "linkedin": "https://linkedin.com/in/mi-perfil",
    "github": "",
    "portfolio": ""
  },
  "pdf_filename": "cover_letter_1712345678.pdf",
  "pdf_url": "/api/download/cover_letter_1712345678.pdf",
  "meta": {
    "word_count": 246, "language": "es", "domain_game": "general",
    "tone": "professional", "length": "medium",
    "letter_style": "classic", "accent": "navy"
  }
}
```

`plain_text` lo arma el backend a partir de los campos estructurados, no el modelo: así el texto que se ve en pantalla y el que se copia son exactamente el mismo.

Si el modelo devuelve algo ilegible (no es JSON, o le falta un campo), el endpoint responde **HTTP 502** con un mensaje legible en lugar de devolver una carta vacía. Si el PDF falla por lo que sea, la carta de texto se devuelve igual: el PDF es la comodidad, no la fuente de verdad.

---

## Vacantes: buscar y analizar ofertas recientes

La pestaña **Vacantes** de `ToolApp` es el paso previo a generar el CV: en vez de pegar a mano la descripción de una oferta, se buscan las vacantes publicadas recientemente, se comparan con tu CV y la que elijas entra al flujo de generación que ya existía.

**Qué hace**

- Busca vacantes por cargo y ubicación, con su **antigüedad relativa** ("Hace 4 minutos", "Hace 50 minutos", "Hace 4 horas") y ordenadas de más recientes a más antiguas.
- Filtra por **frescura**, **idioma** y **modalidad** (presencial / remoto / híbrido).
- Compara cada resultado con tu CV y los ordena de **mayor a menor match**.
- Explica el match de la vacante que elegiste: puntaje, fortalezas, brechas y el nivel de inglés que exige la oferta.
- **Recrea el CV por esa vacante** con un clic, en el flujo de generación de siempre.
- Guarda búsquedas y te avisa de las vacantes nuevas que aparecen.

No hace login en ninguna plataforma y no necesita API key.

### Cómo se usa

1. **Subís tu CV** (sección 1, *TU CV PARA COMPARAR*). El PDF se lee en el servidor; de él queda **solo el texto, en memoria**, con expiración. El backend devuelve un `cv_id` y el frontend lo usa para el match.
2. **Buscás** (sección 2): escribís un cargo (por ejemplo "desarrollador de software"), opcionalmente una ubicación ("Cali, Valle del Cauca"), ajustás los filtros y tocás **Buscar trabajo**.
3. **Elegís** una tarjeta del listado (sección 3): el backend trae la oferta completa (descripción, criterios y solicitantes).
4. **Analizás el match** (sección 5, botón *Analizar match con mi CV*): una sola llamada al LLM, y solo para la vacante que elegiste.
5. **Recreás el CV por oferta** (botón *Recrear CV por oferta*): la vacante viaja al formulario de generación y el flujo sigue igual que siempre.

### Los filtros

| Filtro | Valores | Qué hace |
|---|---|---|
| **Cargo** | texto libre | Se envía como `keywords` a la búsqueda. |
| **Ubicación** | texto libre | Ciudad, región o país. |
| **Frescura** | Cualquier fecha · Últimas 24 horas · Últimos 3 días · Última semana · Último mes | Ventana en segundos (`freshness_seconds`), redondeada hacia arriba al bucket que el portal publica. |
| **Idioma** | Cualquier idioma · Español · Inglés | Filtra por el idioma detectado de la vacante. |
| **Modalidad** | Cualquier modalidad · Remoto · Presencial · Híbrido | Filtra por la modalidad detectada (título, ubicación, descripción y criterios). |
| **Orden** | Más recientes primero · Mayor match primero | `sort=recent` o `sort=match`. |

La modalidad y el idioma se **derivan del texto ya parseado** de la oferta: cuando la vacante no lo dice, el valor es `unknown`, que nunca se convierte en "presencial" ni en un idioma concreto. Una vacante sin fecha conocida tampoco se descarta por frescura —fecha desconocida no es fecha vieja— pero se ordena última.

### Los dos niveles de match

| | Pre-score (en la lista) | Match profundo (de una vacante) |
|---|---|---|
| **Qué es** | Solapamiento de keywords entre el título de la vacante y tu CV. | Lectura completa de la oferta contra tu CV, hecha por el LLM. |
| **Cómo se calcula** | Determinista, en el backend, sin LLM. | Una llamada al orquestador LLM, a demanda. |
| **Cuándo corre** | En cada búsqueda con `cv_id`. | Solo cuando tocás *Analizar match con mi CV*. |
| **Qué devuelve** | `score` (0-100) + `matched_keywords` + `missing_keywords`. | `score`, `summary`, `strengths[]`, `gaps[]`, `english_level_required` y `recommendation`. |

El pre-score existe porque ordenar "de mayor a menor match" exige un puntaje para **toda** la lista, y una llamada al LLM por vacante no escala: el costo de tokens no crece con el tamaño del resultado. Es una **pista de ranking**, no un juicio; el match profundo es lo que explica el encaje. Y como el pre-score se calcula **después** de la caché, ordenar por match no le cuesta una request extra al proveedor.

El nivel de inglés que exige la vacante (`none` · `b1` · `b2` · `c1` · `c2` · `unknown`) lo devuelve el match profundo: es lo que dice la oferta, no una estimación del backend.

### "Recrear CV por oferta"

El botón **Recrear CV por oferta** (en el detalle de la vacante) arma el texto de la vacante —puesto, empresa, ubicación, modalidad, idioma, criterios y descripción— y lo pone en el campo `jd` del formulario de generación, con `target_role` = el título del puesto. Después cambia a la pestaña del CV.

**El contrato de `/api/generate` no cambia**: es exactamente el mismo `jd` que habrías pegado a mano, así que el pipeline, el prompt, el YAML y el PDF se comportan igual. Lo que cambia es de dónde sale el texto.

### Búsquedas guardadas y el piso de polling

- **Guardar**: escribís un nombre y tocás **Guardar búsqueda**. La búsqueda (cargo, ubicación, frescura, idioma, modalidad y el `cv_id` con el que se guardó) queda en SQLite, en `backend/output/jobs.sqlite3`.
- **Abrir**: el botón *Abrir* recarga los filtros de una búsqueda guardada en el formulario.
- **Avisar**: el botón **Buscar nuevas** consulta la fuente y muestra las vacantes que **no se habían visto** antes. Lo que se vio queda anotado con su título, empresa, ubicación, antigüedad y link, para poder mostrar lo nuevo sin pedirle el detalle a la fuente.
- **Borrar**: el botón *Borrar* elimina la búsqueda y las vacantes vistas.

**El piso de polling.** La fuente de vacantes limita por IP, y el polling es lo que más rápido agota ese límite. Por eso una búsqueda guardada **se consulta como máximo una vez por hora** (`JOB_ALERT_POLL_INTERVAL_SECONDS`, 3600 s por defecto). El piso vive en el servicio de alertas y el momento de la última consulta se persiste en SQLite, así que **sobrevive un reinicio del backend**: un piso que se olvidara al reiniciar golpearía justo a la fuente que está limitando. Un proveedor que rechaza igual consume el piso —el piso protege al proveedor, no premia el fallo—.

Si se consulta antes de que pase el piso, la API responde **HTTP 429** diciendo exactamente cuándo se puede volver a consultar, y la UI lo muestra.

**No hay scheduler en background.** El polling es manual, desde el botón *Buscar nuevas*. `poll_all()` existe en el servicio, pero no se expone por HTTP: un hilo de polling dentro del proceso del backend se duplica con `uvicorn --reload` y es la vía más rápida de agotar el límite por IP.

### Variables de entorno de la feature

| Variable | Default | Qué hace |
|---|---|---|
| `JOB_SEARCH_ENABLED` | `1` | `0` apaga la búsqueda de vacantes: no se registra ningún proveedor y la búsqueda responde **503** con la causa real. |
| `JOB_SEARCH_PROVIDERS` | `linkedin_guest,computrabajo,magneto,getonboard,buscotrabajo` | Cadena de proveedores separados por comas, en orden de consulta: el primero que responde gana. Los nombres desconocidos se ignoran, así que un typo no tumba el endpoint. `serpapi` se agrega solo si hay `SERPAPI_API_KEY`. |
| `JOBS_CACHE_TTL_SECONDS` | `300` | TTL de la caché de resultados y de detalles, en segundos. |
| `JOB_ALERTS_ENABLED` | `1` | `0` apaga el polling de las alertas de vacantes nuevas. |
| `JOB_ALERT_POLL_INTERVAL_SECONDS` | `3600` | Piso del polling: segundos mínimos entre dos consultas de la misma búsqueda guardada. |

### De dónde salen los datos (y qué límites tienen)

Hay **seis fuentes**, y el orden importa: la primera que responde gana.

**1. LinkedIn, por sus endpoints públicos** (`/jobs-guest/...`), los mismos que usa el sitio sin iniciar sesión. **No son una API oficial**: no hay contrato, no hay soporte y LinkedIn los bloquea en su `robots.txt` y prohíbe el acceso automatizado en su User Agreement. Conviene decirlo claro: el uso es por cuenta y riesgo de quien lo despliega, y el feature está pensado para uso personal y de bajo volumen. Además **limita por IP**: con unas pocas requests seguidas ya responde 429.

**2. Computrabajo Colombia** (`co.computrabajo.com`), que es la fuente local de verdad: vacantes de Cali y el Valle del Cauca con empresa, ubicación, salario, jornada, requisitos y antigüedad. Su `robots.txt` **no bloquea las rutas de listado** (solo las variantes filtradas y ordenadas), así que el listado es accesible.

**3. Magneto365**, uno de los portales más grandes de Colombia: su `robots.txt` permite el listado y su paginación, y es el único que publica empresa, **tipo de contrato** (`termino_fijo`, `obra_o_labor`…) y **rango salarial en COP**. No publica la fecha en el HTML, así que sus vacantes se ordenan de últimas.

**4. Get on Board**, feed XML sin clave con vacantes LATAM y fecha exacta. No se puede filtrar en el servidor: el proveedor filtra del lado del cliente por cargo y ubicación.

**5. BuscoTrabajo**, agregador sin clave que reúne LinkedIn, Computrabajo, Magneto, elempleo, Torre y Get on Board, con filtros de país, ciudad, frescura y origen. Su cuota de muestra es muy chica (responde 429 a las pocas consultas), así que es el último eslabón de la cadena. Cada vacante conserva el portal de origen y el enlace a la publicación original, como esos portales exigen.

**6. SerpApi (Google Jobs)**, **opt-in**: requiere `SERPAPI_API_KEY` y su plan gratuito da 250 búsquedas por mes. Google Jobs no tiene API oficial; esta es la envoltura de SerpApi. Se activa con `JOB_SEARCH_PROVIDERS=serpapi`.

**El presupuesto de cada proveedor es corto y explícito**: 15 s de timeout por request, un reintento de 2 s y 20 s por proveedor como máximo. No hay esperas largas: cuando una fuente limita, el backend **pasa a la siguiente de inmediato** y, si todas fallan, sirve la entrada vencida de la caché marcada con `meta.stale`. Un 429 nunca se convierte en una lista vacía, porque una lista vacía se leería como "no hay vacantes" y eso no sería cierto.

Lo que sí hace el feature para no portarse mal:

- **Sin login y sin API key**: no se tocan credenciales de ninguna cuenta.
- **Cache agresiva**: los resultados y los detalles se guardan con TTL, así que cambiar un filtro o abrir la misma vacante dos veces no cuesta una request.
- **Piso de polling**: una búsqueda guardada se consulta como máximo una vez por hora.
- **Se puede apagar**: `JOB_SEARCH_ENABLED=0` desactiva la búsqueda sin tocar código.

### La frescura se mide en los buckets que los portales publican

Un portal no publica "publicada hace 47 minutos": publica una **fecha** y una antigüedad gruesa. Por eso las ventanas del buscador son **24 horas, 3 días, 7 días y 30 días**, y una ventana pedida se **redondea hacia arriba** al bucket más pequeño que la cubre, tanto en el pedido al portal como en el filtro local. Así "últimas 24 horas" significa lo mismo en los dos lados, y una vacante publicada hoy no se descarta por un corte de horas.

---

## Traducción fiel del CV al inglés

Hay **dos** traducciones en la app y no son lo mismo:

| | Traducción del CV ya adaptado | Traducción del CV maestro |
|---|---|---|
| **Dónde** | Botón *Traducir al inglés* en la tarjeta de resultado | Checkbox **Traducir mi CV al inglés (sin adaptar)** en OPCIONES AVANZADAS, **antes de generar** |
| **Qué traduce** | El CV que ya adaptaste a una vacante | Tu CV original, tal como lo subiste |
| **La vacante** | Se sigue usando para adaptar | **No se usa.** Es opcional |
| **Para qué** | Aplicar a una oferta en inglés con el CV afinado | Tener tu CV maestro en inglés para muchas ofertas |

El botón de la tarjeta de resultado ya existía desde el cambio *cv-translate-to-english*: vuelve a correr todo el pipeline con `force_language=en`, o sea que **re-adapta** el CV a la vacante y lo escribe en inglés. Es útil, pero no es una traducción.

### El modo faithful translation

El checkbox nuevo es un **modo**, no una opción: cambia qué hace el pipeline. Usa un prompt propio (`backend/domain/translate_prompts.py`) en lugar del prompt de adaptación, y por lo tanto:

- **No hay vacante.** El formulario la oculta y la API ignora el `jd`.
- **No hay enriquecimiento de LinkedIn.**
- **No se reescribe nada.** El prompt obliga a conservar las mismas secciones, en el mismo orden, con los mismos puestos y el mismo número de bullets.
- **No se inventa nada.** Ni logros, ni métricas, ni habilidades, ni certificaciones.
- **Los datos de contacto van verbatim.** El correo, el teléfono y las URLs se copian tal cual: una URL no se traduce.
- **Las cifras no se tocan.** "200 impresoras" sigue siendo "200 printers"; "2K+ descargas" se traduce a "2K+ downloads", no a "2.000".
- **Las fechas sí se traducen**, pero solo el marcador: "2023-01 - Actualidad" → "2023-01 - Present".
- **Los nombres propios se quedan**: universidad, empresa y ciudad no se traducen.
- **Los cargos y los títulos sí se traducen**: "Ingeniero TICs - QA" → "ICT Engineer - QA". Son descripciones, no nombres.
- **Las certificaciones no se pierden**: la sección "Certificaciones" del CV original va al array `achievements` de la salida.

La salida usa **el mismo esquema JSON** que el pipeline del CV, así que los renderizadores no cambian nada: el PDF traducido sale con la plantilla y el color de acento que elegiste, en una sola columna y con texto seleccionable.

Si el CV que subís ya está en inglés, el backend lo detecta y dice que no hay nada que traducir, en vez de devolver un re-render inútil.

### El idioma de la salida se verifica, no se pide

El prompt dice "traducí todo", y **el modelo no siempre lo hace**. En la primera versión de este modo pasó algo muy concreto: el modelo tradujo los títulos de sección (que el prompt escribe literal) y el resumen (que ya venía en inglés en el PDF de origen) — y dejó **todos los bullets, los cargos, las categorías de habilidades, los títulos de grado y los logros en español**.

El motivo está en el propio prompt: las reglas de "no toques nada" eran muchas y enfáticas, y el modelo optimizó por no infringirlas. TraducirCV.com no es el problema; el balance del prompt era.

El arreglo son dos cosas:

1. **El prompt rebalanceado.** "EVERY TEXT IN YOUR ANSWER MUST BE IN ENGLISH" es la instrucción principal, y los campos que hay que traducir están enumerados uno por uno (cada bullet, cada cargo, cada categoría, cada grado, cada logro). Las reglas de "no toques" se reencuadran como reglas sobre el *contenido*: nodigas "no copies el texto", di "no cambies el contenido".
2. **Un guard determinista** (`backend/domain/translation_facts.py`) que verifica el idioma de la salida, igual que el guard de cifras de la carta:
   - Detecta las cadenas que siguen en español con **marcadores funcionales del español** (`desarrollo`, `gestión`, `años`, `experiencia`…). No usa un clasificador de documento: el grano importa, porque lo que hay que juzgar es *esta* cadena, no el CV entero.
   - **No marca** los nombres propios (universidad, empresa, ciudad), los nombres de tecnologías, las fechas ni las URL.
   - Si queda algo en español: primero se le pide al modelo un **segundo borrador** con las cadenas problemáticas entre comillas; si insiste, una **pasada dirigida** traduce solo esos pedacitos (un trabajo chico que el modelo no pierde de vista); si tampoco, se conserva el original — perder contenido es peor que una frase en español — y se reporta en la respuesta.
   - Los campos que quedan en español se pueden ver en el log del backend (`[TRANSLATE-ONLY] N string(s) are still in the source language`).

Un detalle que el guard también resuelve: el texto extraído del PDF arrastra el marcador `in` que RenderCV imprime antes de un grado ("in in Bachelor's Degree"). El backend lo limpia, así que el título no sale duplicado.

### Los bullets en inglés no llevan sujeto

Una traducción literal arrastra el sujeto: en español el bullet va con verbo conjugado ("**Incrementé** la cobertura…", "**Reduje** los errores…"), y el verbo en inglés necesita un sujeto, así que la traducción sale "**I** increased…", "**I** reduced…". Con seis bullets, la primera persona se repite seis veces y el CV en inglés suena raro.

En inglés el bullet de CV **no lleva sujeto**: el verbo va directo, en pasado.

| Español (origen) | Inglés (correcto) |
|---|---|
| Incrementé la cobertura de pruebas automatizadas al 90% | Increased automated test coverage to 90% |
| Reduje los errores en producción un 30% | Reduced production bugs by 30% |
| Lideré la adopción de prácticas ágiles | Led the adoption of agile practices |

El arreglo tiene dos partes:

1. **El prompt lo avisa.** La sección "THE FIRST PERSON" del prompt de traducción explica que el español exige el sujeto y que el inglés de CV no, con los ejemplos de arriba.
2. **El backend lo normaliza** (`strip_subjects` en `backend/domain/translation_facts.py`). Si aun así queda un "I" al principio de un bullet, se quita **solo** cuando lo sigue un verbo en pasado ("increased", "reduced", "configured"… o los irregulares "led", "built", "wrote"), y el verbo queda en mayúscula inicial. Lo que **no** se toca: "In 2019 I led the team" (el sujeto no va al principio), "I am the first point of contact" (no es pasado) ni los textos que no son bullets, como el resumen.

```bash
curl -X POST http://localhost:8000/api/generate \
  -F "file=@mi-cv-en-español.pdf" \
  -F "translate_only=true" \
  -F "theme=sb2nov" \
  -F "accent=navy"
```

---

## Previsualizar y descargar sin salir de la app

**El síntoma.** Al tocar **Preview** o **Descargar PDF**, la página se recargaba y el usuario volvía a la **landing**, con el formulario vacío y el resultado perdido. El motivo: los dos botones eran `<a href="…?inline=1" target="_blank">`, y en un navegador embebido (el panel lateral de la app, Electron, kioscos) `_blank` se resuelve **en la misma pestaña**: la SPA era reemplazada por el visor de PDF. Al volver, la SPA reiniciaba desde cero.

El bug era de dos capas, y por eso la app perdía el trabajo incluso cuando el navegador sí abría una pestaña aparte:

1. **La acción navegaba.** Un enlace usado como mecanismo de descarga es frágil: depende de cómo el navegador resuelva el destino.
2. **El estado era efímero.** `App.tsx` guardaba la vista activa (landing vs. herramienta) solo en estado de React, así que cualquier recarga de la SPA volvía a la landing y tiraba el formulario, la vacante y el resultado.

### Qué hace ahora

| | Antes | Ahora |
|---|---|---|
| **Preview** | `<a target="_blank">` → navega | Modal dentro de la app, con el PDF renderizado en un `<iframe>` sobre el formulario |
| **Descargar PDF** | `<a download target="_blank">` → navega | `fetch` → `Blob` → `<a download>` en memoria: el archivo se guarda y la página no se mueve |
| **Recargar (F5)** | Vuelve a la landing, se pierde todo | Vuelve a la herramienta, con el formulario y el resultado restaurados |
| **Abrir en otra pestaña** | — | Botón explícito en el modal, para quien prefiera el visor del navegador |

El PDF se sirve como `Blob` y se muestra con una `blob:` URL: al ser del mismo origen, el visor de PDF del navegador lo renderiza siempre, sin depender de cómo esté configurado el CORS del backend. Si el `fetch` falla (CORS mal configurado en un despliegue), la descarga cae de forma automática a "abrir en otra pestaña" en vez de dejar un botón muerto.

### Qué se persiste, y dónde

En **`sessionStorage`**, no en `localStorage`: es trabajo en curso, no una preferencia duradera, así que una pestaña nueva arranca limpia.

| Clave | Qué guarda | Dónde vive |
|---|---|---|
| `jd-to-resume.view` | La vista activa (landing / herramienta) | `App.tsx` |
| `jd-to-resume.profile` | El formulario: vacante, cargo, perfil, tema, acento, opciones de la carta… | `useProfile` |
| `jd-to-resume.result` | El PDF generado (nombre de archivo), su YAML y su idioma | `useGeneration` |
| `jd-to-resume.cover-letter` | La carta generada | `useCoverLetter` |

Los **contactos** (GitHub, LinkedIn, portafolio) siguen en `localStorage` a propósito: esos sí son una preferencia duradera y el usuario no debería reescribirlos nunca.

El archivo PDF subido **no** se persiste (un `File` no se serializa), así que después de recargar hay que volver a subirlo. Todo lo demás —el formulario, el YAML, el resultado, el diseño— sigue ahí, y el flujo de "editar YAML → re-renderizar → cambiar diseño" se puede seguir usando sin volver a generar.

### La restauración es perezosa, no un efecto

El snapshot se lee **una sola vez** al montar y cada campo arranca con ese valor (`useState(() => …)`). Restaurar dentro de un `useEffect` provocaba un render en cascada —React lo marca como `react-hooks/set-state-in-effect`— y además hacía parpadear el formulario vacío un frame antes de llenarse.

---

## Features

### 1. Tres motores LLM en cadena
- **Primario (OpenAI-compatible).** Si defines `LLM_PROVIDER=openai_compatible|deepseek|minimax|kimi|moonshot|openrouter|groq` más `LLM_API_KEY`/`LLM_BASE_URL`, el backend lo usa primero con timeout de 45 s.
- **Fallback automático a Gemini.** Si el primario falla o expira, pasa a `genai` y prueba `gemini-2.0-flash` → `gemini-1.5-flash` → `gemini-1.5-pro`.
- **Parsing tolerante.** Si la IA envuelve la respuesta en ` ```json `, se limpia antes de `json.loads`. Si no es `dict`, intenta tomar el primer elemento de una lista. Defaults defensivos para todas las claves esperadas.

### 2. PDF vectorial: RenderCV + Typst (con fallback)
- Tres temas soportados: **`sb2nov`** (estándar Silicon Valley), **`classic`** y **`moderncv`**. Más un cuarto modo **`classic_html`** que salta RenderCV y renderiza directo con Jinja2 + Playwright.
- Cuando `theme != "classic_html"` y el theme es válido (`sb2nov|classic|moderncv`), se compila con `rendercv.renderer.typst.generate_typst` → `rendercv.renderer.pdf_png.generate_pdf`.
- Si RenderCV falla, cae automáticamente a `Jinja2` + `Playwright` con el template HTML embebido en `main.py` (modo "Classic HTML"). Nunca dejas al usuario sin PDF.
- **Anti-orfanos.** `allow_page_break: false` en entries, espaciados estrictos (`space_between_items: 0.1em`, `space_above: 0.1em`) y `orphans/widows: 3` en CSS del fallback HTML.
- **Modo 1-página.** `fit_single_page=true` reduce márgenes a `0.45 in` y `line_spacing` a `0.45em`.
- **Salto de página manual.** `page_break_section` inyecta `#pagebreak()` en el `.typst` antes de la sección indicada.
- **Color de acento (v2.8+).** El parámetro `accent` añade un bloque `design.colors` con una de las seis paletas: tiñe nombre, títulos de sección y enlaces, deja el cuerpo en negro y no toca la maquetación (una sola columna, texto seleccionable, sin fondos detrás del texto). Ver [Color de acento](#color-de-acento-v28).

### 3. Adaptación sin alucinación
- Prompt estricto: solo usa empresas, cargos, fechas y proyectos del CV base + LinkedIn extraído. Prohibido inventar (lista explícita en el system prompt).
- **Verbos de acción + métricas cuantitativas** en cada bullet.
- **Detección de idioma del JD.** Todo el contenido (resumen, viñetas, *achievements*, etiquetas de sección) sale en el idioma detectado. Meses en español (`Ene 2019 – Ago 2023`) se normalizan a `YYYY-MM` para RenderCV.
- **Categorización de skills por dominio.** El prompt obliga categorías distintas:
  - Psicología / HR / Recruiting → *Pruebas Psicotécnicas, Metodologías de Selección, Legislación Laboral…*
  - Software / Tech → *Lenguajes, Frameworks, Bases de Datos & Cloud…*
  - Business / Finanzas → *Finanzas & Análisis, ERP/CRM, Gestión de Proyectos…*
  Nunca se fuerza un set tech sobre un perfil no-tech.
- **Localización de títulos de sección.** El LLM devuelve `section_labels` (ES/EN); el render los usa.

### 4. Enriquecimiento con LinkedIn
Tres rutas, en cascada y con cache en memoria (`_linkedin_cache: dict`):
1. **API externa** (`LINKEDIN_API_URL` + `LINKEDIN_API_KEY`, ej. ProxyCurl). GET con header Bearer.
2. **Playwright autenticado** (`LINKEDIN_EMAIL` + `LINKEDIN_PASSWORD`). Login con selectores múltiples, scroll de la página para lazy-load, extractor JS que devuelve `{name, headline, location, about, experiences, education, skills, certifications, languages}`. Si LinkedIn devuelve `checkpoint` / 2FA, aborta y cae al paso 3.
3. **Público anónimo.** `urllib` con User-Agent Chrome + extracción de `og:description`, JSON-LD estructurado y resumen por LLM.

Tras el scrape, el LLM normaliza el HTML sucio a Markdown estructurado y se inyecta al prompt como `Extracted LinkedIn Profile Data`.

### 5. Auditoría ATS & detector de tono IA
Endpoint independiente `/api/analyze-ats`: no genera PDF, **solo audita**. Devuelve:
- `ats_score` (0–100) + `match_level`.
- `matched_keywords` y `missing_keywords` vs la JD.
- `ai_detection_score` con baremo 0–20 bajo, 21–50 medio, 51–100 alto y tips de humanización.
- `ats_formatting_score` (parseabilidad) y `actionable_tips` (ej. *"Añade 'Docker' si posees conocimientos en contenedores"*).

En el frontend, si `autoValidateATS` está activo, después de generar se llama automáticamente. Los resultados alimentan el historial `scoreHistory` (ATS / AI / Format por versión).

### 6. Refinamiento iterativo
- Cada generación guarda `tailored_resume_<timestamp>.pdf` en `backend/output/`.
- La siguiente iteración envía `base_resume_filename` y el backend toma ese PDF como input (`extract_text` con PyMuPDF). **No se parte del CV original cada vez**; se preservan las mejoras acumuladas.
- El usuario puede marcar `selectedTips`, `selectedKeywords` y escribir `customPrompt` antes de re-generar. Esos viajan como `selected_tips`/`custom_instructions` y se inyectan al prompt con prioridad sobre las reglas por defecto.
- Versión se incrementa en frontend (`generationVersionRef`) para graficar la evolución (ATS sube, AI baja).

### 7. UX con progreso en vivo
- `/api/generate` devuelve `StreamingResponse(media_type="text/event-stream")`. Cada yield es `data: {"step": "...", "progress": N}\n\n`.
- Pasos reportados: `Validating Input` (10) → `Extracting Text from Resume` (20) → opcional `Extrayendo datos del perfil de LinkedIn…` (35) → `Analyzing with AI Model` (50) → `Generating Tailored Resume Content` (75) → `Formatting Professional PDF` (90) → `Finished` (100, con `download_url`).
- Timer en segundos en la UI hasta 60 s.

### 8. Vacantes: buscar, filtrar y analizar ofertas recientes
- **Pestaña "Vacantes"** en `ToolApp`: búsqueda por cargo y ubicación con antigüedad relativa ("Hace 4 minutos"), filtros de frescura, idioma y modalidad, y orden por *Más recientes primero* o *Mayor match primero*.
- **Dos niveles de match**: un pre-score determinista (solapamiento de keywords, sin LLM) para ordenar toda la lista, y un match profundo con el orquestador LLM a demanda sobre la vacante elegida (puntaje, resumen, fortalezas, brechas, nivel de inglés exigido y recomendación).
- **"Recrear CV por oferta"** lleva la vacante elegida al flujo de generación existente: arma el `jd` y el `target_role`, y el contrato de `/api/generate` no cambia.
- **Búsquedas guardadas y alertas** en SQLite, con un piso de polling (una hora por defecto) porque el proveedor limita por IP. Ver [Vacantes](#vacantes-buscar-y-analizar-ofertas-recientes).

---

## Arquitectura

```mermaid
flowchart TD
  A[CV PDF + JD + opcional LinkedIn/GitHub] --> B[ToolApp.tsx · React 19]
  B -->|POST /api/generate| C[FastAPI · main.py]
  C --> D[PyMuPDF extract_text]
  D --> E{¿extract_linkedin_info?}
  E -->|sí| F[3 rutas LinkedIn con _linkedin_cache]
  E -->|no| G[Skip]
  F --> H[LLM call_llm_api]
  G --> H
  H --> I{¿LLM_PROVIDER?}
  I -->|deepseek / openai_compatible| J[OpenAI client 45s]
  J -->|fallo| K[Gemini cascade]
  I -->|gemini| K
  K --> L[Gemini: 2.0-flash → 1.5-flash → 1.5-pro]
  L --> M[JSON parse + defaults defensivos]
  M --> N{¿theme?}
  N -->|sb2nov|classic|moderncv| O [RenderCV + Typst]
  O -->|fallo| P[Jinja2 + Playwright HTML]
  N -->|classic_html| P
  O --> Q[backend/output/tailored_resume_*.pdf]
  P --> Q
  Q --> R[GET /api/download/<filename>]
  R --> B

  B -.auditoría.-> S[POST /api/analyze-ats]
  S --> H

  B -.reset.-> T[POST /api/clear-cache]
  T --> Q
```

---

## Pipeline de generación

Resumen de lo que pasa cuando presionas **Generar**:

1. **Upload & persistencia.** El PDF se guarda temporalmente; si el frontend envía `base_resume_filename`, el backend prefiere ese archivo en `output/` (refinamiento).
2. **Extracción de texto.** `pymupdf` (`fitz.open()` + `page.get_text()` joined).
3. **(Opcional) LinkedIn.** Si `extract_linkedin_info=true`, se ejecuta el extractor y se concatena al prompt como bloque "Extracted LinkedIn Profile Data".
4. **LLM con system prompt estricto.** Estructura JSON esperada: `name, location, phone, email, portfolio, linkedin, github, summary, education, skills, experience, projects, achievements, section_labels`.
5. **Post-procesado.**
   - Defaults para claves faltantes.
   - Limpieza de placeholders (`github.com/janedoe`, `example.com`).
   - Merge de `section_labels` ES/EN sobre defaults en inglés.
   - Normalización de fechas (`clean_date_str` en `render_service.py`) y teléfonos (`sanitize_phone`, aplica prefijos `+57`/`+1`).
6. **Render PDF.** `render_service.convert_llm_json_to_rendercv_dict()` adapta el JSON al esquema de RenderCV (`cv` + `design`), setea `allow_page_break=false`, espaciados anti-orfanos y opcionalmente endurece tipografía para 1 página. Compila Typst y genera PDF.
7. **Persistencia.** `shutil.copy` del PDF de salida a `output/tailored_resume_<unix_ts>.pdf`.
8. **Stream final.** SSE con `download_url: "/api/download/<filename>"`.

---

## Endpoints

| Método | Ruta | Descripción |
|---|---|---|
| `GET` | `/` | Health check (`{"status": "AI Resume Backend is running OK!"}`). |
| `POST` | `/api/generate` | Pipeline completo. Acepta `multipart/form-data`: `file` (PDF), `jd`, `target_role`, `github_url`, `linkedin_url`, `custom_instructions`, `base_resume_filename`, `theme` (`sb2nov` \| `classic` \| `moderncv` \| `classic_html`), `accent` (`none` \| `navy` \| `teal` \| `forest` \| `burgundy` \| `plum` \| `slate`, default `none`), `fit_single_page`, `page_break_section`, `extract_linkedin_info`, `domain_game` (`tech` \| `hr_recruiting` \| `psychology` \| `general`, default `tech`), `edit_before_generate` (default `false`). Responde **SSE** con eventos `data: {...}\n\n`. Si `edit_before_generate=true`, emite `{"step": "YAML Ready for Review", "yaml": "...", "yaml_ready": true}` y termina sin renderizar PDF. |
| `POST` | `/api/render-from-yaml` | Renderiza desde YAML ya parseado. Acepta `yaml_content` (required), `theme`, `accent`, `fit_single_page`, `page_break_section`, `jd`, `custom_instructions`, `domain_game`. Reusa el path RenderCV/Playwright. Sin llamada LLM. Devuelve `{"download_url": "/api/download/<filename>", "filename": "..."}`. |
| `POST` | `/api/analyze-yaml` | Audita desde YAML sin renderizar. Acepta `yaml_content` (required), `jd`, `domain_game`. Serializa el YAML a narrativa y corre el mismo audit LLM que `/api/analyze-ats`. Sin PDF. |
| `POST` | `/api/analyze-ats` | Audita sin generar. Acepta `file` (PDF) + `jd` + `domain_game`. Devuelve JSON: `ats_score`, `match_level`, `matched_keywords`, `missing_keywords`, `ai_detection_score`, `ai_tone_verdict`, `ai_humanize_tips`, `ats_formatting_score`, `actionable_tips`. |
| `POST` | `/api/cover-letter` | Redacta una carta de presentación a partir del mismo CV + JD. Acepta `file` (PDF), `jd`, `domain_game` (`tech` \| `hr_recruiting` \| `psychology` \| `general`, default `tech`), `target_role`, `company_name`, `tone` (`professional` \| `persuasive` \| `warm` \| `concise`, default `professional`), `length` (`short` \| `medium` \| `long`, default `medium`), `language` (`auto` \| `es` \| `en`, default `auto`), `custom_instructions`. Devuelve JSON: `salutation`, `opening`, `body[]`, `closing`, `signature`, `plain_text` y `meta` (`word_count`, `language`, `domain_game`, `tone`, `length`). |
| `GET` | `/api/download/{filename}` | Sirve el PDF desde `backend/output/`. |
| `GET` | `/api/design-options` | Catálogo de plantillas y paletas de acento (`themes`, `palettes`, `default_theme`, `default_palette`). Es la fuente de verdad del frontend: los swatches muestran el hex exacto que va a salir en el PDF. |
| `POST` | `/api/clear-cache` | Borra todos los PDFs de `output/`. Devuelve `{deleted_files: N}`. |
| `POST` | `/api/jobs/search` | Busca vacantes. Acepta JSON: `keywords` (requerido), `location`, `freshness_seconds` (>0), `start` (>=0, paginación), `language` (`any` \| `es` \| `en`), `modality` (`any` \| `remote` \| `onsite` \| `hybrid`), `cv_id` (el CV subido con `POST /api/jobs/cv`) y `sort` (`recent` \| `match`). Devuelve `{"postings": [...], "meta": {"source", "cached", "stale", "count"}}`; con `cv_id`, cada posting trae su `prescore` (`score`, `matched_keywords`, `missing_keywords`). `sort=match` exige `cv_id` (**422** sin él). Un proveedor que rechaza responde **503** con la causa real, o sirve la entrada vencida de la caché marcada con `meta.stale`. |
| `GET` | `/api/jobs/{job_id}` | La vacante completa: descripción, criterios (seniority, tipo de empleo, sectores) y solicitantes. **404** si ningún proveedor la tiene, **503** si el proveedor rechaza. |
| `POST` | `/api/jobs/cv` | Sube el PDF contra el que se compara el match (`multipart/form-data`, campo `file`). El PDF se borra del disco tras extraerlo: solo queda el texto en memoria, con TTL. Devuelve `{"cv_id", "characters", "language"}`. **422** si el PDF no tiene texto extraíble. |
| `POST` | `/api/jobs/match` | Match profundo (LLM) de **una** vacante contra el CV. Acepta `{"cv_id", "job_id"}`; devuelve `{"job_id", "score", "summary", "strengths", "gaps", "english_level_required", "recommendation"}`. **404** si el `cv_id` expiró o la vacante no existe, **502** si el LLM no devuelve un match usable, **503** si el proveedor rechaza. |
| `GET` | `/api/jobs/saved-searches` | Las búsquedas guardadas: `{"saved_searches": [...]}` con su `new_count` (vacantes nuevas del último poll). |
| `POST` | `/api/jobs/saved-searches` | Guarda la búsqueda actual. Acepta `name` y `keywords` (requeridos) y, opcional, `location`, `freshness_seconds`, `language`, `modality`, `cv_id` y `alerts_enabled` (default `true`). |
| `DELETE` | `/api/jobs/saved-searches/{id}` | Borra la búsqueda guardada y las vacantes que había visto. Devuelve `{"saved_search_id", "deleted"}`; **404** si no existe. |
| `POST` | `/api/jobs/saved-searches/{id}/poll` | Consulta la fuente **ahora** y devuelve las vacantes que no se habían visto: `{"saved_search_id", "new_postings", "count", "polled", "next_poll_at"}`. **429** si la búsqueda se consultó hace menos que el piso (el `detail` dice cuándo se puede volver), **503** si las alertas están apagadas o el proveedor rechaza. |
| `GET` | `/api/jobs/saved-searches/{id}/new` | Lo que encontró el último poll, sin volver a consultar la fuente: `{"saved_search_id", "new_postings", "count"}`. |

---

## Estructura del proyecto

```text
jd-to-resume/
├── backend/
│   ├── main.py                  # FastAPI: endpoints, LinkedIn extractor, pipeline SSE, HTML fallback
│   ├── render_service.py        # Adaptador LLM-JSON → RenderCV dict + Typst + PDF
│   ├── design_palettes.py       # Paletas de acento + contraste WCAG + variables CSS
│   ├── requirements.txt         # 15 deps (ver sección)
│   ├── .env                     # Config local (gitignored)
│   ├── output/                  # PDFs generados por timestamp + jobs.sqlite3
│   ├── adapters/jobs/
│   │   ├── factory.py           # Cadena de proveedores (JOB_SEARCH_PROVIDERS)
│   │   └── linkedin_guest_provider.py  # Búsqueda y detalle de vacantes sin login (stdlib)
│   ├── application/services/
│   │   ├── job_search_service.py    # Proveedores + caché + filtros + orden
│   │   ├── job_match_service.py     # Match profundo (LLM) de una vacante
│   │   ├── job_alert_service.py     # Polling con piso + vacantes nuevas
│   │   ├── saved_search_store.py    # Búsquedas guardadas (SQLite)
│   │   └── cv_text_store.py         # Texto del CV, solo en memoria
│   ├── domain/
│   │   ├── job_posting.py       # Entidad JobPosting + errores de búsqueda
│   │   ├── job_prescore.py      # Pre-score determinista contra el CV
│   │   ├── job_match.py         # Entidad del match profundo
│   │   ├── job_match_prompts.py # Prompt del match profundo
│   │   ├── job_language.py      # Idioma detectado de la vacante
│   │   ├── job_modality.py      # Modalidad detectada (remoto/presencial/híbrido)
│   │   ├── job_saved_search.py  # Entidad de búsqueda guardada
│   │   └── relative_age.py      # Parser de antigüedad relativa ("Hace 4 minutos")
│   ├── ports/job_search.py      # Puerto JobSearchProvider
│   ├── routes/jobs_router.py    # Endpoints /api/jobs/*
│   └── schemas/job_models.py    # Modelos HTTP de vacantes
├── frontend/
│   ├── index.html               # <title>Resume Matcher AI</title>, fuentes Google
│   ├── src/
│   │   ├── main.tsx             # Entry React 19
│   │   ├── App.tsx              # Router simple landing ↔ tool (useState)
│   │   ├── LandingPage.tsx      # Hero + marquee stack + 3 cards features
│   │   ├── ToolApp.tsx          # UI principal: upload, ATS, refinamiento, score history
│   │   ├── index.css            # shadcn vars + neo-brutalist .rm-box / .rm-btn
│   │   ├── App.css
│   │   ├── components/
│   │   │   ├── AdvancedOptions.tsx  # Plantilla + color de acento + opciones extra
│   │   │   ├── RedesignPanel.tsx    # Cambiar plantilla/color sin tocar el texto
│   │   │   ├── ResultsPanel.tsx     # Tarjeta de resultado (preview, descarga, rediseño…)
│   │   │   ├── VacantesTab.tsx      # Pestaña "Vacantes"
│   │   │   ├── VacantesForm.tsx     # Filtros + guardar búsqueda
│   │   │   ├── VacantesList.tsx     # Listado + bloque de vacantes nuevas
│   │   │   ├── VacantesCard.tsx     # Tarjeta de una vacante
│   │   │   ├── VacantesDetail.tsx   # Detalle + match + "Recrear CV por oferta"
│   │   │   ├── VacantesMatch.tsx    # Resultado del match profundo
│   │   │   └── VacantesMessage.tsx  # Mensajes de estado de la pestaña
│   │   ├── hooks/
│   │   │   ├── useRedesign.ts       # Re-renderiza el YAML actual, sin LLM
│   │   │   ├── useGeneration.ts     # Pipeline SSE + FormData
│   │   │   └── useJobSearch.ts      # Estado de la búsqueda de vacantes
│   │   ├── lib/
│   │   │   ├── designOptions.ts     # Catálogo de plantillas y paletas (compartido)
│   │   │   ├── renderFromYaml.ts    # POST a /api/render-from-yaml (compartido)
│   │   │   └── jobsApi.ts           # Cliente de los endpoints /api/jobs/*
│   │   ├── types/jobs.ts         # Tipos y etiquetas de la pestaña "Vacantes"
│   │   └── lib/utils.ts         # cn() utility (estilo shadcn)
│   ├── components.json          # shadcn/ui new-york, baseColor: zinc
│   ├── vite.config.ts           # @vitejs/plugin-react + alias @/
│   ├── tailwind.config.js
│   └── package.json             # React 19.2 + Vite 8 + Tailwind 3.4
├── README.md
├── jakes-resume.pdf             # CV de ejemplo para probar
└── resume-template-by-anubhav.pdf
```

---

## Tech stack

**Backend (Python 3.10+)**
- FastAPI + Uvicorn (ASGI)
- PyMuPDF (`fitz`) para extraer texto del PDF
- google-generativeai + openai (cliente OpenAI-compatible para cualquier proveedor compatible)
- RenderCV (Python API: `build_rendercv_dictionary_and_model`, `renderer.typst.generate_typst`, `renderer.pdf_png.generate_pdf`)
- Typst (motor tipográfico)
- Jinja2 + Playwright (render HTML fallback)
- python-multipart (form-data), python-dotenv, pydantic
- *No usados actualmente pero en `requirements.txt`: `weasyprint`, `langgraph`, `langchain-core`.*

**Frontend (Node 18+ / Vite 8)**
- React 19 + TypeScript
- Vite 8 + `@vitejs/plugin-react` + alias `@/`
- Tailwind CSS 3.4 + `tailwindcss-animate`
- shadcn/ui (`new-york`) sobre Radix UI: `@radix-ui/react-label`, `@radix-ui/react-progress`, `@radix-ui/react-slot`, `@radix-ui/react-toast`
- `class-variance-authority` + `tailwind-merge` + `clsx` (patrón shadcn)
- Framer Motion (animaciones landing + transiciones)
- Lucide React (iconos: `Sparkles`, `Upload`, `ShieldCheck`, `BarChart3`, etc.)

---

## Instalación y configuración

### Opción A — Todo con Docker (recomendada)

Un solo comando levanta el stack completo: backend (FastAPI + RenderCV + Chromium) y frontend (nginx sirviendo el bundle de Vite y haciendo de proxy inverso de `/api`).

```bash
# 1. Tus credenciales (el .env NUNCA se copia dentro de la imagen)
cp backend/.env.example backend/.env   # y edita tus claves

# 2. Construir y levantar
docker compose up --build -d

# 3. Abrir
#    http://localhost:5173   → la app (frontend)
#    http://localhost:8000/docs → la API directa
```

```bash
docker compose logs -f backend    # ver el log del pipeline
docker compose ps                 # estado y healthcheck
docker compose down                # parar (los PDFs sobreviven)
docker compose down -v             # parar y borrar los PDFs generados
```

| Servicio | URL | Puerto host | Imagen |
|---|---|---|---|
| Frontend (nginx) | http://localhost:5173 | 5173 → 80 | `jd-to-resume-frontend:dev` |
| Backend (uvicorn) | http://localhost:8000 | 8000 → 8000 | `jd-to-resume-backend:dev` |

**Cómo está construido (optimizado):**

- **Multi-stage.** La etapa de build instala las dependencias y descarga el navegador; la imagen final se queda solo con el venv, los binarios del navegador y el código de aplicación. Sin compiladores, sin caché de pip, sin listas de `apt` en la imagen final.
- **Capas cacheables.** `requirements.txt` y `package-lock.json` viven en su propia capa: tocar código de aplicación no vuelve a descargar wheels ni el navegador (~3 min → ~5 s).
- **Navegador horneado.** Antes se instalaba en cada arranque del contenedor; ahora se descarga una sola vez en el build, y solo la variante que Playwright realmente usa (`chromium --only-shell`): el Chromium completo que baja el comando por defecto no lo usa ninguna de las llamadas `launch(headless=True)` del backend.
- **`.dockerignore` por servicio.** Se excluyen `.env`, `node_modules/` (~200 MB), `dist/`, `__pycache__/`, `output/`, `.pytest_cache/`, PDFs y logs del contexto de build: ni se envían al daemon ni se cocinan en una capa.
- **Secretos fuera de la imagen.** `backend/.env` se inyecta en tiempo de ejecución con `env_file:` de Compose; nunca se hornea en una capa (verificable con `docker history`).
- **Sin root.** El backend corre como usuario no-root (`appuser`, uid 10001).
- **Healthchecks + `depends_on`.** El frontend espera a que el backend responda `/` antes de arrancar, así no hay ventanas de error al levantarse.
- **Persistencia.** Los PDFs y las fotos se guardan en el volumen `jd-to-resume-output`, no en la capa del contenedor: `docker compose down` no borra tus CVs.
- **SSE sin buffering.** nginx proxea `/api/` con `proxy_buffering off`, así el progreso de `/api/generate` avanza paso a paso en vez de saltar de 0 a 100.

Tamaño de las imágenes:

| Imagen | Tamaño |
|---|---|
| `jd-to-resume-backend:dev` | **2,03 GB** (Playwright + Chromium + Typst + PyMuPDF) |
| `jd-to-resume-frontend:dev` | **74 MB** (bundle estático + nginx) |

```bash
# Tests dentro del contenedor (pytest viene en la imagen)
docker compose exec backend python -m pytest -o asyncio_mode=auto --ignore=tests/test_yaml_endpoints.py -q
# -> 321 passed

# Tamaño de las imágenes
docker images | grep jd-to-resume
```

### Opción B — Desarrollo local (sin Docker)

#### Prerrequisitos
- Node.js 18+
- Python 3.10+
- Clave API de al menos un proveedor LLM (gratis en [Google AI Studio](https://aistudio.google.com/app/apikey)).

#### 1. Backend

```bash
cd backend
python -m venv venv
# Windows
.\venv\Scripts\activate
# Linux / macOS
source venv/bin/activate

pip install -r requirements.txt
playwright install chromium
```

Crea `backend/.env` (ver sección siguiente) y arranca:

```bash
uvicorn main:app --reload --host 0.0.0.0 --port 8000 \
  --reload-exclude output --reload-exclude rendercv_output \
  --reload-exclude venv --reload-exclude __pycache__
```

> **Por qué los `--reload-exclude`:** sin ellos, el reloader vigila `output/`
> y `rendercv_output/`, así que **escribir un PDF reinicia el server a
> mitad de render** y mata el driver de Playwright
> (`Connection closed while reading from the driver`). Los excludes
> necesitan `watchfiles` instalado (`pip install -r requirements-dev.txt`);
> sin esa dependencia uvicorn los ignora y avisa por log.

### 2. Frontend

```bash
cd frontend
npm install
npm run dev
```

Abre `http://localhost:5173`. El frontend habla con `http://localhost:8000` por defecto (configurable en `ToolApp.tsx`).

---

## Variables de entorno

Crea `backend/.env` con lo que necesites. El sistema funciona con sólo Gemini; el resto es opcional.

| Variable | Requerida | Descripción |
|---|---|---|
| `GEMINI_API_KEY` | Sí (si no hay primario) | API key de Google AI Studio. |
| `LLM_PROVIDER` | No | `gemini` (default) \| `openai_compatible` \| `deepseek` \| `minimax` \| `kimi` \| `moonshot` \| `openrouter` \| `groq`. |
| `LLM_API_KEY` | Sí si LLM_PROVIDER ≠ gemini | API key del proveedor primario. |
| `OPENAI_API_KEY` | Alias alternativo | Si existe, se usa como fallback de `LLM_API_KEY`. |
| `LLM_BASE_URL` | Condicional | Base URL del proveedor (ej. `https://api.deepseek.com/v1`). |
| `OPENAI_BASE_URL` | Alias alternativo | Idem. |
| `LLM_MODEL` | No | Modelo del primario. Default `gpt-4o-mini`. |
| `OPENAI_MODEL` | Alias alternativo | Idem. |
| `LINKEDIN_API_URL` | No | Endpoint de ProxyCurl o similar para extracción LinkedIn. |
| `LINKEDIN_API_KEY` | No | Auth Bearer para esa API. |
| `PROXYCURL_API_KEY` | Alias | Idem. |
| `LINKEDIN_EMAIL` | No | Si existe, se intenta Playwright autenticado. |
| `LINKEDIN_PASSWORD` | No | Credencial para `LINKEDIN_EMAIL`. |
| `JOB_SEARCH_ENABLED` | No | `1` (default) \| `0` apaga la búsqueda de vacantes: no se registra ningún proveedor y la búsqueda responde **503**. |
| `JOB_SEARCH_PROVIDERS` | No | Cadena de proveedores de vacantes, en orden de consulta: `linkedin_guest,computrabajo,magneto,getonboard,buscotrabajo` (default). Los nombres desconocidos se ignoran. `serpapi` requiere `SERPAPI_API_KEY`. |
| `SERPAPI_API_KEY` | No | API key de SerpApi. Habilita el proveedor de **Google Jobs** (opt-in con `JOB_SEARCH_PROVIDERS=serpapi`). Sin la key, ese proveedor no se construye. |

La investigación completa —fichas por plataforma con el markup real, los proyectos
open source que se compararon, las decisiones de diseño y un checklist para evaluar
una fuente nueva— está en **[docs/research-vacancy-sources.md](docs/research-vacancy-sources.md)**.
| `JOBS_CACHE_TTL_SECONDS` | No | TTL de la caché de resultados y de detalles de vacantes, en segundos. Default `300`. |
| `JOB_ALERTS_ENABLED` | No | `1` (default) \| `0` apaga el polling de las alertas de vacantes nuevas. |
| `JOB_ALERT_POLL_INTERVAL_SECONDS` | No | Piso del polling: segundos mínimos entre dos consultas de la misma búsqueda guardada. Default `3600` (una hora). |

**Ejemplo mínimo (sólo Gemini):**
```env
GEMINI_API_KEY=tu_clave_gemini
```

**Ejemplo con DeepSeek primario + Gemini fallback:**
```env
LLM_PROVIDER=openai_compatible
LLM_API_KEY=sk-...
LLM_BASE_URL=https://api.deepseek.com/v1
LLM_MODEL=deepseek-chat
GEMINI_API_KEY=tu_clave_gemini
```

**Ejemplo con LinkedIn enrichment:**
```env
LINKEDIN_EMAIL=tu_correo
LINKEDIN_PASSWORD=tu_password
```

> ⚠️ Scraping autenticado de LinkedIn viola sus TOS. Úsalo bajo tu responsabilidad; la API externa (ProxyCurl / similar) es la ruta recomendada para producción.

> ⚠️ La búsqueda de vacantes usa los endpoints **públicos** de LinkedIn, que no son una API oficial y están prohibidos por sus términos. Ver [Vacantes](#vacantes-buscar-y-analizar-ofertas-recientes) para el detalle y para cómo se limita el uso.

### Cambiar los puertos (cuando el 8000 o el 5173 están ocupados)

El backend usa el **8000** y el frontend el **5173** por defecto. Si esos puertos ya los tiene otro proyecto (por ejemplo unos contenedores Docker), se cambian sin tocar el código:

**1. El backend**, con el flag `--port` de uvicorn:

```bash
uvicorn main:app --reload --host 0.0.0.0 --port 8001 \
  --reload-exclude output --reload-exclude rendercv_output \
  --reload-exclude venv --reload-exclude __pycache__
```

**2. El frontend**, diciéndole dónde está el backend. La URL de la API se centraliza en `frontend/src/lib/api.ts`: si no se define `VITE_API_BASE_URL`, en desarrollo cae al `http://localhost:8000` de siempre.

Crea `frontend/.env.local` (lo cubre el `.gitignore` del frontend con `*.local`, así que **no se sube al repo**):

```env
VITE_API_BASE_URL=http://localhost:8001
```

**3. El CORS.** El backend acepta por defecto `localhost:5173`, `localhost:5174`, `127.0.0.1:5173`, `localhost:4173` y `127.0.0.1:4173`. Si usás otro puerto de frontend, agregalo a `CORS_ALLOWED_ORIGINS` en `backend/.env`:

```env
CORS_ALLOWED_ORIGINS=http://localhost:5173,http://localhost:5174,http://localhost:5180
```

**4. El frontend**, en el puerto que elijas:

```bash
npm run dev -- --port 5174 --strictPort
```

> `--strictPort` es importante: sin él, Vite salta al siguiente puerto libre en silencio y el frontend apuntaría a un origen que el backend no tiene en su lista de CORS.

---

## Cómo funciona (en una mirada)

1. Abres la app y entras a la **Landing** → botón **OPEN GENERATOR**.
2. En **ToolApp** subes tu PDF base, pegas la JD, opcionalmente añades `target_role`, URLs de GitHub/LinkedIn y marcas *Extract LinkedIn*.
3. Eliges plantilla (`sb2nov`/`classic`/`moderncv`/`classic_html`), si quieres forzar 1 página y si quieres un corte de página antes de una sección.
4. `Generate` → la UI muestra el progreso en vivo (SSE) hasta `Finished` y te da el botón **Download**.
5. Activa *Auto-Validate ATS* y verás el puntaje ATS, AI tone, formato y keywords matched/missing. Eso se suma al `scoreHistory` con versión incrementada.
6. Refina: marca tips de humanización del análisis ATS, agrega keywords faltantes, escribe una instrucción libre → `Regenerate`. El backend toma el último PDF generado como base; tus mejoras no se pierden.
7. `Reset Process` → llama `/api/clear-cache`, limpia estado y borra los PDFs en `output/`.

---

## Licencia & créditos

Inspirado en el proyecto open-source `VJsharan/jd-to-resume` (Jinja2 + Playwright), endurecido en esta v2.5 con:

- **[RenderCV](https://github.com/sinaatalay/rendercv)** de Sina Atalay — framework CV en YAML/Typst con plantillas ATS-friendly (`sb2nov`, `classic`, `moderncv`).
- **[Typst](https://github.com/typst/typst)** — compilador tipográfico moderno, PDFs vectoriales nítidos a alta velocidad.
- **[shadcn/ui](https://ui.shadcn.com/)** sobre Radix UI — base de componentes para el frontend.
- **[Framer Motion](https://www.framer.com/motion/)** — microinteracciones y transiciones de la landing.

Hecho para iterar currículums sin perder la verdad de tu experiencia.
