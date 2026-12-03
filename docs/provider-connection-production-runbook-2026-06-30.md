# Provider Connection Production Runbook - 2026-06-30

Status: active operator runbook; retained as the current provider-connection procedure.

Purpose: configure the production supplier matrix through DB-managed provider
connections after provider environment configuration has been retired.

Boundary:

- Cloud owns provider runtime connection detail, readiness, diagnostics, and
  execution evidence.
- Cloud does not own WordPress writes, approval truth, ability registry truth,
  workflow registry truth, prompt/router/preset truth, or local governance.
- Supplier secrets must be entered through `/admin/ai-resources` provider
  connections. Do not put provider credentials back into `.env.deploy`,
  `.env.local`, deploy scripts, release docs, or shell command history.

## Current Gate

The script defaults to local stub fixtures (`--dry-run`), with no DB, Docker,
or Provider requests; it requires local `python3` (standard library only).
A successful dry run proves only the fixture matrix and
must not be recorded as live provider readiness. Run it locally with:

```bash
bash deploy/remote-provider-matrix-smoke.sh --dry-run
```

Real connection tests require explicit `--live`, may incur Provider charges,
and require authorization for that operational check (and for production access
when applicable). Do not run them solely to manufacture observation data.
Existing no-argument invocations now produce stub evidence only. Unknown or
combined mode arguments are rejected before any external command.

After authorization, run the full live matrix gate on the production host:

```bash
cd /opt/npcink-ai-cloud/current
bash deploy/remote-provider-matrix-smoke.sh --live
```

The production matrix is not complete until these capabilities are present:

- `text_generation`
- `image_generation`
- `web_search`
- `image_source`
- `embedding`
- `vector_store`

When only the currently deployed text/image subset is expected, use:

```bash
cd /opt/npcink-ai-cloud/current
NPCINK_CLOUD_REQUIRED_PROVIDER_CAPABILITIES=text_generation,image_generation \
  bash deploy/remote-provider-matrix-smoke.sh --live
```

## Configure In Admin

Open `/admin/ai-resources`, create or edit provider connections, and use the
provider test action after each save. Credentials are masked in responses and
stored encrypted at rest.

- Use a distinct Provider ID for each enabled model connection, even when two
  accounts use the same supplier preset. A disabled draft may share an ID but
  cannot be enabled until the conflict is resolved. Existing conflicts are not
  automatically reassigned; review current usages before disabling a connection.
- Replacing a Key checks all selected models against the new account directory
  before saving. If any are unavailable, the existing Key and saved selection
  stay in place. Fetch the directory with the replacement Key and review the
  listed models before trying again. A directory check does not run inference.
- Catalog sync chooses automatic WordPress candidates from eligible enabled
  models before selecting the primary and fallback. Existing Admin-managed
  candidate chains are not rewritten by sync. After a test request, use its
  `run_id` to inspect the recorded provider, model, instance and fallback rather
  than assuming that the currently displayed primary was used.

### Model onboarding change verification (non-production)

On a disposable loopback PostgreSQL 16 server, create the empty database
`npcink_model_onboarding_test` and run:

```bash
NPCINK_TEST_MODEL_ONBOARDING_POSTGRES_URL=postgresql+psycopg://fixture@127.0.0.1:55517/npcink_model_onboarding_test \
  .venv/bin/python -m pytest -q tests/integration/test_model_onboarding_postgres.py
```

The example assumes a test-only `fixture` role and port `55517`. The test uses
unique schemas, removes them on exit, and stubs the supplier directory. It
checks simultaneous create, simultaneous enable, and preservation of synthetic
legacy conflicts. It is not an inventory of duplicates in a deployed database.

After the shared M4 preview is available to this candidate, use a temporary
WordPress draft and a disposable connection with a no-charge model:

1. In `/admin/ai-resources`, fetch the account catalog, select a text model,
   save, and test the connection. Record the selected model and the candidate
   revision. Use a separate fixture ID; do not replace a shared provider or route.
2. Generate a title in WordPress. Use `run_id` to verify the actual model,
   provider, and fallback flag. Try an incompatible test Key; the save should
   be rejected, and a second title request should still hit the original model.
3. Have the operator judge the title against the source, choose whether to
   adopt it, explicitly save the draft, and reload to verify the title. Do not
   publish. Keep the operator's decision separate from the technical routing
   result and remove the temporary fixtures after acceptance.

Minimum field mapping:

| Capability | Connection ID | Provider ID | Kind | Base URL | Runtime Profile |
| --- | --- | --- | --- | --- | --- |
| Generic web search | `search_tavily` | `tavily` | `web_search_provider` | `https://api.tavily.com` | `web-search.managed` |
| Chinese/general web search | `search_bocha` | `bocha` | `web_search_provider` | `https://api.bochaai.com/v1` | `web-search.managed` |
| Doubao Search Custom | `search_doubao_search` | `doubao_search` | `web_search_provider` | `https://open.feedcoopapi.com` | `web-search.managed` |
| Actor-backed web search | `search_apify` | `apify` | `web_search_provider` | `https://api.apify.com/v2` | `web-search.managed` |
| Zhihu search | `search_zhihu` | `zhihu` | `web_search_provider` | `https://developer.zhihu.com` | `web-search.managed` |
| Unified AI web search | `search_anysearch` | `anysearch` | `web_search_provider` | `https://api.anysearch.com` | `web-search.managed` |
| URL reader enhancement | `search_jina_reader` | `jina_reader` | `web_search_provider` | `https://r.jina.ai` | `web-search.reader` |
| Image source | `image_unsplash` | `unsplash` | `image_source_provider` | `https://api.unsplash.com` | `image-source.managed` |
| Model provider with embeddings | `siliconflow_env` | `siliconflow` | `siliconflow` | `https://api.siliconflow.cn/v1` | `text.ai`, `embed.default` |
| Model provider with embeddings | `openai_env` | `openai` | `openai_compatible` | upstream `/v1` URL | `text.ai`, `embed.default` |
| Self-hosted embedding model provider | `tei_env` | `tei` | `tei` | TEI base URL | `embed.default` |
| Vector store | `vector_zilliz` | `zilliz` | `vector_store_provider` | Zilliz URI | `site-knowledge.vector-store` |

Use at least one configured provider for each required capability. For search,
the supported primary providers are `search_tavily`, `search_bocha`,
`search_doubao_search`, `search_apify`, `search_zhihu`, and
`search_anysearch`; they all project to `web_search`, while provider-specific
requests can still select the matching provider. `search_jina_reader` is
optional URL reader enhancement and should not be counted as the primary search
provider.

## Config JSON Templates

Use these JSON objects in the provider connection config field as needed.
Omit empty optional keys rather than storing placeholders.

Tavily:

```json
{
  "provider_mode": "auto",
  "timeout_seconds": 15,
  "cost_per_query": 0
}
```

Bocha:

```json
{
  "provider_mode": "auto",
  "timeout_seconds": 15,
  "cost_per_query": 0
}
```

Doubao Search Custom:

```json
{
  "provider_mode": "auto",
  "search_path": "/search_api/web_search",
  "timeout_seconds": 15,
  "cost_per_query": 0.02
}
```

Apify:

```json
{
  "provider_mode": "auto",
  "actor_id": "apify/google-search-scraper",
  "timeout_seconds": 30,
  "cost_per_query": 0
}
```

Jina Reader:

```json
{
  "timeout_seconds": 15,
  "max_pages": 1,
  "cost_per_page": 0
}
```

Zhihu:

```json
{
  "provider_mode": "auto",
  "search_path": "/api/v1/content/zhihu_search",
  "global_search_path": "/api/v1/content/global_search",
  "hot_list_path": "/api/v1/content/hot_list",
  "direct_answer_path": "/v1/chat/completions",
  "timeout_seconds": 15,
  "cost_per_query": 0,
  "hot_list_cache_ttl_seconds": 3600
}
```

AnySearch:

```json
{
  "provider_mode": "auto",
  "timeout_seconds": 20,
  "cost_per_query": 0
}
```

AnySearch is last in the automatic provider order by default. Use explicit
provider selection for a bounded canary before relying on automatic fallback.
The current adapter fails closed when recency or domain filters are requested.
Set `cost_per_query` only after the actual supplier billing basis is confirmed.

Image source:

```json
{
  "provider_mode": "auto",
  "timeout_seconds": 15,
  "cost_per_query": 0
}
```

Embedding:

```json
{
  "model_id": "BAAI/bge-m3",
  "site_knowledge_model_id": "BAAI/bge-m3",
  "dimensions": 1024
}
```

`site_knowledge_model_id` is optional and separates the Site Knowledge
embedding model from a connection's general default model. When `model_ids` is
present, the selected Site Knowledge model must be included in that declared
allowlist or the runtime projection fails closed. For Chinese-first and
Chinese-English cross-language retrieval, use `BAAI/bge-m3`; do not use an
English-only embedding model for Site Knowledge.

TEI embedding:

```json
{
  "model_id": "BAAI/bge-m3",
  "model_ids": "BAAI/bge-m3",
  "dimensions": 1024,
  "timeout_seconds": 12,
  "region": "self-hosted"
}
```

Zilliz vector store:

```json
{
  "uri": "https://example.zillizcloud.com",
  "database": "npcink",
  "collection": "site_chunks",
  "timeout_seconds": 10
}
```

## Closeout Checks

After saving and testing the connections:

```bash
cd /opt/npcink-ai-cloud/current
bash deploy/remote-provider-status.sh
bash deploy/remote-provider-matrix-smoke.sh --live
```

Expected closeout:

- live matrix gate exits with status `0` and reports `mode=live`, `live_validation=true`;
- `missing_capabilities` is empty;
- provider truth is `db_managed_provider_connections`;
- secret exposure is `none`;
- runtime projection counts are non-zero for `web_search`, `image_source`,
  `embedding`, and `vector_store`;
- text and image runtime smoke still pass.

If the matrix gate fails only on `web_search`, `image_source`, `embedding`, or
`vector_store`, the missing item is a provider connection/configuration issue,
not a deploy issue.
