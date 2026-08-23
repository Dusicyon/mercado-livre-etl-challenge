[Português](README_PT-BR.md) | **Español**

# Desafío Técnico — ETL Mercado Libre Argentina

## Objetivo

Automatizar un proceso ETL en Python para consultar publicaciones nuevas de **Samsung Galaxy S24** en Mercado Libre Argentina (`site_id=MLA`), enriquecer los resultados con el detalle de `/items`, convertir precios a USD y persistir los datos en PostgreSQL para responder las preguntas del desafío mediante SQL.

## Arquitectura

```text
Mercado Libre API
      |
      |  /sites/MLA/search (paginación de 50, estrategia primaria)
      |  /products/search + /products/{id}/items (fallback ante HTTP 403)
      |  /items (detalle / enriquecimiento)
      |  /currency_conversions/search (ARS -> USD)
      v
 Python ETL
 Extract -> Transform -> Load
      |
      v
 PostgreSQL
 etl_runs + sellers + currency_rates + items
      |
      v
 SQL de análisis
```

### Decisiones

1. **PostgreSQL local**: permite reproducir la solución sin depender de un proveedor cloud.
2. **Paginación fija de 50**: cumple explícitamente el requisito del desafío; `max_records` es configurable.
3. **Solo productos nuevos**: se envía `condition=new` a la API y se vuelve a filtrar antes de cargar.
4. **Enriquecimiento con `/items`**: warranty y shipping pueden necesitar el detalle completo del ítem.
5. **Precio en USD**: se obtiene el ratio desde `/currency_conversions/search` y se almacena `price_usd`.
6. **JOB_RUN único**: se genera una sola vez al inicio y se reutiliza en todas las tablas/registros de esa corrida.
7. **Configuración fuera del código**: parámetros funcionales están en `config.yaml`; credenciales/conexiones están en `.env`.
8. **Manejo de errores**: timeout, retries con backoff, tratamiento de HTTP 429, logs y estado FAILED/SUCCESS en `etl_runs`.
9. **Idempotencia por corrida**: claves primarias compuestas con `job_run` evitan duplicados dentro de la misma ejecución y preservan histórico entre ejecuciones.
10. **Compatibilidad con la API actual**: la estrategia primaria sigue siendo `/sites/MLA/search`, pero si Mercado Libre responde HTTP 403 el cliente activa un fallback que usa `/products/search` para descubrir productos de catálogo y `/products/{product_id}/items` para intentar recuperar publicaciones reales. Nunca se usan productos de catálogo como si fueran publicaciones cuando no existe `seller_id` real.

## Modelo de datos

### `etl_runs`
| Campo | Tipo |
|---|---|
| job_run | TIMESTAMP PK |
| query_text | VARCHAR(255) |
| site_id | VARCHAR(10) |
| started_at | TIMESTAMP |
| finished_at | TIMESTAMP |
| status | VARCHAR(20) |
| records_extracted | INTEGER |
| error_message | TEXT |

### `sellers`
| Campo | Tipo |
|---|---|
| job_run | TIMESTAMP PK/FK |
| seller_id | BIGINT PK |
| seller_nickname | VARCHAR(255) |

### `currency_rates`
| Campo | Tipo |
|---|---|
| job_run | TIMESTAMP PK/FK |
| from_currency | VARCHAR(10) PK |
| to_currency | VARCHAR(10) PK |
| rate | NUMERIC(20,10) |

### `items`
| Campo | Tipo |
|---|---|
| job_run | TIMESTAMP PK/FK |
| item_id | VARCHAR(40) PK |
| title | TEXT |
| seller_id | BIGINT FK |
| condition | VARCHAR(30) |
| price | NUMERIC(18,2) |
| currency_id | VARCHAR(10) |
| price_usd | NUMERIC(18,2) |
| is_price_outlier | BOOLEAN |
| price_outlier_reason | TEXT |
| sold_quantity | INTEGER |
| available_quantity | INTEGER |
| warranty_text | TEXT |
| warranty_type | TEXT |
| warranty_time | TEXT |
| has_warranty | BOOLEAN |
| shipping_mode | VARCHAR(50) |
| logistic_type | VARCHAR(80) |
| free_shipping | BOOLEAN |
| local_pick_up | BOOLEAN |
| store_pick_up | BOOLEAN |
| shipping_methods | JSONB |
| permalink | TEXT |

Todos los datos persistidos tienen el mismo `JOB_RUN` para la misma ejecución.

## Cómo ejecutar

### 1. Requisitos

- Python 3.11+
- Docker + Docker Compose (recomendado para PostgreSQL)
- Git

### 2. Configuración

```bash
cp .env.example .env
```

Si la API exige autenticación en el entorno usado, definir `MELI_ACCESS_TOKEN` en `.env`. La credencial nunca debe entrar al repositorio.

### 3. Base de datos

```bash
docker compose up -d
```

El archivo `sql/ddl.sql` se ejecuta automáticamente al crear el volumen por primera vez.

### 4. Ambiente Python

```bash
python -m venv .venv
```

Linux/macOS:

```bash
source .venv/bin/activate
```

Windows PowerShell:

```powershell
.venv\Scripts\Activate.ps1
```

Instalar dependencias:

```bash
pip install -r requirements.txt
```

### 5. Ejecutar ETL

```bash
python src/etl.py
```

Al finalizar, el log muestra el `job_run`. Ese valor identifica el snapshot de la corrida.

### 6. Tests

```bash
pytest -q
```

## Queries que responden el desafío

> Las versiones completas están en `sql/queries.sql`.

### 1. ¿Hay algún vendedor con múltiples publicaciones? ¿Cuántas?

```sql
SELECT seller_id, COUNT(*) AS publication_count
FROM items
WHERE job_run = :job_run
GROUP BY seller_id
HAVING COUNT(*) > 1
ORDER BY publication_count DESC;
```

### 2. ¿Promedio de ventas por seller?

Interpretación principal: promedio de `sold_quantity` de las publicaciones de cada seller.

```sql
SELECT
    seller_id,
    COUNT(*) AS publications,
    SUM(sold_quantity) AS total_sold_quantity,
    ROUND(AVG(sold_quantity)::numeric, 2) AS avg_sales_per_publication
FROM items
WHERE job_run = :job_run
GROUP BY seller_id
ORDER BY avg_sales_per_publication DESC;
```

Como el enunciado puede interpretarse también como el promedio del total vendido entre sellers, `sql/queries.sql` incluye esa segunda consulta.

### 3. ¿Cuál es el precio promedio en dólares?

La solución conserva el promedio **raw** (todos los valores tal como llegan de la API) y presenta también una lectura de calidad excluyendo únicamente outliers extremos marcados por IQR. Nunca se sobrescribe ni elimina el precio original.

```sql
SELECT
    ROUND(AVG(price_usd)::numeric, 2) AS average_price_usd_raw,
    ROUND(AVG(price_usd) FILTER (WHERE NOT is_price_outlier)::numeric, 2) AS average_price_usd_without_outliers,
    COUNT(*) FILTER (WHERE is_price_outlier) AS flagged_price_outliers
FROM items
WHERE job_run = :job_run
  AND price_usd IS NOT NULL;
```

### 4. ¿Porcentaje de artículos con garantía?

```sql
SELECT ROUND(
    100.0 * COUNT(*) FILTER (WHERE has_warranty)
    / NULLIF(COUNT(*), 0), 2
) AS warranty_percentage
FROM items
WHERE job_run = :job_run;
```

### 5. ¿Métodos de Shipping que ofrecen?

```sql
SELECT
    shipping_mode,
    logistic_type,
    free_shipping,
    local_pick_up,
    store_pick_up,
    COUNT(*) AS publications
FROM items
WHERE job_run = :job_run
GROUP BY shipping_mode, logistic_type, free_shipping, local_pick_up, store_pick_up
ORDER BY publications DESC;
```

## Compatibilidad con Mercado Libre en 2026

Durante la validación de la solución con una aplicación OAuth real se observó el siguiente comportamiento:

- `GET /users/me` -> HTTP 200;
- `GET /sites/MLA` -> HTTP 200;
- `GET /products/search` -> HTTP 200;
- `GET /products/{PRODUCT_ID}` -> HTTP 200;
- `GET /sites/MLA/search` -> HTTP 403 incluso con Access Token válido;
- el mismo `/sites/{SITE_ID}/search` también devolvió HTTP 403 para `MLB`.

Por ese motivo, el código conserva **`/sites/MLA/search` como estrategia primaria**, porque es el endpoint solicitado en el desafío, pero implementa un fallback controlado ante HTTP 403:

```text
/sites/MLA/search
        |
        | HTTP 403
        v
/products/search (site_id=MLA, q=Samsung Galaxy S24, páginas de 50)
        |
        v
/products/{PRODUCT_ID}/items
        |
        v
ITEM_ID reales
        |
        v
/items?ids=...
```

El fallback **no convierte productos de catálogo en publicaciones ficticias**. `/products/{PRODUCT_ID}/items` se trata como compatibilidad *best-effort*: Mercado Libre ha anunciado cambios/deprecaciones sobre este flujo de competencia de catálogo, por lo que puede devolver `404 No winners found` o no exponer publicaciones. Si no se obtiene ninguna publicación real, la ejecución falla explícitamente y registra el motivo en `etl_runs`. Esto es intencional: responder preguntas de sellers, ventas o shipping con datos de catálogo sin `seller_id` sería analíticamente incorrecto.

Esta decisión permite demostrar manejo de cambios/restricciones de API sin ocultar una limitación externa ni falsear los datos del desafío.

## Flujo ETL explicado

### Extract

`/sites/MLA/search` busca `Samsung Galaxy S24`, con `condition=new`, `limit=50` y `offset` incremental. La extracción termina al llegar al total retornado por la API o al `max_records` configurado. Si ese endpoint responde HTTP 403, se activa el fallback documentado arriba, manteniendo páginas de 50 en `/products/search` y recuperando solamente publicaciones reales expuestas por `/products/{PRODUCT_ID}/items`.

Después, `/items` trae el detalle de los IDs obtenidos. Esto permite enriquecer warranty y shipping sin hacer una llamada individual por cada publicación.

Por último, `/currency_conversions/search` obtiene el ratio de cada moneda encontrada hacia USD.

### Transform

Para cada publicación:

- normaliza `seller_id`;
- conserva solo publicaciones nuevas;
- obtiene `sold_quantity`;
- transforma el precio hacia USD;
- marca outliers extremos de precio mediante IQR sin modificar el dato original;
- identifica garantía desde `warranty`, `WARRANTY_TYPE` o `WARRANTY_TIME`;
- normaliza shipping (`mode`, `logistic_type`, pickup, free shipping y methods).

### Load

Los datos se insertan dentro de PostgreSQL conservando el mismo `JOB_RUN`. Eso crea snapshots históricos: dos ejecuciones diferentes no pisan los datos entre sí.

## Calidad de datos: títulos y precios atípicos

Durante la validación real se detectaron dos situaciones de calidad de datos y se trataron sin alterar la fuente:

1. **Título ausente en algunas publicaciones del fallback.** Algunos resultados de `/products/{PRODUCT_ID}/items` no incluyen `title`. El ETL intenta primero el título del item y, si no existe, conserva el `name` del producto de catálogo asociado como fallback rastreable. Como última defensa utiliza `Item {ITEM_ID}`; por lo tanto, no se cargan títulos vacíos.
2. **Precio extremo informado por la API.** En una corrida real apareció una publicación con `price = 1.000.000.000 ARS`. La tasa `ARS -> USD` estaba correcta, por lo que el valor no era un error de conversión sino un dato atípico de la fuente. El ETL **preserva el precio original** y agrega `is_price_outlier` + `price_outlier_reason`.

La detección utiliza el rango intercuartílico (IQR) por corrida, con límite extremo de `Q1 - 3*IQR` y `Q3 + 3*IQR`. La regla no elimina filas ni modifica `price`/`price_usd`; solamente habilita una lectura analítica adicional.

Esto permite responder la pregunta de precio de dos formas transparentes: el promedio raw requerido por el desafío y un promedio sin outliers extremos para análisis de calidad.

## Resultado de la validación

Última corrida validada: `2026-08-23 20:09:28` (UTC).

- Estado: `SUCCESS`
- Publicaciones cargadas: `200`
- Sellers distintos: `165`
- Condición: `200/200 new`
- Publicaciones con garantía: `196/200` (`98,00%`)
- Precio promedio raw: `USD 3.849,24`
- Precio promedio sin el outlier extremo identificado: `USD 516,27`
- Outliers de precio marcados: `1`
- `sold_quantity`: la API devolvió `0` para las 200 publicaciones obtenidas por el fallback; por lo tanto, la consulta de promedio de ventas queda implementada, pero ese resultado no se considera representativo para análisis comercial.
- Shipping: `me2` en las 200 publicaciones. Distribución por `logistic_type`: `drop_off` 125 (62,5%), `xd_drop_off` 52 (26,0%), `cross_docking` 15 (7,5%) y `fulfillment` 8 (4,0%).
- Sellers con múltiples publicaciones: sí; en la muestra validada el máximo observado fue de 5 publicaciones para un mismo seller.

Estos valores corresponden a una corrida puntual y pueden cambiar en ejecuciones futuras porque los datos provienen de la API en tiempo de ejecución.

## Manejo de errores

- timeout HTTP;
- hasta 3 intentos;
- backoff entre intentos;
- tratamiento específico de HTTP 429;
- excepción ante respuesta de cambio sin `rate`/`ratio`;
- ejecución marcada como `FAILED` con mensaje de error;
- credenciales nunca hardcodeadas.

## Oportunidades de mejora

Para una solución productiva:

- orchestration con Airflow/Prefect;
- Dockerizar también el ETL;
- incremental/delta en lugar de snapshot completo;
- observabilidad y métricas;
- secret manager;
- staging/raw layer para conservar JSON original;
- validación de calidad con Great Expectations/Pandera;
- carga en BigQuery y dashboard en Looker Studio;
- CI con GitHub Actions para tests y lint.

