[**Português**](README_PT-BR.md) | [Español](README.md)

# Desafio Técnico — ETL Mercado Livre Argentina

## Objetivo

Automatizar um processo ETL em Python para consultar publicações novas de **Samsung Galaxy S24** no Mercado Livre Argentina (`site_id=MLA`), enriquecer os resultados com o detalhe de `/items`, converter preços para USD e persistir os dados no PostgreSQL para responder às perguntas do desafio por meio de SQL.

## Arquitetura

```text
Mercado Livre API
      |
      |  /sites/MLA/search (paginação de 50, estratégia primária)
      |  /products/search + /products/{id}/items (fallback em HTTP 403)
      |  /items (detalhe / enriquecimento)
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
 SQL de análise
```

### Decisões

1. **PostgreSQL local**: permite reproduzir a solução sem depender de um provedor cloud.
2. **Paginação fixa de 50**: atende explicitamente ao requisito do desafio; `max_records` é configurável.
3. **Somente produtos novos**: `condition=new` é enviado à API e a condição é novamente validada antes da carga.
4. **Enriquecimento com `/items`**: garantia e shipping podem exigir o detalhe completo do item.
5. **Preço em USD**: a taxa é obtida em `/currency_conversions/search` e o resultado é armazenado em `price_usd`.
6. **JOB_RUN único**: gerado uma vez no início e reutilizado em todas as tabelas e registros da execução.
7. **Configuração fora do código**: parâmetros funcionais ficam em `config.yaml`; credenciais e conexões ficam em `.env`.
8. **Tratamento de erros**: timeout, retries com backoff, tratamento de HTTP 429, logs e status `FAILED`/`SUCCESS` em `etl_runs`.
9. **Idempotência por execução**: chaves primárias compostas com `job_run` evitam duplicidade dentro da mesma execução e preservam o histórico.
10. **Compatibilidade com a API atual**: `/sites/MLA/search` permanece como estratégia primária; caso retorne HTTP 403, o cliente usa `/products/search` para descobrir produtos de catálogo e `/products/{product_id}/items` para recuperar publicações reais. Produtos de catálogo sem `seller_id` real não são tratados como publicações.

## Modelo de dados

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

Todos os dados persistidos recebem o mesmo `JOB_RUN` dentro da mesma execução.

## Como executar

### 1. Requisitos

- Python 3.11+
- Docker + Docker Compose (recomendado para PostgreSQL)
- Git

### 2. Configuração

```bash
cp .env.example .env
```

Se a API exigir autenticação no ambiente utilizado, definir `MELI_ACCESS_TOKEN` no `.env`. A credencial nunca deve ser versionada no repositório.

### 3. Banco de dados

```bash
docker compose up -d
```

O arquivo `sql/ddl.sql` é executado automaticamente ao criar o volume pela primeira vez.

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

Instalar dependências:

```bash
pip install -r requirements.txt
```

### 5. Executar o ETL

```bash
python src/etl.py
```

Ao finalizar, o log exibe o `job_run`, que identifica o snapshot da execução.

### 6. Testes

```bash
pytest -q
```

## Queries que respondem ao desafio

> As versões completas estão em `sql/queries.sql`.

### 1. Existe algum vendedor com múltiplas publicações? Quantas?

```sql
SELECT seller_id, COUNT(*) AS publication_count
FROM items
WHERE job_run = :job_run
GROUP BY seller_id
HAVING COUNT(*) > 1
ORDER BY publication_count DESC;
```

### 2. Qual é a média de vendas por seller?

Interpretação principal: média de `sold_quantity` das publicações de cada seller.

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

Como o enunciado também pode ser interpretado como a média do total vendido entre sellers, `sql/queries.sql` inclui essa segunda consulta.

### 3. Qual é o preço médio em dólares?

A solução preserva a média **raw**, com todos os valores recebidos da API, e apresenta também uma leitura de qualidade excluindo somente outliers extremos marcados por IQR. O preço original nunca é sobrescrito nem removido.

```sql
SELECT
    ROUND(AVG(price_usd)::numeric, 2) AS average_price_usd_raw,
    ROUND(AVG(price_usd) FILTER (WHERE NOT is_price_outlier)::numeric, 2) AS average_price_usd_without_outliers,
    COUNT(*) FILTER (WHERE is_price_outlier) AS flagged_price_outliers
FROM items
WHERE job_run = :job_run
  AND price_usd IS NOT NULL;
```

### 4. Qual é o percentual de artigos com garantia?

```sql
SELECT ROUND(
    100.0 * COUNT(*) FILTER (WHERE has_warranty)
    / NULLIF(COUNT(*), 0), 2
) AS warranty_percentage
FROM items
WHERE job_run = :job_run;
```

### 5. Quais métodos de Shipping são oferecidos?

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

## Compatibilidade com Mercado Livre em 2026

Durante a validação da solução com uma aplicação OAuth real foi observado o seguinte comportamento:

- `GET /users/me` -> HTTP 200;
- `GET /sites/MLA` -> HTTP 200;
- `GET /products/search` -> HTTP 200;
- `GET /products/{PRODUCT_ID}` -> HTTP 200;
- `GET /sites/MLA/search` -> HTTP 403 mesmo com Access Token válido;
- o mesmo `/sites/{SITE_ID}/search` também retornou HTTP 403 para `MLB`.

Por esse motivo, o código mantém **`/sites/MLA/search` como estratégia primária**, pois é o endpoint solicitado no desafio, mas implementa um fallback controlado quando recebe HTTP 403:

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
ITEM_ID reais
        |
        v
/items?ids=...
```

O fallback **não transforma produtos de catálogo em publicações fictícias**. `/products/{PRODUCT_ID}/items` é tratado como compatibilidade *best-effort*: esse fluxo pode retornar `404 No winners found` ou não expor publicações. Se nenhuma publicação real for obtida, a execução falha explicitamente e registra o motivo em `etl_runs`. Responder perguntas de sellers, vendas ou shipping com dados de catálogo sem `seller_id` seria analiticamente incorreto.

Essa decisão permite tratar mudanças ou restrições da API sem ocultar uma limitação externa nem fabricar dados.

## Fluxo ETL explicado

### Extract

`/sites/MLA/search` busca `Samsung Galaxy S24`, com `condition=new`, `limit=50` e `offset` incremental. A extração termina ao atingir o total retornado pela API ou o `max_records` configurado. Se esse endpoint responder HTTP 403, é ativado o fallback descrito acima, mantendo páginas de 50 em `/products/search` e recuperando somente publicações reais expostas por `/products/{PRODUCT_ID}/items`.

Depois, `/items` busca o detalhe dos IDs obtidos, enriquecendo garantia e shipping sem exigir uma chamada individual para cada publicação.

Por fim, `/currency_conversions/search` obtém a taxa de cada moeda encontrada para USD.

### Transform

Para cada publicação:

- normaliza `seller_id`;
- mantém somente publicações novas;
- obtém `sold_quantity`;
- converte o preço para USD;
- marca outliers extremos de preço por IQR sem alterar o dado original;
- identifica garantia por `warranty`, `WARRANTY_TYPE` ou `WARRANTY_TIME`;
- normaliza shipping (`mode`, `logistic_type`, pickup, free shipping e methods).

### Load

Os dados são inseridos no PostgreSQL mantendo o mesmo `JOB_RUN`. Dessa forma, execuções diferentes formam snapshots históricos e não sobrescrevem umas às outras.

## Qualidade de dados: títulos e preços atípicos

Durante a validação real foram identificadas duas situações de qualidade de dados, tratadas sem alterar a fonte:

1. **Título ausente em algumas publicações do fallback.** Alguns resultados de `/products/{PRODUCT_ID}/items` não incluem `title`. O ETL tenta primeiro o título do item; se não existir, utiliza o `name` do produto de catálogo associado. Como última defesa utiliza `Item {ITEM_ID}`, evitando títulos vazios.
2. **Preço extremo informado pela API.** Em uma execução real apareceu uma publicação com `price = 1.000.000.000 ARS`. A taxa `ARS -> USD` estava correta, indicando que não se tratava de erro de conversão, mas de um dado atípico da fonte. O ETL preserva o preço original e adiciona `is_price_outlier` e `price_outlier_reason`.

A detecção utiliza intervalo interquartil (IQR) por execução, com limites extremos de `Q1 - 3*IQR` e `Q3 + 3*IQR`. A regra não elimina registros nem modifica `price` ou `price_usd`; apenas habilita uma leitura analítica adicional.

Assim, a pergunta de preço pode ser respondida de forma transparente com o valor raw exigido pelo desafio e também com uma média sem outliers extremos para análise de qualidade.

## Resultado da validação

Última execução validada: `2026-08-23 20:09:28` (UTC).

- Status: `SUCCESS`
- Publicações carregadas: `200`
- Sellers distintos: `165`
- Condição: `200/200 new`
- Publicações com garantia: `196/200` (`98,00%`)
- Preço médio raw: `USD 3.849,24`
- Preço médio sem o outlier extremo identificado: `USD 516,27`
- Outliers de preço marcados: `1`
- `sold_quantity`: a API retornou `0` para as 200 publicações obtidas pelo fallback; portanto, a consulta de média de vendas está implementada, mas esse resultado não é considerado representativo para análise comercial.
- Shipping: `me2` nas 200 publicações. Distribuição por `logistic_type`: `drop_off` 125 (62,5%), `xd_drop_off` 52 (26,0%), `cross_docking` 15 (7,5%) e `fulfillment` 8 (4,0%).
- Sellers com múltiplas publicações: sim; na amostra validada, o máximo observado foi de 5 publicações para o mesmo seller.

Esses valores correspondem a uma execução pontual e podem mudar em execuções futuras, pois os dados são obtidos da API em tempo de execução.

## Tratamento de erros

- timeout HTTP;
- até 3 tentativas;
- backoff entre tentativas;
- tratamento específico de HTTP 429;
- exceção quando a resposta de câmbio não contém `rate`/`ratio`;
- execução marcada como `FAILED` com mensagem de erro;
- credenciais nunca hardcoded.

## Oportunidades de melhoria

Para uma solução produtiva:

- orquestração com Airflow/Prefect;
- Dockerizar também o ETL;
- incremental/delta em vez de snapshot completo;
- observabilidade e métricas;
- secret manager;
- camada staging/raw para preservar o JSON original;
- validação de qualidade com Great Expectations/Pandera;
- carga no BigQuery e dashboard no Looker Studio;
- CI com GitHub Actions para testes e lint.

