---
header-includes:
  - \usepackage[most]{tcolorbox}
  - \usepackage{xcolor}
  - \usepackage{booktabs}
  - \definecolor{brandblue}{HTML}{0046FF}
  - \definecolor{brandgray}{HTML}{F0F2F5}
  - \newenvironment{metabox}{\begin{tcolorbox}[colback=brandblue!8,colframe=brandblue!30,boxrule=0.5pt,arc=3pt]}{\end{tcolorbox}}
  - \newenvironment{warnbox}{\begin{tcolorbox}[colback=red!5,colframe=red!40,boxrule=0.5pt,arc=3pt]}{\end{tcolorbox}}
  - \newenvironment{infobox}{\begin{tcolorbox}[colback=brandgray,colframe=black!20,boxrule=0.5pt,arc=3pt]}{\end{tcolorbox}}
  - \newenvironment{entitybox}[1]{\begin{tcolorbox}[colback=white,colframe=brandblue,boxrule=1pt,arc=2pt,title={\textbf{#1}},fonttitle=\sffamily\bfseries,coltitle=white,colbacktitle=brandblue]}{\end{tcolorbox}}
  - \usepackage{mathtools}
  - \usepackage{tikz}
  - \usetikzlibrary{arrows.meta,positioning,shapes.multipart,shapes.geometric,calc}
---

![](../muttdatalogo.svg)

# Sistema de A/B Testing automatizado

## Visión general

El sistema propuesto introduce una capa de experimentación sobre el flujo conversacional existente de Yalo. Actualmente, el flujo es lineal: el mensaje del usuario pasa por un `PromptTemplate` estático, se envía al `Model` con sus tools, y se devuelve la respuesta. La propuesta agrega la capacidad de **asignar usuarios a variantes experimentales de forma transparente**, medir el impacto en métricas de negocio y resolver estadísticamente qué variante es superior.

## Flujo actual

![Estado actual del pipeline conversacional](current_status.png)

El flujo actual es directo: el mensaje del usuario (`input msg, user_id`) pasa por un `PromptTemplate` estático que recibe recomendaciones y campañas, se envía al `Model` con sus tools, y se devuelve la respuesta (`output msg`). No hay variación ni medición.

## Flujo propuesto

![Pipeline con capa de experimentación](next_status.png)

El flujo propuesto intercala componentes de experimentación en el pipeline existente, agregando asignación a grupos, variación controlada del prompt/parámetros, y recolección de resultados con ejecución estadística asincrónica.

## Componentes del sistema

### 1. Check Experiments

```{=latex}
\begin{metabox}
```

INPUT
:   `msg, user_id, client_id`

OUTPUT
:   `exp_id | None`

```{=latex}
\end{metabox}
```

Punto de entrada al pipeline de experimentación. Dado un mensaje entrante:

1. Consulta las tablas `ExperimentsByClient` y `ExperimentsCross` para determinar si existe un experimento **activo** aplicable.
2. Aplica la **jerarquía de prioridad**: `ClientExperiments > CrossExperiments`. Dentro de cada clase, el experimento con `created_at` más antiguo tiene prioridad.
3. Si no hay experimento activo, el flujo continúa sin intervención (comportamiento actual).

```{=latex}
\begin{warnbox}
```

**Particularidad:** Se ejecuta **un solo experimento por vez** por usuario. Esto simplifica el análisis estadístico al evitar interacciones entre tratamientos, pero implica que la cola de experimentos pendientes puede crecer si hay muchos activos simultáneamente. Considerar un mecanismo de expiración o deadline para evitar bloqueos.

```{=latex}
\end{warnbox}
```

### 2. ExperimentSplitter

```{=latex}
\begin{metabox}
```

INPUT
:   `exp_id, user_id, client_id`

OUTPUT
:   `group (A|B), prompt_template`

```{=latex}
\end{metabox}
```

Componente determinista que asigna al usuario a un grupo experimental:

1. Evalúa la `split_foo` del experimento. Esta función recibe `app_user_id` y retorna `{A, B}`.
2. Según el grupo asignado, selecciona el valor correspondiente del campo definido en el experimento (e.g., un `prompt_template` distinto para A vs. B).
3. Registra la asignación en `#experimentData[ClientId][ExpId]` con la tupla `(user_id, conv_id, group)`.

```{=latex}
\begin{warnbox}
```

**Particularidad:** La función de split debe ser **determinista e idempotente** -- el mismo `user_id` siempre debe caer en el mismo grupo durante la vida del experimento. Implementaciones comunes: hash del `user_id` mod 2, o asignación persistida en tabla. Si se usa hash, validar que la distribución sea uniforme para el volumen de usuarios del cliente.

```{=latex}
\end{warnbox}
```

### 3. Prompt Template + Model

El prompt template recibe la variante correspondiente al grupo del usuario. El modelo opera normalmente con sus tools (recomendaciones, campañas, etc.), sin conocimiento de que está participando en un experimento.

```{=latex}
\begin{infobox}
```

**Nota:** La variable independiente no está limitada al prompt. El campo `field` del experimento define qué atributo varía. Podría ser el prompt, un parámetro del modelo, una configuración de tools, etc.

```{=latex}
\end{infobox}
```

### 4. ExperimentResults

```{=latex}
\begin{metabox}
```

INPUT
:   `exp_id, conv_id, group`

OUTPUT
:   Registro en `ExperimentResultsByClient`

```{=latex}
\end{metabox}
```

Componente consultable que expone los resultados de los experimentos. Se alimenta de la ejecución del `ExperimentExecutor` y persiste en `ExperimentResultsByClient` con:

- `exp_id, descr, status`
- `p(A < B)`, `z_ab` (estadístico de test)
- `experiment_length`, `alpha`
- Metadatos adicionales

Los consumidores de estos resultados son:

- **YaloStudio**: dashboard para visualización y toma de decisiones.
- **Modelos conversacionales** (TBD): como Tool, permitiendo que el agente adapte su comportamiento en función de resultados experimentales previos.

### 5. ExperimentExecutor (CronJob)

```{=latex}
\begin{metabox}
```

TRIGGER
:   Ejecución periódica (cron)

INPUT
:   `conv_ids, [groups]` desde `#experimentData`

```{=latex}
\end{metabox}
```

Proceso batch que corre de forma asincrónica:

1. **Verifica tamaño muestral** (`check size`): consulta `#experimentData` para contar asignaciones por grupo y compara contra `n_muestras_minimas`.
2. **Recolecta acciones**: cruza `ActionsByConvId` (que contiene las acciones del usuario: compras, interacciones, etc.) con los grupos experimentales.
3. **Ejecuta el test estadístico** (frecuentista o bayesiano, según lo definido en `brainstorming.md`).
4. **Persiste resultados** en `ExperimentResultsByClient`.
5. **Actualiza el status** del experimento a `LISTO` cuando hay resultados concluyentes.

```{=latex}
\begin{warnbox}
```

**Particularidad:** El CronJob debe ser **idempotente** -- si se ejecuta múltiples veces sobre el mismo experimento sin nuevos datos, no debe alterar los resultados. Además, considerar:

- **Frecuencia del cron:** Demasiado frecuente desperdicia cómputo; demasiado espaciado retrasa la toma de decisiones. Evaluar ejecución diaria como baseline.
- **Race conditions:** Si el cron ejecuta mientras nuevos usuarios están siendo asignados, los datos parciales podrían sesgar el resultado. Considerar snapshots o ventanas de corte.
- **Alertas:** Implementar notificaciones cuando un experimento alcanza significancia estadística para evitar que siga corriendo innecesariamente.

```{=latex}
\end{warnbox}
```

## Modelo de datos

### Diagrama Entidad-Relación

```{=latex}
\begin{center}
\resizebox{\textwidth}{!}{%
\begin{tikzpicture}[
    entity/.style={
        rectangle split, rectangle split parts=2,
        draw=brandblue, thick, fill=brandblue!5,
        inner sep=6pt, text width=5.8cm,
        font=\small\ttfamily,
        rectangle split part fill={brandblue!15, white}
    },
    relation/.style={
        diamond, draw=brandblue!70, fill=brandblue!10,
        inner sep=2pt, font=\small\sffamily, aspect=2.5
    },
    edge/.style={-{Stealth[length=6pt]}, thick, brandblue!70},
    edgedash/.style={-{Stealth[length=6pt]}, thick, brandblue!70, dashed},
    lbl/.style={font=\scriptsize\sffamily, fill=white, inner sep=1pt}
]

% -- Entidades --
\node[entity] (exp_client) {
    \textbf{Experiment}
    \nodepart{second}
    \underline{exp\_id}: STRING (PK)\\
    client\_id: STRING (FK) | NULL\\
    scope: ENUM(CLIENT, CROSS)\\
    descr: STRING\\
    split\_unit: ENUM(USER, CONV)\\
    split\_hash\_seed: INT\\
    split\_ratio: FLOAT [0.5]\\
    field: STRING\\
    value\_a: JSON\\
    value\_b: JSON\\
    metric: STRING\\
    n\_min\_samples: INT\\
    alpha: FLOAT [0.05]\\
    status: ENUM(DRAFT, ACTIVE,\\
    \hspace{1cm}PAUSED, DONE)\\
    created\_at: TIMESTAMP\\
    updated\_at: TIMESTAMP\\
    expires\_at: TIMESTAMP | NULL
};

\node[entity, right=3cm of exp_client] (assignment) {
    \textbf{ExperimentAssignment}
    \nodepart{second}
    \underline{exp\_id}: STRING (FK)\\
    \underline{user\_id}: STRING\\
    conv\_id: STRING\\
    group\_label: ENUM(A, B)\\
    assigned\_at: TIMESTAMP
};

\node[entity, below=2.5cm of assignment] (action) {
    \textbf{ConversationAction}
    \nodepart{second}
    \underline{action\_id}: STRING (PK)\\
    conv\_id: STRING\\
    user\_id: STRING\\
    action\_type: STRING\\
    payload: JSON\\
    created\_at: TIMESTAMP
};

\node[entity, below=2.5cm of exp_client] (result) {
    \textbf{ExperimentResult}
    \nodepart{second}
    \underline{exp\_id}: STRING (FK)\\
    \underline{run\_id}: STRING (PK)\\
    n\_a: INT\\
    n\_b: INT\\
    stat\_a: FLOAT\\
    stat\_b: FLOAT\\
    z\_score: FLOAT | NULL\\
    p\_value: FLOAT | NULL\\
    prob\_b\_gt\_a: FLOAT | NULL\\
    method: ENUM(FREQ, BAYES)\\
    is\_significant: BOOL\\
    executed\_at: TIMESTAMP
};

% -- Relaciones --
\draw[edge] (exp_client.east |- assignment.west) -- node[lbl,above]{1:N} (assignment.west);
\draw[edge] (assignment.south) -- node[lbl,right]{conv\_id} (action.north);
\draw[edge] (exp_client.south) -- node[lbl,left]{1:N} (result.north);
\draw[edgedash] (action.west) -- node[lbl,below]{join por conv\_id} (result.east);

\end{tikzpicture}
}%
\end{center}
```

### Definición de entidades

```{=latex}
\begin{entitybox}{Experiment}
```

Entidad central. Unifica `ExperimentsByClient` y `ExperimentsCross` en una sola tabla con un campo `scope` discriminador.

| Campo | Tipo | Constraint | Descripción |
|---|---|---|---|
| `exp_id` | `STRING` | **PK** | UUID del experimento |
| `client_id` | `STRING` | FK, nullable | `NULL` si `scope = CROSS` |
| `scope` | `ENUM` | NOT NULL | `CLIENT` \| `CROSS` |
| `descr` | `STRING` | NOT NULL | Descripción del experimento |
| `split_unit` | `ENUM` | NOT NULL | Unidad de split: `USER` \| `CONV` |
| `split_hash_seed` | `INT` | NOT NULL | Seed para hash determinista |
| `split_ratio` | `FLOAT` | DEFAULT 0.5 | Proporción grupo A (0-1) |
| `field` | `STRING` | NOT NULL | Campo que varía (e.g. `prompt_template`) |
| `value_a` | `JSON` | NOT NULL | Valor para grupo A (control) |
| `value_b` | `JSON` | NOT NULL | Valor para grupo B (tratamiento) |
| `metric` | `STRING` | NOT NULL | Métrica objetivo (e.g. `conversion_rate`) |
| `n_min_samples` | `INT` | NOT NULL | Tamaño muestral mínimo por grupo |
| `alpha` | `FLOAT` | DEFAULT 0.05 | Nivel de significancia |
| `status` | `ENUM` | NOT NULL | `DRAFT` \| `ACTIVE` \| `PAUSED` \| `DONE` |
| `created_at` | `TIMESTAMP` | NOT NULL | Auto-generado |
| `updated_at` | `TIMESTAMP` | NOT NULL | Auto-update |
| `expires_at` | `TIMESTAMP` | nullable | Deadline automático |

```{=latex}
\end{entitybox}
```

```{=latex}
\begin{entitybox}{ExperimentAssignment}
```

Registra la asignación inmutable de cada usuario a un grupo. PK compuesta `(exp_id, user_id)` garantiza una sola asignación por usuario por experimento.

| Campo | Tipo | Constraint | Descripción |
|---|---|---|---|
| `exp_id` | `STRING` | **PK**, FK $\rightarrow$ Experiment | Experimento asociado |
| `user_id` | `STRING` | **PK** | Usuario asignado |
| `conv_id` | `STRING` | NOT NULL | Conversación donde se asignó |
| `group_label` | `ENUM` | NOT NULL | `A` (control) \| `B` (tratamiento) |
| `assigned_at` | `TIMESTAMP` | NOT NULL | Momento de asignación |

```{=latex}
\end{entitybox}
```

```{=latex}
\begin{entitybox}{ConversationAction}
```

Log de acciones del usuario dentro de una conversación. Fuente de datos para calcular métricas.

| Campo | Tipo | Constraint | Descripción |
|---|---|---|---|
| `action_id` | `STRING` | **PK** | UUID de la acción |
| `conv_id` | `STRING` | NOT NULL, INDEX | ID de conversación |
| `user_id` | `STRING` | NOT NULL, INDEX | Usuario que ejecutó la acción |
| `action_type` | `STRING` | NOT NULL | Tipo: `buy`, `ignore`, `click`, etc. |
| `payload` | `JSON` | nullable | Metadatos adicionales |
| `created_at` | `TIMESTAMP` | NOT NULL | Timestamp de la acción |

```{=latex}
\end{entitybox}
```

```{=latex}
\begin{entitybox}{ExperimentResult}
```

Resultados de cada ejecución del test estadístico. Múltiples runs por experimento (cada ejecución del cron genera un snapshot).

| Campo | Tipo | Constraint | Descripción |
|---|---|---|---|
| `run_id` | `STRING` | **PK** | UUID de la ejecución |
| `exp_id` | `STRING` | FK $\rightarrow$ Experiment | Experimento evaluado |
| `n_a` | `INT` | NOT NULL | Muestras en grupo A |
| `n_b` | `INT` | NOT NULL | Muestras en grupo B |
| `stat_a` | `FLOAT` | NOT NULL | Estadístico de A |
| `stat_b` | `FLOAT` | NOT NULL | Estadístico de B |
| `z_score` | `FLOAT` | nullable | Z-score (frecuentista) |
| `p_value` | `FLOAT` | nullable | p-valor (frecuentista) |
| `prob_b_gt_a` | `FLOAT` | nullable | $P(B > A)$ (bayesiano) |
| `method` | `ENUM` | NOT NULL | `FREQ` \| `BAYES` |
| `is_significant` | `BOOL` | NOT NULL | Si alcanzó significancia |
| `executed_at` | `TIMESTAMP` | NOT NULL | Timestamp de ejecución |

```{=latex}
\end{entitybox}
```

### Relaciones

```{=latex}
\begin{infobox}
```

- **Experiment** $\xrightarrow{1:N}$ **ExperimentAssignment**: Un experimento tiene muchas asignaciones. La PK compuesta `(exp_id, user_id)` previene asignaciones duplicadas.
- **Experiment** $\xrightarrow{1:N}$ **ExperimentResult**: Cada ejecución del cron genera un nuevo `run_id`.
- **ExperimentAssignment** $\xleftrightarrow{conv\_id}$ **ConversationAction**: Join por `conv_id` para cruzar acciones con grupo experimental.
- **Experiment.client\_id** es `NULL` cuando `scope = CROSS` (experimentos cross-plataforma).

```{=latex}
\end{infobox}
```

### Decisiones de diseño

```{=latex}
\begin{warnbox}
```

1. **Tabla única `Experiment`** en lugar de dos tablas separadas (`ByClient` / `Cross`). El campo `scope` discrimina. Simplifica queries y evita duplicar schema.
2. **Asignaciones inmutables**: una vez escrito, un registro en `ExperimentAssignment` no se actualiza. Esto garantiza consistencia del split.
3. **Múltiples runs en `ExperimentResult`**: permite ver la evolución del test estadístico a lo largo del tiempo y detectar cuándo se alcanzó significancia.
4. **`split_hash_seed`** en lugar de una función arbitraria: `hash(user_id + seed) % 100 < split_ratio * 100` es determinista, reproducible y no requiere almacenar código.

```{=latex}
\end{warnbox}
```

\newpage

## Arquitectura en Google Cloud

```{=latex}
\begin{metabox}
```

**Stack recomendado para implementar el sistema de experimentación en GCP.**

```{=latex}
\end{metabox}
```

### Componentes y servicios GCP

```{=latex}
\begin{center}
\resizebox{\textwidth}{!}{%
\begin{tikzpicture}[
    svc/.style={rectangle, draw=brandblue, thick, fill=brandblue!8, rounded corners=4pt,
        inner sep=8pt, text width=4cm, align=center, font=\small\sffamily},
    db/.style={cylinder, draw=brandblue!70, fill=brandblue!15, shape border rotate=90,
        inner sep=6pt, text width=3cm, align=center, font=\small\sffamily,
        minimum height=1.2cm},
    arr/.style={-{Stealth[length=6pt]}, thick, brandblue!60},
    lbl/.style={font=\scriptsize\sffamily, fill=white, inner sep=1pt}
]

% Services
\node[svc] (api) {Cloud Run\\{\scriptsize API / Splitter}};
\node[svc, right=2.5cm of api] (executor) {Cloud Run Job\\{\scriptsize ExperimentExecutor}};
\node[svc, above=1.5cm of executor] (scheduler) {Cloud Scheduler\\{\scriptsize Cron trigger}};

% Databases
\node[db, below=2cm of api] (firestore) {Firestore\\{\scriptsize Experiment\\Assignment}};
\node[db, below=2cm of executor] (bq) {BigQuery\\{\scriptsize ConversationAction\\ExperimentResult}};

% Extras
\node[svc, right=2.5cm of executor] (studio) {YaloStudio\\{\scriptsize Dashboard}};

% Arrows
\draw[arr] (api) -- node[lbl,left]{read/write} (firestore);
\draw[arr] (scheduler) -- node[lbl,right]{trigger} (executor);
\draw[arr] (executor) -- node[lbl,left]{query} (bq);
\draw[arr] (executor.south west) -- node[lbl,below left,pos=0.4]{read splits} (firestore.east);
\draw[arr] (executor) -- node[lbl,above]{write results} (bq);
\draw[arr] (studio) -- node[lbl,above]{query} (bq);
\draw[arr] (api.south east) -- node[lbl,below right,pos=0.6]{log actions} (bq.north west);

\end{tikzpicture}
}%
\end{center}
```

### Mapping de servicios

| Componente | Servicio GCP | Justificación |
|---|---|---|
| **Experiment + Assignment** | **Firestore** | Lecturas de baja latencia en hot-path (cada request). Modelo documental flexible para JSON (`value_a`, `value_b`). |
| **ConversationAction** | **BigQuery** | Append-only, alto volumen, optimizado para analytics. Streaming inserts desde el API. |
| **ExperimentResult** | **BigQuery** | Tabla analítica, consumida por dashboards. Colocalizada con `ConversationAction` para joins eficientes. |
| **Check Experiments + Splitter** | **Cloud Run** | Servicio HTTP stateless. Escala a cero cuando no hay tráfico. Integrado al pipeline conversacional existente. |
| **ExperimentExecutor** | **Cloud Run Jobs** | Ejecución batch programada. Sin servidor persistente. Timeout configurable para análisis pesados. |
| **Cron trigger** | **Cloud Scheduler** | Dispara el Job con frecuencia configurable (e.g. diario 03:00 UTC). |
| **Dashboard** | **Looker Studio** / YaloStudio | Conectado a BigQuery para visualizar resultados en tiempo real. |

### Flujo de datos en GCP

```{=latex}
\begin{metabox}
```

1. **Request entrante** $\rightarrow$ Cloud Run (API) lee `Experiment` activo desde Firestore.
2. Cloud Run evalúa `split_hash_seed` y escribe/lee `ExperimentAssignment` en Firestore.
3. Cloud Run inyecta la variante (`value_a` o `value_b`) en el pipeline y retorna la respuesta.
4. Las acciones del usuario se loguean vía **streaming insert** a BigQuery (`ConversationAction`).
5. **Cloud Scheduler** dispara diariamente el **Cloud Run Job** (ExperimentExecutor).
6. El Job lee asignaciones de Firestore, hace JOIN con acciones en BigQuery, ejecuta el test y escribe `ExperimentResult`.
7. Si `is_significant = true`, actualiza `Experiment.status = DONE` en Firestore.

```{=latex}
\end{metabox}
```

### Consideraciones de costos

```{=latex}
\begin{infobox}
```

- **Firestore**: ~\$0.06/100K lecturas. Con cache en el Cloud Run, las lecturas se reducen significativamente (un experimento activo cambia poco).
- **BigQuery**: \$5/TB escaneado para queries. Usar particionamiento por `created_at` y clustering por `conv_id` para minimizar costos.
- **Cloud Run**: Se cobra por request y CPU/mem usada. Escala a cero = costo cero en idle.
- **Cloud Run Jobs**: Se cobra solo por el tiempo de ejecución. Un análisis estadístico diario de minutos cuesta centavos.

```{=latex}
\end{infobox}
```

## Particularidades y riesgos

```{=latex}
\begin{warnbox}
```

**Puntos críticos a resolver antes de implementar:**

```{=latex}
\end{warnbox}
```

1. **Persistencia de la asignación de grupo.** Si la `split_foo` se basa en hash y el experimento cambia de parámetros, usuarios podrían cambiar de grupo mid-experiment, invalidando los resultados. La asignación debe quedar registrada en `#experimentData` al primer contacto y no recalcularse.

2. **Definición de la métrica objetivo.** El sistema asume que `ActionsByConvId` contiene todas las acciones relevantes. Es necesario definir un contrato claro sobre qué acciones se trackean y cómo se mapean a la métrica del experimento.

3. **Interacción entre experimentos.** Aunque se ejecuta uno por vez, un usuario que participó en un experimento previo podría tener comportamiento residual que afecte al siguiente. Considerar períodos de washout entre experimentos.

4. **Volumen muestral por cliente.** Clientes con bajo volumen de usuarios podrían tardar semanas o meses en alcanzar `n_muestras_minimas`. Definir una política de timeout o de relajación del nivel de significancia para estos casos.

5. **Propagación de la variante.** El campo `field` define qué cambia, pero el mecanismo de inyección de la variante en el pipeline debe ser genérico. Si hoy varía el `prompt_template` pero mañana se quiere variar un parámetro de un tool, el `ExperimentSplitter` necesita saber cómo propagar esa variante al componente correcto.

6. **Consistencia en conversaciones multi-turno.** Un usuario debe recibir la misma variante durante toda una conversación, incluso si el experimento cambia de estado entre turnos. Anclar la asignación al `conv_id` además del `user_id`.

## Fases de implementación sugeridas

```{=latex}
\begin{metabox}
```

**Fase 1 -- Fundamentos:**
Implementar `ExperimentsByClient`, `ExperimentSplitter` y el registro de asignaciones. Variante limitada a `prompt_template`. Sin ejecución automática de tests.

**Fase 2 -- Ejecución:**
Implementar `ExperimentExecutor` como CronJob con test frecuentista. Integrar `ActionsByConvId` como fuente de métricas. Dashboard básico en `ExperimentResultsByClient`.

**Fase 3 -- Escala:**
Agregar `ExperimentsCross`, enfoque bayesiano, y exposición de resultados como Tool para modelos conversacionales. Optimizar la cola de prioridad de experimentos.

```{=latex}
\end{metabox}
```
