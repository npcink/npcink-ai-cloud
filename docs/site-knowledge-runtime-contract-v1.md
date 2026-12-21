# Site Knowledge Runtime Contract v1

Status: MVP.

Cloud-managed Site Knowledge is a hosted runtime detail service. It indexes
bounded public WordPress content that the local WordPress side sends through the
Cloud Addon runtime client. It does not register WordPress abilities, own a
workflow registry, or write WordPress content.

## Current scope and extension discipline

The operator's latest decision on 2026-10-25 keeps current knowledge support
within text and images. Text includes the public post/page and opt-in comment
sources below; images use the existing bounded attachment projection. PDF and
video are explicitly deferred and have not been delivered. This supersedes the
earlier same-day choice to implement PDF page text and existing video captions.
A reserved type, metadata field or empty usage bucket is not ingestion,
retrieval, metering or product-availability evidence.

To keep later expansion possible without building it now:

- Preserve `(site_id, source_type, source_id)` throughout storage, vector
  identity, retrieval and typed removal; a bare WordPress post ID must not
  replace a source-qualified identity. Keep existing text/image compatibility.
- Preserve existing metadata, content-hash and image-fingerprint boundaries.
  Future source revisions and page/time locators need an explicit validated
  contract and propagation through chunking, both retrieval backends and the
  consumer. Current metadata capacity does not prove that locator pipeline.
- Keep WordPress as source, permission, local attachment and deletion truth.
  Any future producer must define its update/removal lifecycle. Generic
  post-ID cleanup is not evidence of typed removal for a new source kind.
- Keep reserved video/PDF usage buckets read-only and inactive. Before future
  activation, reconcile the legacy non-media text count and entitlement scope
  in the [usage contract](portal-site-knowledge-usage-contract-v1.md).

This extension floor does not require new tables, empty fields, parser
registries, queues, raw-file downloads, OCR, ASR or new commercial meters.
Future activation needs a newly agreed scope and real input-to-consumer
acceptance for each type. Current text/image delivery, production state and
human usage evidence still require their own verification.

## Runtime Abilities

The Cloud runtime accepts these static managed ability names:

- `npcink-cloud/site-knowledge-search`
- `npcink-cloud/site-knowledge-status`
- `npcink-cloud/site-knowledge-sync`

The matching contract versions are:

- `site_knowledge_search.v1`
- `site_knowledge_status.v1`
- `site_knowledge_sync.v1`

When Toolbox omits generic runtime routing fields, Cloud normalizes these
managed requests to:

- `profile_id`: `site-knowledge.managed`
- `execution_kind`: `knowledge`
- `ability_family`: `knowledge`
- `data_classification`: `public_site_content`

This normalization is a static runtime ingress compatibility path, not a Cloud
ability registry.

### Minimal signed WordPress query

Use the existing site signature, nonce and idempotency key on `POST /v1/runtime/execute`:

```json
{
  "ability_name": "npcink-cloud/site-knowledge-search",
  "contract_version": "site_knowledge_search.v1",
  "execution_pattern": "inline",
  "input": {"query": "站内资料", "write_posture": "suggestion_only"}
}
```

Cloud normalizes whitespace and keeps up to 500 characters. This is not a billable token bound.
Check `data.status` before reading results: a failed run is not an empty search. An empty index
cannot support site claims. Replay the same request with the same idempotency key and a fresh
nonce to recover the same `run_id`, not to authorize another dispatch. A client-supplied
`policy.embedding_price_cny` is rejected at ingress (422), even for a zero price.

Managed SiliconFlow VL-8B has no trusted server quote and billable input bound yet.
New searches and non-delete syncs (inline or queued) return HTTP 503
`provider.budget_configuration_missing` before commercial authorization, even with both
CNY limits set. No run, debit, queue signal or dispatch is created. Existing matching
runs (including failures) replay first. Status, delete and local queries are unaffected.

### WordPress native article incremental lifecycle (development opt-in)

The native article reader may be enabled only with an explicit development binding. WordPress Addon is the change producer; Cloud owns the isolated index, provider calls, metering and atomic last-change fence. The producer records a durable per-post marker and debounces delivery without blocking the editor save. It reads only the anonymous public REST view, never administrator `post_content`; hidden, password/member/download and other protected material is removed or the delivery is refused.

Each change is a single-post `native_article_change.v1` input under the outer `site_knowledge_sync.v1` ability. It contains only `contract_version=native_article_change.v1`, `source_revision` (strictly increasing positive signed 64-bit WordPress event number), `index_surface=wordpress_native_articles_v1`, `sync_mode=refresh`, one `post_ids` entry, either one sanitized published document or one `withdrawn_post_ids` entry, `write_posture=suggestion_only`, and `direct_wordpress_write=false`. The isolated index is updated only when the hash changes. Publish-to-private, draft, password, trash and deletion send an ID-only withdrawal and do not call an embedding model. Re-publication sends a fresh document. Set `incremental: true` on the verified reader only after both API and worker have upgraded. The index retains one high-water integer per changed post including withdrawals; do not reset the source counter or roll back an index independently. An idempotent retry uses the same key and version. Check the revision at admission, before each segment budget claim and at SQL commit. Already in-flight provider requests cannot be recalled. Cloud rejects stale/superseded changes; a late old refresh cannot resurrect a withdrawn article. Failed delivery remains durable for local retry, while a terminal paid refresh is not blindly repeated.

This lifecycle is separate from the existing generic site-knowledge sync buffer. Historical missing IDs in that buffer are not interpreted as native article withdrawals and are not purged by this feature. Media and frontend search remain outside this contract.

### WordPress native article list (explicit opt-in)

For the same signed search, set `input.search_surface=wordpress_native_articles_v1`,
`intent=site_search`, `result_granularity=document`, `filters={"post_types":["post"],"source_types":["post"],"status":["publish"]}`
and `max_results` 1–50 (default 5). Only the ID projection expands, not the managed three-pair rerank window. Unknown or conflicting surfaces fail before admission;
omitting the marker preserves ordinary search. Keep `write_posture=suggestion_only` and
`direct_wordpress_write=false`. Example successful `data` excerpt (synthetic):

```json
{
  "run_id": "run_mock", "status": "succeeded",
  "result": {
    "status": "ready", "search_surface": "wordpress_native_articles_v1",
    "intent": "site_search", "result_granularity": "document",
    "write_posture": "suggestion_only", "direct_wordpress_write": false,
    "results": [{"post_id": 7, "source_id": 7, "source_type": "post"}],
    "rerank": {"status": "skipped", "reason": "not_enough_candidates", "candidate_count": 1}
  }
}
```

Count distinct eligible posts **after** evidence filtering and **before** limiting the returned
list. This is not a chunk count or the number sent to the reranker. Exact matches precede
semantic matches. With zero candidates return `skipped/no_candidates`; otherwise an off
reranker returns `disabled`. The default ready-index path embeds the query once, without
text selection or reranking. A configured reranker without a server-frozen rerank quote
is off for native Posts, not a failed attempt. With ranking enabled, when neither group
needs ranking use `skipped/not_enough_candidates`.
Only a successful ranking of at least one group with no group failure returns `applied`
with `provider`. On rerank failure discard any partial ordering and return the original
pre-rerank sequence with `failed`, `fallback=vector_order` and `reason` of `timeout`, `busy`,
`invalid_response` or `provider_error`. No second provider, retry or synthetic abstention.
Retrieval errors and incompatible indexes fail the run; never interpret them as zero matches.

Development-only single-text VL pilot (off by default): use a dedicated test site and
isolated postgres_json index. API (`CloudServices.article_embedding_grant`) and worker
(`RuntimeService.article_embedding_grant`) need the same trusted `ArticleEmbeddingGrant`.
The host must verify the model probe, account revision, input cap and CNY price before
issuing it. This is operator attestation, not automatic probe verification or an HTTP field.
Only refresh approved published posts with matching ordered `post_ids`; the default empty
allowlist permits no refresh. Require public_site_content, result_only, zero retries and
explicit `allow_fallback=false`. Only native inline article search is eligible. No media,
generic retrieval or simultaneous text selection. Changed worker authorization fails closed.
Do not reuse a local-model index. Stop isolated callers before removing the grant.
A search-only development host may set `read_index` and `manifest` on the grant,
never through the request. The active index site must have the same nonempty account,
`article_source_site` equal to the original signed site and `digest` equal to the host
manifest. No refresh IDs are allowed. The original signed site owns the request, fees and
permissions. Only native SQL vector reads use the isolated index. The regular API resolves this
binding only after authentication for `wordpress_native_articles_v1` search. No change
to the original sync, generic search, Smart Ask or media paths. Set the development
`ServiceSetting` keyed by `reader_key(signed_site_id)` with kind `native_article_reader`,
status ready and the verified source site, isolated index, manifest, provider account
revision, probe and CNY input quote. A disabled or stale binding rejects the search,
not a fallback. No API credentials in settings. Keep the existing provider daily/monthly
limits. Remove the setting only for explicit rollback to the prior site path. An isolated
index snapshot does not inherit ongoing sync from the source site.
Optional managed development reader ranking: only after verifying the model and price,
add `rerank` with exactly `model` (`Qwen/Qwen3-Reranker-0.6B`), `revision`, positive
`price_input` (CNY/M input tokens) and `max_input_tokens=98304` to that reader setting.
Confirm the [supplier model context](https://www.siliconflow.cn/pricing) and
[rerank API](https://api-docs.siliconflow.cn/docs/api/rerank-post) before setting this
operator reserve: three single text pairs times the full 32,768-token window, including
template and repeated query. Limit each pair to 4096 UTF-8 bytes before dispatch. No
instruction, media, long-document splitting or retry. This is a conservative development
reservation, not a supplier invoice guarantee. If these conditions change, remove the opt-in. Omit the field for vector-only
search. Never accept this from WordPress. Freeze a separate quote, recheck the same account
and grant before dispatch and reserve daily/monthly spend separately. Send the query and
at most three previously sanitized public titles with matching excerpts (320 characters,
500 including title before masking); no article URLs, IDs or whole-document payloads.
Keep exact hits pinned. For short queries, check ordered spans in eligible titles and
individual indexed passages (4–16 Han characters with optional linking 的, or one
Latin/digit term and one Han term in either query order, up to 32 characters). Require
two characters per term and at most 96 intervening characters. Prefer titles, then
shorter body matches; preserve vector order on ties. Use the matching passage for
context even when another chunk of that post ranked higher. Mask before windowing.
If at least two semantic slots remain, at most one matching document outside the first
three can enter slot three, shifting the tail down one. Only rerank the semantic remainder
of the first three. Discard the insertion unless applied. At most one batch, 800 ms HTTP phase timeout (not an
end-to-end deadline), no retries. Failure preserves vector order with `failed` metadata.
Removing `rerank` restores vector-only search without reindexing. No generic sync change.

Only this grant may reuse a numeric vector window within one API process. Read published
rows on every request, load changed vectors in a batch and evict absent rows on the next
successful search. This assumes repository refresh replaces immutable chunks; never update
vector JSON in place. No query, result or permission caching. Cold loads are not free.

Require the original response fields before WP normalization. Use `data.run_id` for tracing;
never infer missing evidence from the request. WP must recheck local publication, password and
edit permissions and obtain titles and links locally. This is a Cloud contract, not evidence
that the Toolbox classifier or the live site has switched.

## Boundaries

- Results are always `suggestion_only`.
- Responses always include `direct_wordpress_write: false`.
- Site Knowledge is a writing-assistance evidence service. It helps writers
  find context, citations, gaps, duplicates, internal links, FAQ candidates,
  and refresh candidates; it must not produce ready-to-publish article content.
- Cloud may chunk, embed, store, search, rerank, and report status for public
  site knowledge.
- Public `post` and `page` sources may be indexed by default. Public approved
  comments may be indexed only when Cloud explicitly enables comment indexing.
- Public WordPress image attachments may be indexed only through the bounded
  `media_items` projection described below. Cloud stores derived retrieval
  text and an opaque local attachment identity; WordPress remains attachment,
  permission, deletion, and final-use truth.
- Cloud must not publish, update, delete, or otherwise mutate WordPress content.
- Cloud must not return article bodies, article titles, SEO copy,
  `article_write_plan` candidates, full article drafts, ready-to-publish
  content, or automatic publishing instructions from Site Knowledge.
- Cloud must not return provider keys, Cloud secrets, WordPress credentials,
  request headers, or full sensitive request payloads.
- Long `site-knowledge-sync` runs use the existing runtime worker path and
  `run_records`; no second queue, scheduler, or workflow engine is introduced.

Related Content and Internal Links expose additive, deterministic review
metadata without changing ranking order or authorizing a write. Both intents
declare `candidate_relevance` as `strong`, `review`, or `weak`. Internal Links
continues to expose source-passage anchor evidence, but Cloud does not declare
placement eligibility because it cannot validate the current editor structure
or detect edits made after search. WordPress owns current-state preflight,
placement eligibility, editor adoption, proposal approval, and final writes.

## Rebuildable Image-Attachment Projection

`site_knowledge_sync.v1` additively accepts a bounded `media_items` list. Each
eligible row requires:

- a positive local `attachment_id`;
- an `image/*` MIME type and current local URL;
- a local revision `media_fingerprint`;
- bounded local metadata (`title`, `alt`, `caption`, `description`);
- optional derived visual evidence (`visual_summary`, `alt_text_basis`,
  `visible_text`, and `subject_tags`).

Cloud deterministically joins those text fields into one retrieval document
with `source_type=media`, `post_type=attachment`, and the original attachment
ID as `source_id`. This is one rebuildable projection in the existing Site
Knowledge vector subsystem, not a second media library or vector database.
Raw image bytes are not persisted by this contract.

`site_knowledge_search.v1` accepts the additive
`intent=media_library_search`. Consumers must filter to
`source_types=["media"]`, `post_types=["attachment"]`, and document
granularity. A returned attachment ID is only a search candidate: the
WordPress caller must re-read the attachment, verify that it still exists, is
an image, and is authorized for the current operator before display or use.

Visual recognition is optional enrichment. If it is unavailable, callers may
index metadata-only text and must expose that degraded state rather than
claiming visual evidence. Attachment deletion, identity/revision change, or
consent withdrawal invalidates the projection and requires refresh or removal.

The media projection separates two revisions:

- `media_fingerprint` identifies the local image bytes/revision. A matching
  fingerprint allows the caller to reuse the existing bounded visual evidence
  instead of invoking a vision model again.
- `content_hash` covers the media fingerprint plus the current retrieval text,
  including WordPress metadata and visual evidence. A title, ALT, caption, or
  description change therefore rebuilds embeddings without requiring another
  visual-recognition call.

For `npcink-cloud/site-knowledge-sync` with both outer and input
`site_knowledge_sync.v1` contracts, a complete 64-character lowercase hex
`media_items[].media_fingerprint` is an opaque revision digest for data-guard
purposes. Embedded digit sequences do not require PII classification. This
recognition applies only to that exact structural field; secret checks still
apply, and the same digest in ordinary text, titles, ALT, or URLs remains
subject to PII checks. Other fingerprint formats keep the existing checks.
Cloud does not change the request's classification or storage mode.

A complete media-only `refresh` is incremental when `media_items` supplies
attachment IDs and `documents`/`comments` are empty or omitted. `post_ids` may
be omitted; if supplied and nonempty, it must exactly match those attachment
IDs to use this lane. Consumers need not add image IDs to `post_ids`.
Existing rows with the same `content_hash` remain in place, require no new
embedding, and are reported as `unchanged_documents`. Changed existing media
rows replace exact site/type/id SQL chunks only after normalization, embedding
and quota checks. The vector backend upserts the prepared source before
pruning obsolete tail chunk indices. That tail cleanup also covers vector-only
residue when the SQL root is absent. A failed upsert never initiates deletion. The existing unchanged-content shortcut remains unchanged.
This replacement is a correctness requirement, not merely an embedding
optimization. Same-number post/page roots, other media and other sites remain
untouched. `rebuild` retains its existing destructive behavior. All refresh replacements,
including mixed document/comment delivery and nonmatching nonempty `post_ids`,
follow the preserve-on-omission rule below. This does not create another cache,
queue, registry, or vector store, or make SQL presence a vector-cleanliness proof.

### Refresh safety and explicit withdrawal (2026-10-28 candidate)

`refresh` replaces only delivered, normalized and prepared sources. `post_ids`
selects delivery context and never implies that an omitted source was withdrawn.
Empty/partial/invalid collections, document or chunk quota skips, failed
embeddings and interruptions before a source upsert retain that source's old
SQL rows. Account plan capacity and site capacity are independent checks;
updating an existing source does not consume a new account document slot.
Completed full-manifest pruning, explicit delete and explicit rebuild retain
their separate semantics. Rebuild is still destructive, not an atomic refresh.

`site_knowledge_sync.v1` additively accepts these optional refresh-only lists:

- `withdrawn_post_ids`: at most 1,000 strict positive integer WordPress root IDs;
  applies the existing legacy post-index deletion scope, including associated
  comments (not an exact typed media selector).
- `withdrawn_comment_ids`: at most 1,000 strict positive integer comment IDs;
  deletes only that site's exact comment source, never a same-number post/media.

Booleans, strings, null, non-positive values and oversized lists are rejected;
duplicates are deduplicated. A source cannot be both delivered and withdrawn;
a withdrawn parent cannot contain delivered comments in the same request.
Validation completes before progress callbacks or index mutation. Explicit
withdrawals may succeed while unrelated replacements hit quota or fail; they
are intentional removals, not rollback-protected replacement attempts.

For external vectors, complete prepared source chunks are upserted first, then
only obsolete `chunk_index >= new_chunk_count` values at exact site/type/id are
removed. SQL source upsert replaces its chunks without pre-deleting its root.
There is no distributed SQL/vector transaction: partial external upserts,
prune failure or a crash between stores remain failed-run reconciliation risks.
Local fake-vector tests establish ordering and scope, not live Zilliz evidence.

For this semantic change migrate Addon/other signed producers **before Cloud**:
legitimate privacy/deletion withdrawals must use explicit delete or the new
markers. Older omission-only producers remain update-compatible but cannot
withdraw through omission. The Addon keeps legacy `post_ids` while adding
markers, allowing migration from the older Cloud cleanup behavior. No runtime
version check or new registry/queue is added. Candidate/merged/M4 evidence and
production rollout must be reported separately.

`site_knowledge_status.v1` additively accepts up to 20
`media_attachment_ids`. Its `media_evidence_items` response returns existing
projection evidence for those attachment IDs, including `media_fingerprint`,
`content_hash`, bounded visual evidence, and `last_indexed_at`. The response is
read-only and suggestion-only. Callers must require a matching current local
fingerprint before reuse, and WordPress remains responsible for review and any
final ALT write.

`site_knowledge_status.v1` may also receive a bounded `post_ids` list (up to
1000 public WordPress post/page IDs) for coverage comparison. When supplied,
the response exposes only the matching `coverage.indexed_post_ids` plus
`coverage.indexed_post_ids_requested`, the normalized number of IDs actually
compared, regardless of whether the optional `include_coverage` summary flag
is present. `include_coverage` controls the broader type/source coverage
summaries; it is not required for post-ID comparison. Consumers must require that count to match their bounded local
manifest before projecting absent IDs as `not_indexed`; a missing or mismatched
count is incomplete evidence, not proof that an article is absent from the
index. Cloud does not return article body content or become the WordPress
content manifest. WordPress remains responsible for resolving titles, URLs,
publication state, and presenting `indexed` versus `not_indexed` status to the
operator.

## Bounded typed deletion and storage presence

The additive `source_items` field on the existing v1 abilities identifies an
exact `(authenticated site, source_type, source_id)`. `text` is a legacy usage
bucket, never a source identity. No new ability, REST route, contract version,
WordPress write or Portal management surface is introduced.

For `site_knowledge_sync.v1`, selectors are allowed only with `sync_mode=delete`:

```json
{
  "contract_version": "site_knowledge_sync.v1",
  "sync_mode": "delete",
  "source_items": [{"source_type": "page", "source_id": 42}, {"source_type": "media", "source_id": 84}],
  "operation_source": "admin_selected_delete",
  "write_posture": "suggestion_only",
  "direct_wordpress_write": false
}
```

When present, `source_items` must be a list of 1–100 objects before
deduplication. Every object has exactly `source_type` and `source_id`; the ID
must be a strictly positive JSON integer (not bool, float or numeric string).
Delete supports `post`, `page`, `media`; status additionally supports read-only
`comment`. Duplicates collapse in first-input order; every distinct status
selector receives one result. Empty, malformed, unknown-type and over-limit
selectors fail with `SiteKnowledgeContractViolation`, never a whole-site
fallback. Input cannot override `site_id`, `customer_id` or `account_id`.
Typed delete rejects even empty `post_ids`, `documents`, `comments`,
`media_items` or `maintenance` fields. Selectors on refresh/rebuild/search are
rejected. Without `source_items`, all legacy selector/delete behavior remains.

All selectors and post/page identity conflicts are checked before any deletion.
Typed root removal uses exact site/type/ID in SQL and vector storage. A selected
post/page additionally removes only comments linked by that site's
`source_type=comment AND parent_post_id=root_id`: SQL documents and chunks
(including orphan chunks) supply deduplicated comment identities, and an exact
vector comment/parent filter also removes vector-only leftovers. A stored or
selected opposite post/page type at the same ID fails the whole batch closed
with `site_knowledge.source_identity_conflict`; comments lack a typed parent
and cannot safely be assigned between those article roots. Before any batch
deletion or progress side effect, preflight checks both relational storage and
the active vector backend for that opposite typed root, including stale or
vector-only residue left by a partial write. The vector check is an exact
authenticated-site/type/ID scalar query with strong consistency, limited to
one identity and no content retrieval; it is not approximate vector search.
A query error or malformed response fails closed with
`site_knowledge.zilliz_probe_failed`, with no batch deletions. This narrow
preflight does not add vector observations to relational `source_presence`
or promise exclusion of concurrent writers. Same-number media
is an independent identity and is preserved. Media delete never cascades to
its parent, sibling images, featured/embedded attachments or comments.

Both storage operations must finish before cleanup reports completed. These
stores do not form a distributed transaction: an exception can leave partial
vector cleanup or rolled-back SQL. A failure is not evidence of released
capacity or permission to automatically repeat an administrator confirmation.
Existing runtime replay semantics remain unchanged: after an older producer
rewrites a source, replaying the original delete key returns its old run. A
separately approved, stable compensation attempt needs a distinct key; replay
of that attempt keeps its own key and payload. This Cloud slice adds no
operation registry, retry engine or producer suppression.

For fresh relational readback, `site_knowledge_status.v1` accepts the same
selectors and adds this top-level result member only when requested:

```json
{
  "source_presence": {
    "status": "complete",
    "storage_scope": "relational_index",
    "observed_at": "2026-10-25T08:00:00Z",
    "requested_count": 1,
    "items": [{
      "source_type": "page",
      "source_id": 42,
      "document_present": false,
      "stored_chunk_count": 0,
      "public_document_present": false,
      "public_chunk_count": 0,
      "associated_comment_document_count": 0,
      "associated_comment_stored_chunk_count": 0
    }]
  }
}
```

`document_present` and `stored_chunk_count` include every stored status,
including stale documents/chunks and orphan chunks. The separate public fields
count only `post_status=publish` rows; they are index evidence, not a claim
about current WordPress permissions. Post/page items separately count linked
comment documents and chunks of all statuses; media/comment items return zero
for those associated fields. An absent root with linked comment residue is
therefore not fully removed. Responses contain identity/counts only, no body or
other-site records. `observed_at` is this SQL read's time, not a global revision
or a vector snapshot; relational status never claims to have queried vectors.
Backend deletion/retrieval evidence must be checked independently. Capacity
remains the separate existing usage projection and cannot prove a particular
source absent or restored.

This is the Cloud portion of text/image self-service reduction. Addon CAS
pending/exclusion/restore state, complete image production, dispatch suppression,
fresh-read consumption, bounded compensation ownership and the WordPress admin
UI remain follow-up work. PDF/video ingestion, OCR and ASR remain deferred.

## Bounded media identity reconciliation (2026-11-10 candidate)

Implementation merged in Cloud #1400 (`9f7fe0916499`) and Addon #347
(`a55ca329`). M4 accepted the clean Cloud master; the development site's hourly
callback removed 69 confirmed missing media, retaining both current media and
all non-media rows with unchanged hashes. The deletion run made zero provider
calls. Historical-writer confirmation remains pending: an administratively
failed old run is not executor completion evidence. Data cleanup does not prove
completed compensation, external-vector or production acceptance. See the
[cross-repository receipt](https://github.com/npcink/npcink-workflow-toolbox/blob/master/docs/maintenance-acceptance-2026-11-10.md#media-source-repair-and-historical-writer-limit).

The existing `site_knowledge_status.v1` accepts optional
`media_source_page: {"after_source_id": 0, "limit": 100}`. Both fields are
required strict JSON integers: cursor is in `[0, 2^63)`, limit in `[1, 100]`.
This selector is status-only and cannot accompany `source_items`, `post_ids`,
`media_attachment_ids`, or caller-supplied site/customer/account identities.
Authentication supplies the site scope; legacy status requests are unchanged.

The additive `media_source_page` response contains `status=complete`,
`storage_scope=relational_index`, UTC `observed_at`, echoed cursor/limit,
ascending distinct positive integer `source_ids`, boolean `has_more`, and
`next_after_source_id`. With another page, the next cursor equals this page's
last ID; otherwise it is zero to restart a subsequent scan. The SQL union
includes media document and chunk identities of every status, including orphan
chunks, and excludes every other site. It returns no image URL/body, reads no
external vectors and invokes no model. No database migration is required.

`complete` describes one bounded page, not a whole-index snapshot. Concurrent
changes may be found in the next pass. The page is derived Cloud index evidence,
never WordPress source truth or a deletion command. Addon must query its own
WordPress attachment rows for these exact IDs and retain any existing attachment;
DB errors, unsupported/malformed/stale pages or changed credentials cannot prove
absence or advance its cursor. Only confirmed local absence may enter the existing
typed media deletion/compensation lifecycle. Refresh omissions remain non-destructive.
The existing typed presence read confirms relational cleanup separately; external
vector deletion is not inferred from this pagination response.

Roll out Cloud before its Addon consumer. Older Cloud responses lack this field;
the consumer fails closed and exposes the reconciliation failure. Versions alone
do not establish that the matching implementation is installed. Local tests do
not establish M4 acceptance, historical cleanup or production deployment.

## Metering Boundary

`npcink-cloud/site-knowledge-sync` is server-classified index maintenance. It
must remain entitlement-, capacity-, concurrency-, and provider-cost-governed,
but it does not consume the customer's ordinary `ai_credits` allowance.

Cloud still records its run, embedding provider calls, tokens, provider cost,
indexed `vector_documents`, and indexed `vector_chunks` as usage evidence. All
of those events carry `metering_class=site_knowledge_index_maintenance`; they
must not create consume entries in `credit_ledger_entries`. The classification
comes only from the canonical managed ability name. Request payload fields
cannot select or override it.

`site-knowledge-search`, writing-context retrieval, writing-package generation,
article generation, and other user-initiated inference continue through their
ordinary AI-credit policy. Index maintenance therefore cannot become an
unmetered provider-cost bypass, and an exhausted AI-credit balance cannot block
the maintenance needed to keep an already-entitled Site Knowledge index fresh.

## Vector Backend

Retained historical targets may use the existing `stale` qualification while
keeping their SQL/vector content. The bounded development operator lane and
additive public-text delivery-length evidence are specified in
[Source Evidence v1](site-knowledge-source-evidence-v1.md). Upstream delivery
clipping is separate from Cloud normalization clipping; neither a missing
legacy counter nor `content_truncated=false` proves full WordPress-body coverage.

Site Knowledge now uses one Cloud-owned vector profile as its configuration
truth:

```text
profile_id: site-knowledge.zh.v1
provider: SiliconFlow
model: BAAI/bge-m3
dimensions: 1024
metric: COSINE
production_backend: Zilliz Cloud
local_test_backend: PostgreSQL JSON
```

The profile facts are server-defined and read-only in Admin. The Admin input is
limited to the SiliconFlow API key plus the Zilliz cluster HTTPS endpoint and
token. Saving the embedding key performs a live embedding probe before
activation. The probe must return a non-empty array containing exactly 1024
finite numeric values. A missing, empty, non-numeric, non-finite,
768-dimensional, or 1536-dimensional result fails closed and does not replace
the currently verified connection.

The local/test backend stores one Cloud-owned read model in PostgreSQL:

- `site_knowledge_documents`
- `site_knowledge_chunks`

Rows are isolated by `site_id`. Embeddings are stored as JSON for the MVP and
scored in Python with cosine similarity. This keeps the first version within
the existing FastAPI, PostgreSQL, Redis, SQLAlchemy, Alembic, and worker stack.

Production is fixed to Zilliz Cloud. Cloud Admin accepts only the cluster HTTPS
endpoint and token. The collection is fixed to `site_knowledge_zh_v1`, its
dimension is fixed to `1024`, its metric is fixed to `COSINE`, and no database
selector is exposed. The WordPress side only sends bounded `publish` public
content and executes the managed Cloud abilities.

The accepted public endpoint families cover Zilliz Cloud international
real-time endpoints under `*.zillizcloud.com`, mainland China Dedicated
real-time endpoints under `*.vectordb.zilliz.com.cn`, and mainland China
Free/Serverless endpoints matching `*.serverless.*.cloud.zilliz.com.cn`.
Console, control-plane, arbitrary HTTPS, path-bearing, and query-bearing URLs
are rejected before connection.

Saving the Zilliz endpoint and token constructs the production backend before
persisting the new secret. A missing fixed collection is created with the
canonical schema and index. An existing collection is validated for required
fields, 1024 dimensions, and COSINE metric. An incompatible collection fails
closed and is not modified. A failed connection or schema probe does not
replace the currently verified vector-store connection.

`GET /internal/admin/v1/site-knowledge-vector-profile` returns the fixed
profile, masked provider readiness, active backend, and Admin-owned vector-store
readiness. `PUT /internal/admin/v1/site-knowledge-vector-profile`
accepts only an optional `credential` field and performs save-and-verify. It
does not accept caller-supplied provider, model, dimensions, metric, backend,
collection, reranker, or embedding-space fields.

`PUT /internal/admin/v1/site-knowledge-vector-profile/vector-store`
accepts only optional `endpoint` and `token` fields so an already saved token
can be reverified. It does not accept collection, database, dimensions, metric,
backend, or migration fields. Both secrets remain encrypted and are represented
only as configured/readiness state in responses and audit evidence.

The profile response also exposes an Admin-only validation projection with
three distinct evidence levels:

- `connection`: live embedding and Zilliz probes passed;
- `index`: Cloud-owned chunks were copied to the fixed Zilliz collection and a
  same-vector round trip returned an indexed chunk;
- `retrieval`: a normal metered Site Knowledge search completed against
  `zilliz_cloud` after the most recent rebuild.

Connection success must not be presented as proof that content is searchable.
When a verified vector store is first attached while PostgreSQL contains
Cloud-owned chunks, or a supplied embedding credential changes, the index state
becomes `reindex_required`. Other states are `awaiting_site_sync`, `empty`,
`rebuilding`, `ready`, and `failed`. Search evidence remains `pending`, `passed`, `no_hit`, or
`failed`.

`POST /internal/admin/v1/site-knowledge-vector-profile/index-rebuilds`
accepts only the fixed confirmation literal
`rebuild_site_knowledge_index`. Provider, model, dimensions, metric,
collection, backend, site identifiers, and metering class are server-owned and
cannot be supplied by the caller. Compatible stored chunks are copied directly
in bounded batches. If Cloud detects an older embedding space, the operation
instead enters `awaiting_site_sync`; `site_knowledge_status.v1` projects a
server-generated `maintenance` request for that authenticated site. The
request contains only `full_sync`, an opaque request id, the fixed target
embedding space, and bounded progress fields.

The Cloud Addon consumes that projection only while local Site Knowledge
delivery consent remains enabled. It enumerates public posts/pages, persists a
bounded delivery cursor, submits one `site_knowledge_sync.v1` batch, waits for
the existing Cloud run to succeed, and only then submits the next batch. The
first batch uses `rebuild`; later batches use `refresh`. Each batch carries the
server-generated request id and position. Cloud rejects forged request ids,
out-of-order modes, and inconsistent final markers. The last successful batch
publishes that site's fixed-space chunks to Zilliz and closes the lifecycle
when no old spaces remain.

This automation does not add a Cloud-to-WordPress write path, a second queue,
or a second scheduler. WordPress remains the public content source; WP-Cron is
only local delivery durability; Cloud remains index lifecycle truth. Index
maintenance continues to call the embedding provider and record provider cost
without consuming ordinary AI credits. The admin action remains an explicit
retry/expedite surface, not a required site-admin task.

The verified profile connection is stored as a DB-managed Provider Connection
so the existing provider adapter, encrypted secret storage, runtime projection,
and audit evidence continue to be reused. Generic Provider Connection writes
cannot create or preserve the profile probe marker. Ability-model binding is
read-only for Site Knowledge and cannot override this profile.

The following remain environment-controlled runtime guardrails, because they
bound workload shape rather than identify a provider secret:

- `NPCINK_CLOUD_SITE_KNOWLEDGE_COMMENTS_ENABLED`: default `false`; when true,
  Cloud may index approved public comments supplied by WordPress.
- `NPCINK_CLOUD_SITE_KNOWLEDGE_MAX_SYNC_DOCUMENTS_PER_RUN`: default `500`.
  Limits how many public documents or comments one sync run may index.
- `NPCINK_CLOUD_SITE_KNOWLEDGE_MAX_SYNC_CHUNKS_PER_RUN`: default `5000`.
  Limits how many chunks one sync run may embed and write.
- `NPCINK_CLOUD_SITE_KNOWLEDGE_MAX_INDEXED_DOCUMENTS_PER_SITE`: default
  `10000`. Protects per-site storage and provider cost for very large sites.
- `NPCINK_CLOUD_SITE_KNOWLEDGE_MAX_INDEXED_CHUNKS_PER_SITE`: default
  `200000`. This is the main vector storage guardrail.
- `NPCINK_CLOUD_SITE_KNOWLEDGE_QUOTA_WARNING_RATIO`: default `0.85`.
  Status returns `near_limit` once document or chunk utilization reaches this
  ratio.
- Reranking defaults to disabled. The managed SiliconFlow `rerank_provider` slot is not a
  dispatch permit: no network transport or operator tariff is enabled. Missing authorization
  preserves vector order. No environment key, fallback provider, or index rebuild is needed.
- `NPCINK_CLOUD_SITE_KNOWLEDGE_ZILLIZ_TIMEOUT_SECONDS`: default `10`

The runtime may project the verified DB profile connection onto legacy
in-process settings fields while the Site Knowledge adapters are being
simplified. That bridge is an implementation detail, not a second model choice
or supported env credential surface.

The Zilliz adapter is intentionally behind a small backend interface. A later
DashVector migration should add a new backend implementation and preserve the
same runtime contracts, response shape, and WordPress write boundary.

The deterministic embedding provider exists for local tests only. Production
Site Knowledge uses the verified fixed profile and must not silently select an
unverified Provider Connection. Embedding endpoint credentials remain
Cloud-managed encrypted secrets and are not accepted from or returned to
WordPress.

Managed embedding provider calls are runtime-governed provider calls. When
Site Knowledge uses SiliconFlow or another Cloud-managed
embedding adapter, Cloud records provider-call telemetry and usage meter events
on the owning runtime run with `ability_family=knowledge` and
`execution_kind=knowledge` or `embedding` as appropriate. This keeps vector
capability quota, cost, and audit behavior aligned with text, image, and search
runtime profiles instead of creating a separate vector billing path.

## Large Site Quotas

Sites with tens or hundreds of thousands of public posts can be indexed over
time, but they must not be pushed through one request or one worker run.

Cloud enforces two layers:

- per-run caps: stop one `site-knowledge-sync` run from embedding too much at
  once;
- per-site caps: stop one connected site from consuming unbounded vector
  storage and provider quota.

When a sync hits a limit, Cloud returns `status=completed` with
`progress.stage=limited`, `sync.skipped_documents`, and
`sync.skipped_due_to_quota`. The response also includes a `quota` object with
the active limits and utilization. Skipped content remains WordPress-owned and
can be indexed by later batches after quota or plan policy changes.

`site-knowledge-status` includes `coverage.quota`:

```json
{
  "status": "ok|near_limit|limited|empty",
  "indexed_documents": 10000,
  "indexed_chunks": 180000,
  "max_indexed_documents_per_site": 10000,
  "max_indexed_chunks_per_site": 200000,
  "max_sync_documents_per_run": 500,
  "max_sync_chunks_per_run": 5000,
  "document_utilization": 1.0,
  "chunk_utilization": 0.9,
  "skipped_due_to_quota": 0
}
```

Toolbox should continue to expose simple start/refresh/status actions. It may
display this quota detail, but it must not store vector provider credentials or
become the quota control plane.

## Source Types

Post and page content is supplied through `documents`. Comments are supplied
through `comments` and are ignored unless
`NPCINK_CLOUD_SITE_KNOWLEDGE_COMMENTS_ENABLED=true`.

Comment input must be bounded public data:

- `comment_id`
- `post_id`
- `comment_status`: `approved`, `approve`, or `1`
- `created_gmt`
- `url`
- `content_excerpt`
- `content_hash`

Cloud must not accept or store comment author email, IP address, user agent,
payment/contact identifiers, or WordPress credentials for Site Knowledge.

Stored chunks include:

- `source_type`: `post`, `page`, or `comment`
- `source_id`: post/page ID or comment ID
- `parent_post_id`: parent post ID for comments

Search defaults to `source_types=["post","page"]`. Callers must explicitly pass
`filters.source_types=["comment"]` or include `comment` in the list when a
workflow should use comments, such as FAQ or user-feedback analysis.

## Search Result Granularity

`site_knowledge_search.v1` accepts the optional additive input
`result_granularity`:

- `chunk` is the default for intents other than `related_content` and preserves
  ranked chunk results;
- `document` returns each public source document once after evidence filtering
  and reranking, then applies `max_results`.

`related_content` always returns document-level results, even when a caller
omits the field or requests `chunk`. A related-article surface recommends
articles rather than repeated chunks from the same article. When
`current_post_id` is present, Cloud excludes that document in both the vector
backend and PostgreSQL fallback paths.

Document results keep the best-ranked chunk as the primary evidence and add a
bounded `matched_chunks` list containing only `source_type`, `source_id`,
`chunk_index`, and `score`. They do not duplicate chunk text. The response also
returns `result_granularity` and `result_grouping` metadata, including
`duplicate_chunks_collapsed`, so consumers can verify that grouping occurred.

Cloud owns this grouping because it owns Site Knowledge search quality and
ranking. Toolbox and other consumers may request a granularity, but they must
not implement independent semantic dedupe or relevance scoring. Existing
callers that omit the field continue to receive chunk-level results.

The PostgreSQL JSON fallback is bounded to the newest `5000` indexed chunks.
Its `result_grouping` metadata includes `candidate_window_limit=5000` and sets
`candidate_window_limited=true` when the candidate window reaches that bound.
That flag is a retrieval warning, not evidence that older content has no match.
Production Zilliz retrieval remains responsible for scalable candidate search.

Search also verifies that indexed chunks and the current query use the same
embedding space, identified as `provider_id:model_id`. Embeddings produced by
different models are different vector spaces and must not be compared, even
when their dimensions happen to match. Different providers may also apply
different pooling or normalization for the same advertised model ID, so a
matching model name alone is not sufficient. When the index contains another
embedding space, search fails closed with
`status=not_ready`, an empty `results` list, and additive
`retrieval_readiness.status=embedding_space_mismatch` diagnostics. The operator
action is to rebuild the Cloud-owned index with the current embedding space;
Cloud must not return low-confidence candidates from incompatible vectors.

## Product Workflows

`site-knowledge-search` remains one runtime ability. Product workflows are
selected through `input.intent`; Cloud does not register additional abilities or
write WordPress content.

Supported first workflows:

- `site_search`: site content Copilot. Results include `answer_source`,
  `copilot_action`, and `response_mode` so an assistant can answer with
  source-grounded site references.
- `faq_candidates`: FAQ candidate mining from public content and explicitly
  requested approved comments. Results include `faq_candidate`,
  `suggested_action`, and `faq_mode=wordpress_local_only`.
- `related_content`: topic cluster planning. Results include
  `cluster_candidate`, `cluster_role`, `planning_action`, and
  `planning_mode=wordpress_local_only`. Cloud ranks vector retrieval and any
  optional provider reranking with bounded local evidence: shared title terms
  add at most `0.04`, and synced category/tag overlap adds at most `0.04`.
  The additive `related_content_ranking` object reports the semantic score
  source, component bonuses, and final ranking score. Provider-rerank and
  vector scores are not compared across their score-source groups, and exact
  query matches remain a separate higher-priority group. These fields explain
  the strategy; synthetic fixtures and passing tests do not prove real-world
  recommendation quality.
- `content_gap_analysis`: content coverage review. Results include
  `gap_signal`, `suggested_action`, and `planning_mode=wordpress_local_only`
  so editors can decide whether to expand existing content or create new
  coverage.
- `duplicate_check`: publish preflight conflict review. Results include
  `duplicate_check` with risk, signals, and local review guidance before a
  draft is created or published.
- `writing_context`: writer context enrichment. Results include
  `context_role`, `citation`, and `usage_guidance` so the local writing surface
  can show site-owned context before the writer drafts.
- `writing_support_plan`: writer preparation support. Results include
  `writing_support`, `pre_draft_tasks`, `evidence_source`,
  `planning_mode=wordpress_local_only`, and `blocked_outputs` so editors can
  move faster on source review, coverage decisions, internal links, and media
  follow-up without Cloud producing article titles, article bodies, SEO copy,
  `article_write_plan` candidates, full drafts, ready-to-publish content, or
  automatic publishing instructions.
- `internal_links`: editor link recommendation. WordPress may send up to 24
  visible-editor `source_passages`, with at most 1,200 characters per passage
  and 12,000 characters total. Other intents reject this field. The existing
  `result_only` storage posture leaves durable runtime input empty, and Cloud
  does not echo those passages.
  When a vector candidate and a source passage share a specific exact phrase,
  the result adds `anchor_or_context` plus bounded `anchor_evidence`; generic
  phrases and the complete target title are rejected. Recognized URL, fenced/inline
  code, pre/code/script/style block, CSS rule/comment and shortcode spans are
  blanked before exact matching, preserving passage indices. This conservative
  text guard is not a complete Markdown/HTML parser. Re-enrichment clears stale
  anchor hints before recomputing them; WordPress editor range checks remain
  mandatory. Results continue to
  include `anchor_text_candidates`, `link_target`, `suggested_action`, and
  `insert_mode=wordpress_local_only`.
  Cloud ranks this intent with vector retrieval, optional provider reranking,
  and then bounded local evidence: shared query terms add at most `0.05`,
  synced category/tag overlap adds at most `0.04`, and exact anchor evidence
  adds at most `0.06`. The additive `internal_link_ranking` object reports the
  score source, component bonuses, and final ranking score. Provider-rerank and
  vector scores are not compared across their score-source groups, and exact
  query matches remain a separate higher-priority group. Other intents keep
  their existing ranking behavior.
  These fields explain the active ranking strategy; they are not a claim that
  recommendation quality has improved. That conclusion requires a separately
  labeled, complete human gold set. WordPress must independently match the
  returned phrase against current visible editor state before enabling Apply.
- `refresh_suggestions`: stale/overlapping content review. Results include
  `refresh_action`, `refresh_signals`, `suggested_action`, and
  `update_mode=wordpress_local_only`. The same results include
  `duplicate_check` so generation flows can warn before drafting when a similar
  article already exists.

All workflow metadata is advisory. WordPress still owns insertion, edits,
publishing, and final user confirmation.

## WordPress AI Generation Reference

Historical only: the [native text retirement](wordpress-ai-standard-text-connector-contract-v1.md#retirement-record)
removes this optional style-context path. Do not send these modes on current
source. Public-content delivery and required `site_factual_evidence` for
explicitly registered factual tasks remain supported.

The existing `npcink-cloud/wp-ai-connector` runtime may optionally use Site
Knowledge as hidden context for title and summary tasks. The local Cloud Addon
owns this product eligibility and must explicitly send the task-bound mode:

```json
{
  "site_knowledge_reference": {
    "enabled": true,
    "mode": "site_title_style"
  }
}
```

The currently enabled task-to-mode mapping is:

- `title_generation` -> `site_title_style`
- `content_summary` -> `site_summary_style`

Cloud retains bounded compatibility validation and assembly policies for older
excerpt, meta-description, and classification modes, but the current Addon does
not send those modes. Compatibility support is not a quality claim and must not
be treated as product enablement or inferred from generic task metadata.

This is an additive runtime hint inside the existing scene request, not a new
ability, workflow, prompt registry, or Cloud-side preference truth. Cloud uses
the current scene prompt as a bounded `writing_context` query, then assembles an
internal `generation_context.v1` pack. The pack is provider-input detail only;
it is not accepted from callers and is not returned to WordPress AI users.

The internal task policies are deliberately bounded:

| Task | Minimum score | Source posts | References | Context characters |
| --- | ---: | ---: | ---: | ---: |
| title | 0.35 | 6 | 1 aggregate profile | 400 |
| summary | 0.35 | 5 | 1 aggregate profile | 400 |

Results are relevance-filtered, deduplicated by post, and checked for a strong
content-fingerprint overlap with the current scene before projection. Title
generation derives its aggregate profile from related historical titles;
summary generation currently derives its aggregate profile from the stored
excerpts of related public posts. Both profiles contain only qualitative
short/medium/long preference, sentence shape, and qualitative question-mark and
colon usage. Exact sample counts, lengths, rates, historical text, source
chunks, scores, URLs, and evidence details are not placed in provider input or
the WordPress AI result.

The provider instruction treats the profile only as a soft style preference.
It must not introduce facts absent from the current scene input. Summary
reference remains a controlled opt-in trial: limited local paired evaluation
supported enabling it, but that evidence is not a general quality guarantee.
Any additional task must have task-appropriate source evidence and pass a new
paired quality gate before the local Addon enables it. Missing, insufficient,
filtered, or unavailable Site Knowledge silently falls back to ordinary
generation. Bounded provider metadata
records only the context contract, status, reason, mode, reference count, and
character count for runtime quality diagnosis; it does not contain source text,
scores, URLs, or taxonomy details. The WordPress AI result remains the task's
ordinary reviewable result with `suggestion_only` posture and no WordPress write
authority.

The local Cloud Addon owns the enable/disable preference and transmits it on
each eligible request. Cloud does not persist or expose a second setting for
this preference.

## Agent Handoff

`site-knowledge-search` now returns an additive `agent_handoff` object. This is
the first bounded Agentic handoff shape for:

```text
site_knowledge -> suggestion_only -> local proposal
```

The handoff's static identity and boundary fields come from the Cloud read-only
Agent/Workflow metadata projection. Runtime evidence and proposal inputs remain
in the existing runtime result.

The handoff is not a new Cloud Agent platform, writable registry, route,
workflow truth, or WordPress write authority. It is a structured local handoff
hint embedded in the existing runtime result.

For proposal-capable intents, such as `content_gap_analysis`, `internal_links`,
`refresh_suggestions`, `faq_candidates`, `related_content`, `duplicate_check`,
and `writing_support_plan`, the handoff uses:

```json
{
  "agent_id": "site_knowledge_suggestion_agent",
  "agent_version": "site_knowledge_agent.v1",
  "handoff_type": "proposal_input",
  "handoff_owner": "wordpress_local",
  "requires_local_approval": true,
  "write_posture": "suggestion_only",
  "direct_wordpress_write": false,
  "proposal_input": {
    "source": "site_knowledge",
    "workflow": "content_gap_analysis",
    "cloud_output": "gap_evidence",
    "local_next_action": "review_content_gap_before_local_plan",
    "evidence_refs": []
  }
}
```

For read/display intents such as `site_search` and `writing_context`, the
handoff remains `suggestion_only` and `proposal_input` is empty.

`evidence_refs` intentionally carries compact source references, not full chunks
or raw provider payloads. Local Core may use it to construct or prefill a local
proposal, but final approval, preflight, audit, and WordPress writes remain
local.

## Evidence Gate

Search callers may pass an optional `evidence_policy` object:

```json
{
  "evidence_policy": {
    "min_score": 0.25,
    "required_sources": 1,
    "no_hit_policy": "abstain"
  }
}
```

Cloud applies the policy before returning results. Results below `min_score` do
not count as grounding evidence. The response includes:

```json
{
  "evidence_gate": {
    "status": "passed|insufficient_evidence",
    "min_score": 0.25,
    "required_sources": 1,
    "source_count": 1,
    "no_hit_policy": "abstain",
    "allows_site_grounded_assertion": true,
    "guidance": "Use returned site sources as grounding evidence."
  }
}
```

Default policy is `min_score=0.25`, `required_sources=1`, and
`no_hit_policy=abstain`. If the gate returns `insufficient_evidence`, AI
callers must not invent site-specific facts. They should abstain, ask for more
source material, return an empty grounded answer, or use general knowledge only
when the caller explicitly allowed a non-site-grounded fallback.

## Coverage Semantics

`post_type_coverage` and `source_type_coverage` are nullable ratios. Cloud
returns a ratio only when the WordPress connector supplies an authoritative
whole-site denominator; otherwise the value is `null`. The response always
includes `post_type_counts`, `source_type_counts`, and
`coverage_basis=cloud_index_counts_without_whole_site_denominator`, so an
indexed count is never presented as complete site coverage. `has_stale_content`
is `true` only when a comparable source `modified_gmt` is newer than the index;
it is `null` when no comparable source timestamp exists, and the response also
exposes both stale and comparable document counts.

## Anti-Hallucination Roadmap

The current implementation follows
[`site-knowledge-anti-hallucination-roadmap-v1.md`](site-knowledge-anti-hallucination-roadmap-v1.md):
first establish a real vector evidence loop, then add lightweight ontology read
models such as topic clusters, entities, FAQ candidates, content relationships,
and category/tag mappings. Heavy graph infrastructure and new orchestration
systems remain deferred.

## Real-Chain Smoke

Use the local real-chain smoke after the fixed embedding profile has passed its
Admin probe and the deployment-managed Zilliz connection is ready:

```bash
pnpm run smoke:site-knowledge
```

The smoke validates the running dev `api` and `worker` containers with the
current Cloud env:

- `zilliz_cloud` vector backend
- `BAAI/bge-m3` embeddings through the configured Cloud embedding provider
- queued `site-knowledge-sync` processed by the runtime worker
- inline `site-knowledge-search` with `evidence_gate.status=passed`
- inline `site-knowledge-status` reporting indexed chunks
- `suggestion_only` and `direct_wordpress_write=false`

Smoke evidence is written under `.tmp/site-knowledge-real-chain-smoke/` and must
not be committed. Evidence contains only redacted configuration and pass/fail
counts; it must not include provider keys, Cloud secrets, raw embeddings, query
text, or chunk text.

## Recommendation abstention version

The recommendation intents now report their independently versioned v2 policy
in `result_grouping.ranking_version`; search transport remains
`site_knowledge_search.v1`. See [reading-task abstention v2](site-knowledge-reading-task-abstention-v2.md)
for the successful-empty contract, evidence counters and unchanged v1 control.
Other search intents retain their existing policy and response shape.

## Local multimodal development profile (2026-10-29)

The M4-only Qwen3-VL-Embedding-8B Q4 profile uses 4096D text and image embeddings
in one space. Media sync accepts optional `media_items[].source_artifact_id`,
reusing the existing site-scoped artifact ownership, expiry and byte checks.
The background runtime projection forwards its already validated artifact ID.
Otherwise only bounded public HTTPS image fetches are accepted; private URLs
are not a fallback. The loader supports JPEG/PNG/WebP, at most 8 MiB/16M pixels,
and derives a metadata-free 768px JPEG. Image bytes/base64 never enter knowledge
SQL chunks or search results. A visual embedding is not a generated caption.

Native Ollama requests use `/api/embed` with non-truncating text input or an image
input object. Responses must have exactly 4096 finite, nonzero components. An
unavailable/invalid image or vector leaves the previous source index intact.
Incremental media refresh skips unchanged content only when that source already
has a pixel embedding in the current local space. A metadata-only legacy vector
must be upgraded through normal image loading even when its content hash matches.
The additive Admin vector-profile `runtime` object reports actual environment,
provider/model, dimensions, backend and index-space status without changing
the production profile or existing credential/rebuild contracts. See the
[local operations procedure](m4-preview-development-v1.md#unified-local-multimodal-embedding-2026-10-29).


## Dispatch receipt recovery (2026-11-16 candidate)

`GET /v1/runs/by-idempotency/{key}` is a signed `runtime:read` lookup of an
existing durable run under the authenticated site. Keys use the runtime identifier
alphabet (`A-Za-z0-9._:-`, 1–128 characters). It returns the existing run-detail
projection used by `GET /v1/runs/{run_id}`, without input or generated result bodies.
It does not execute, replay, enqueue, extend retention, resolve routing, mutate the
run, or spend Provider credits. No schema migration or new truth store is added.
A missing/other-site key returns `404 runtime.run_not_found` with no foreign run ID.
Absence is not evidence that a delayed sender cannot still execute.

Addon can recover a lost local receipt only after reading the located run and
validating the existing exact Site Knowledge writer identity and normal executor
terminal evidence. Running, unknown, auto-failed and mismatched records keep local
suppression and the original payload. Cloud owns execution evidence; WordPress
retains source consent/intents and all final WordPress writes. Deploy Cloud before
the matching Addon; older Cloud leaves an unresolved owner protected rather than
falling back to a new execution. Versions remain documentation recommendations,
not runtime hard rejection. Local/M4 candidate evidence is not production proof.

Changes at this seam also owe the [cross-system receipt and interruption evidence](historical-issue-closure-and-release-evidence-standard-v1.md#15-cross-system-receipts-and-interrupted-callers).
An incident recovered by hand or improved diagnostics does not close recurrence;
the caller must demonstrate durable receipt recovery and subsequent safe progress,
with unresolved delayed-sender windows stated explicitly.

## M4 开发期向量运行边界（2026-12-18）

Site Knowledge 在 M4 开发环境继续使用本地 Ollama 向量模型，不与未来线上 SiliconFlow/Qwen 向量空间混用。当前唯一开发候选为 `npcink-qwen3-vl-embedding:8b-q4_k_m-mmproj-q8`；生产候选 `Qwen/Qwen3-VL-Embedding-8B` 仅作待评估目标，尚未创建连接或产生费用。

切换向量供应商时必须先确认维度、距离度量、批处理和重建策略，并以新索引命名空间隔离；不得在旧索引上静默混入另一模型。重排序模型目前不参与默认链路，待有明确质量收益和预算证据后再单独引入。

### Native media pixels — signed development candidate

`native_media.execute_media` is for an already admitted, authenticated single
run on the source site. No automatic Addon listener, grant provisioning,
production activation, auto-enrolment or migration is included. Do not pass a
WP-supplied policy to it. Do not re-send previous pilot images to populate it.
The host owns run admission, entitlement, completion, cancellation and keeping
raw inputs out of persistence. One sync or query per run, no fallback or retry.
Only test/development `postgres_json` is eligible. No new table or credential.

* A separate active same-account Site at `media_index_id(source_site_id)` has
  exactly `media_source_site` in metadata. Its ready enabled ServiceSetting
  `native_media_pixels.v1` uses that ID. A trusted host freezes a fresh unique
  `generation` on each grant or regrant, `probe=vl8b-pixels-4096.v1`, shared
  `account_revision`, price `revision`, `image_price` and `query_price` in CNY
  per million input tokens, and `items` mapping up to 100 canonical decimal
  attachment IDs to SHA-256 of approved JPEG bytes. Not an article grant.
  The run policy binds the full grant digest and exact input via `media_policy`;
  use attachment ID zero for UTF-8 query digests. No automatic regrant.
* WP must confirm current attachment and parent, file version and sharing
  permission before delivery. Only a JPEG derivative (≤768px, ≤1 MiB) reaches
  Cloud, re-encoded without metadata. No source URL, title, ALT or original.
  An unchanged indexed fingerprint skips dispatch. The trusted withdrawal
  caller uses the previous digest, not a replacement's digest. Manual removal changes the policy hash without rotating the generation.
  Host removal rotates it; a stale host must refresh and collect a new snapshot.
  Disabling host sync preserves unchanged attachment billing epochs. Old generations cannot remove regranted bytes. Recheck under
  the index lock before publishing; never hold that lock over provider HTTP.
* Only 4096D finite, nonzero single vectors are eligible. Require explicit
  image usage and total = prompt + image, with zero output. No guessing missing
  usage. The shared day/month budget reserves the full 32768-token ceiling.
  Trustworthy usage on invalid vectors still settles, without indexing.
* The current bounded SQL cosine scan returns up to ten candidate IDs, not
  evidence of a match or authorization. The signed result binds IDs to the thumbnail SHA-256 and source site. WP must check
  current object/parent visibility and file revision again before showing results.
  No text reranking. By default use unadjusted cosine similarity. The development
  grant may pin `query_center_v1` with `space` (VL_SPACE_ID), `prefix` (exact
  current query instruction) and `mean` (4096 coordinates, norm strictly between
  zero and one). Compute it offline as the mean of unit query embeddings of six
  fixed synthetic descriptions, never user queries. It is not a request field.
  Reject a malformed profile before dispatch. Subtract the mean from the one
  query vector, not the image vectors. Select ten by adjusted dot product while
  retaining both raw leaders, in adjusted order. Missing profile restores the
  original ranking without reindexing. Keep the existing
  local pixel and native article contracts unchanged. Offline evidence:
  `tests/domain/test_native_media.py` and `tests/api/test_native_media_runtime.py`;
  PostgreSQL concurrency, real provider and live WP remain separate gates.

Signed `POST /v1/runtime/execute` reuses `site_knowledge_sync.v1` (index or
withdraw) and `site_knowledge_search.v1` (search). Require inline, internal,
result_only, explicit retry_max=0, allow_fallback=false and an idempotency key.
Input: `media_surface=wordpress_native_media_v1`, `action`, suggestion_only
write_posture and direct_wordpress_write=false. Search adds only `query`;
withdraw adds `generation` (1-64 ASCII alphanumerics, `_` or `-`) and `items`
(mapping 1-100 canonical IDs to old JPEG digests) in one locked transaction.
Index adds `attachment_id`, `sha256` and a
site-owned unexpired JPEG `source_artifact_id`. No arbitrary URL or raw media.
The WP transport excludes password-protected attachments and parents, including
unlocked sessions. A media grant is not evidence that a draft is public.

### Development host inventory exception (not a WordPress runtime capability)

For a separately authorized local site only, `host_sync_v1` on the existing
media setting binds a verified connector scope digest. A trusted host invokes
`python -B -m app.domain.site_knowledge.media_host` over the management channel
with one bounded JSON snapshot (`site`, `scope`, current `generation`, `items`:
canonical attachment ID → derivative SHA-256). No HTTP admission, user content,
URLs, credentials, original file digests, new job system or automatic permission
for existing manual grants. This is the only host regrant exception above.
A changed snapshot rotates the grant and removes stale documents under the same
lock. A lost response can refresh the preceding generation only, not change
items. Empty snapshots are allowed for this opted-in host, not for withdrawal
requests. Recheck WP scope and file before upload. Missing IDs use stable
per-version operations across unrelated changes; runs already attempted without
an index require inspection. Existing signed upload and sync still enforce
capacity, model route, spend and receipt checks. Disable the host step and remove
`host_sync_v1` to stop enrollment; withdrawal is separate. No production use.

## 2026-12-21：开发环境连接保存与验证分离

旧 `/admin/vector-settings` 的“保存配置”先写独立 SiliconFlow 槽，验证 BGE-M3，再验证并可能初始化 1024 维集合。`execute_probe` 不允许没有人民币结算路径的旧嵌入探测，返回 `provider.budget_configuration_missing`，**不是账户余额结论**。不要复制 AI 资源的密钥、绕开预算、为此开通 BGE 或清理既有集合。文章搜索的 SiliconFlow 密钥、预算、能力报价和验证仍归 `/admin/ai-resources` 及既有运行时。

开发/测试使用 `postgres_json` 且两个旧固定槽均不存在时，GET 返回可选 `article_draft`（仅 Endpoint 和 Token 存在性）。沿用目录管理权限、幂等请求、加密存储和审计，PUT `site-knowledge-vector-profile/vector-store` 显式指定 `mode=article_draft`。只在已有加密服务设置 `ServiceSetting` 保存停用草稿 `native_articles_zilliz_draft`，不创建供应商连接，也不改变运行时选择，变更 Endpoint 必须提供新 Token。没有此模式的旧客户端仍走原验证接口，不得把旧版页面用于文章试点。生产和已有固定配置不迁移。

**保存不是启用**：不会触发供应商、建集合、迁移向量或改变检索。草稿不是 reader 的凭据来源。下一步需确认隔离集群和集合授权，再以明确选中的连接只读核验 4096 维 COSINE，与 `existing_only` 约束一致；未核验前不导入，不把保存回执当作可用证据。测试：`tests/api/test_article_zilliz_draft.py`、`frontend/tests/e2e/admin-vector-settings.spec.ts`。
