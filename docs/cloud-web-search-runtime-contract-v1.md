# Cloud Web Search Runtime Contract v1

Status: MVP.

Cloud-managed Web Search is a hosted runtime evidence service. It lets the
WordPress side request external web results through the existing signed runtime
surface without sending customer provider keys to Cloud and without allowing
Cloud to write WordPress content.

## Runtime Ability

Cloud accepts these static managed ability names:

- `npcink-cloud/web-search`

The matching contract version is:

- `web_search.v1`

When Toolbox or the Cloud Addon omits generic runtime routing fields, Cloud
normalizes this managed request to:

- `profile_id`: `web-search.managed`
- `execution_kind`: `web_search`
- `ability_family`: `knowledge`
- `data_classification`: `public`

This is a static runtime ingress compatibility path, not a Cloud ability
registry.

Admin and Portal display metadata for the matching preflight workflow is sourced
from the Cloud read-only Agent/Workflow metadata projection as
`external_web_evidence_preflight`. That metadata is UI/detail projection only; it
does not change runtime routing or create a Cloud workflow truth.

## Boundaries

- Results are always `suggestion_only`.
- Responses always include `direct_wordpress_write: false`.
- Cloud may call configured upstream search providers, normalize results,
  score evidence, meter usage, and expose read-only operational summaries.
- WordPress remains the final owner for inserting links, drafting, updating, or
  publishing content.
- Runtime requests must not include provider API keys, request headers,
  WordPress credentials, or final-write controls.
- Cloud must not return provider keys, Cloud secrets, WordPress credentials,
  request headers, or full sensitive request payloads.

## Cloud-Managed Providers

B5 replaces the five general search implementations, not the WordPress signing
contract. A single enabled execution connection (`kind=web_search_provider`)
with a configured credential and matching provider ID and origin is required.
Use the existing authorized connection and daily/monthly CNY budget settings:

- `deepseek_search`: `https://api.deepseek.com` (no `/v1` suffix),
  `config.query_price_cny`. This is not the text model's connection or budget.
- `zhihu`: `https://developer.zhihu.com`, `config.query_prices_cny` keyed by
  `zhihu_search` or `zhihu_hot_list`. Each operation needs its own quote.

Search quotes have exactly `provider_id`, `base_url`, `unit="CNY/query"` and a nonnegative numeric `amount`; the explicit Fetch preview quote uses `page_price_cny` with `unit="CNY/page"`. Explicit zero is valid. Missing rates, legacy
per-query settings, changed origins and missing limits do not authorize a call.
Reconfigure deliberately; no migration from old keys, prices or USD budgets.

Direct search, explicit automated evidence requests and Admin search probes
reserve before sending. There is one attempt, no provider substitution, retry,
redirect or implicit Reader request, even with `allow_fallback=true`.
[DeepSeek Search](https://api-docs.deepseek.com/zh-cn/api/search/) uses
[the billing condition](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)
before local filtering: valid nonempty results on HTTP 200 use the configured
price; an empty list or a non-200 response records zero. A valid Zhihu success
uses its configured operation rate. Unknown outcomes (including timeout,
malformed success or Zhihu errors) retain the reservation without recording a
known amount. These are operator estimates, not supplier invoices. Connection
probes do not generate customer usage. A runtime configuration failure can
follow run acceptance but adds no search call or search credit charge.

## Input Shape

```json
{
  "ability_name": "npcink-cloud/web-search",
  "contract_version": "web_search.v1",
  "execution_pattern": "inline",
  "storage_mode": "result_only",
  "timeout_seconds": 20,
  "input": {
    "contract_version": "web_search.v1",
    "query": "latest WordPress AI search trends",
    "intent": "general_research",
    "provider": "auto",
    "max_results": 5,
    "recency_days": 7,
    "language": "en",
    "region": "US",
    "allowed_domains": [],
    "blocked_domains": [],
    "evidence_policy": {
      "min_score": 0,
      "required_sources": 1,
      "no_hit_policy": "abstain"
    },
    "write_posture": "suggestion_only"
  }
}
```

Supported first intents:

- `general_research`
- `article_background`
- `fact_check`
- `news`
- `writing_context`
- `competitor_research`
- `pricing_snapshot`
- `product_comparison`
- `source_discovery`
- `external_links`
- `zhihu_research`
- `zhihu_hot_topics`

Queries are nonblank and limited to 128 Unicode characters by product policy;
never truncate. Generic requests omit `provider` or use `auto` or
`deepseek_search`; optional `source_type` and `managed_source` are `web_search`.
For Zhihu require `provider=zhihu` and the following pairs. If supplied,
`managed_source` must equal the business intent.

| Intent | Required source_type | Operation |
| --- | --- | --- |
| `zhihu_research` | `zhihu_search` | Content search |
| `zhihu_hot_topics` | `zhihu_hot_list` | Manual hot list from the authorized Toolbox workflow |

Old `source_type=zhihu_research`, Zhihu global search, direct answers and
conflicting selectors are rejected, not routed to general search. Toolbox owns
manual refresh and caching. `source_url` is never forwarded to Search.

## Explicit single-page preview

Only a direct inline signed `web_search.v1` request with
`intent=source_extraction_preview`, identical `query` and `source_url`
(public HTTP/S URL up to 2,048 characters), and one page (`max_results` omitted
or `1`) can call [Fetch](https://api-docs.deepseek.com/zh-cn/api/fetch/).
Omit source selectors; `provider` may be omitted, `auto` or `deepseek_search`.
No automatic search, Admin probe or result list can trigger Fetch. Cloud sends
one POST to the fixed API origin, not to the submitted URL, without following
redirects. URL validation is syntactic, not proof of final DNS or destination.

`deepseek_search` shares daily/monthly limits with Search but requires an
independent `config.page_price_cny` quote. HTTP 200 with valid nonblank content
uses the page price; empty content or non-200 records zero. Timeout, oversized
or malformed success retains the reservation with unknown cost. A successful
run can still have a `blocked` `source_extraction_preview.v1` artifact:
`url_match=unverified`, blank `resolved_url`, zero evidence and no sources.
Only bounded, untrusted preview excerpts (up to 600 characters at each end)
are returned. Never promote the requested URL or arbitrary response metadata
to evidence. The paused WordPress drafting surface remains paused.

## Atomic Output Contracts

`atomic_outputs` includes `source_evidence` (`source_evidence.v1`),
`topic_candidates` (`topic_candidate.v1`) and only a `status=not_generated`
placeholder for `grounded_answer.v1`. Domain filters, minimum score and the
required number of sources determine evidence usability, not billing.

## Automatic Search Preflight

Generic hosted runtime requests may ask Cloud to automatically run Web Search
before the model/provider execution. This is intentionally semi-automatic:
Cloud does not infer a need to browse from a channel, ability or workflow name,
request title, or keyword fragment. A caller (including OpenClaw) must provide
an explicit supported search policy or set `requires_external_evidence`.
Without either declaration, Cloud neither searches nor adds a search credit estimate.

Supported input controls:

```json
{
  "requires_external_evidence": true,
  "topic": "latest WordPress AI search trends",
  "search_policy": {
    "mode": "auto",
    "intent": "news",
    "provider": "auto",
    "max_results": 3,
    "recency_days": 7,
    "evidence_policy": {
      "required_sources": 1,
      "no_hit_policy": "abstain"
    }
  }
}
```

`search_policy.mode` values:

- `off`: do not run automatic search.
- `auto`: run search when `requires_external_evidence` is true or the caller
  explicitly requests an eligible intent such as `news`, `fact_check`,
  `writing_context`, `competitor_research`, `source_discovery`, or `external_links`.
  A true `requires_external_evidence` defaults to `auto` if no supported mode
  is supplied; explicit `off` still takes precedence.
- `required`: run search and fail the runtime request if search fails.
- `dry_run`: report that search would run, but do not call a provider.

Automatic search participates in the same AI-credit preflight as the hosted
model request. A non-dry-run plan reserves the declared search provider's
component rate, or the generic Web Search rate when provider selection remains
automatic. A realized search Provider call records its own `provider_calls`
usage event and AI-credit ledger component with
`managed_source=web_search`; this remains separate from the downstream model
call. Dry-run and contract failures before
a Provider call do not create search usage or credit consumption.

The search query is resolved from `search_policy.query`, `search_query`,
`query`, `topic`, `title`, or `headline`, in that order.

When automatic search succeeds, Cloud injects the normalized Web Search result
into provider input under:

```json
{
  "cloud_evidence": {
    "web_search": {
      "source": "cloud_managed_automatic_web_search",
      "report": {},
      "result": {}
    }
  }
}
```

The terminal runtime result also includes `automatic_web_search` so callers can
see whether search was skipped, dry-run, failed, or used. This evidence remains
`suggestion_only`; Cloud still must not write WordPress content.

## Output Shape

```json
{
  "artifact_type": "web_search_results",
  "composition_role": "external_web_evidence",
  "status": "ready",
  "provider": "deepseek_search",
  "intent": "general_research",
  "query_hash": "sha256...",
  "query_chars": 36,
  "output_contract": "search_evidence_pack.v1",
  "evidence_gate": {
    "status": "passed",
    "min_score": 0,
    "required_sources": 1,
    "source_count": 3,
    "no_hit_policy": "abstain",
    "allows_web_grounded_assertion": true,
    "guidance": "Use returned web sources as external grounding evidence."
  },
  "results": [
	    {
	      "title": "Example result",
	      "url": "https://example.com/result",
	      "snippet": "Short provider-normalized snippet.",
	      "score": 0.91,
	      "source": "deepseek_search",
	      "suggested_use": "external_research",
	      "write_posture": "suggestion_only",
	      "direct_wordpress_write": false
	    }
  ],
  "evidence_pack": {
    "artifact_type": "search_evidence_pack",
    "contract_version": "search_evidence_pack.v1",
    "pack_type": "external_research",
    "intent": "general_research",
    "status": "passed",
    "query_hash": "sha256...",
    "result_count": 1,
    "source_count": 1,
    "required_sources": 1,
    "provider": "deepseek_search",
    "sections": [
      "external_sources",
      "citation_candidates",
      "risk_notes"
    ],
    "source_cards": [
      {
        "title": "Example result",
        "url": "https://example.com/result",
        "snippet": "Short provider-normalized snippet.",
        "source": "deepseek_search",
        "suggested_use": "external_research",
        "citation_candidate": true,
        "write_posture": "suggestion_only",
        "direct_wordpress_write": false
      }
    ],
    "citation_candidates": [
      {
        "title": "Example result",
        "url": "https://example.com/result",
        "snippet": "Short provider-normalized snippet.",
        "source": "deepseek_search",
        "suggested_use": "external_research",
        "citation_candidate": true,
        "write_posture": "suggestion_only",
        "direct_wordpress_write": false
      }
    ],
    "guidance": "Use returned web sources as external grounding evidence. Keep conclusions suggestion-only.",
    "write_posture": "suggestion_only",
    "direct_wordpress_write": false
  },
  "atomic_outputs": {
    "artifact_type": "atomic_knowledge_outputs",
    "contract_versions": [
      "grounded_answer.v1",
      "source_evidence.v1",
      "topic_candidate.v1"
    ],
    "source_evidence": {
      "artifact_type": "source_evidence_set",
      "contract_version": "source_evidence.v1",
      "status": "passed",
      "items": []
    },
    "topic_candidates": {
      "artifact_type": "topic_candidate_set",
      "contract_version": "topic_candidate.v1",
      "status": "empty",
      "items": []
    },
    "grounded_answer": {
      "artifact_type": "grounded_answer_preview",
      "contract_version": "grounded_answer.v1",
      "status": "not_generated",
      "answer_text": "",
      "source_refs": []
    }
  },
  "sources": [
    {
      "title": "Example result",
      "url": "https://example.com/result",
      "source": "deepseek_search"
    }
  ],
  "write_posture": "suggestion_only",
  "direct_wordpress_write": false
}
```

`search_evidence_pack.v1` is an additive structured evidence artifact. It is
not a new workflow registry, not a publication plan, and not a WordPress write
instruction. It groups normalized source cards and citation candidates so local
writing surfaces can review current external evidence before a human writes or
approves final content.

For `zhihu_research` and `zhihu_hot_topics`, source cards may additionally
include `content_type`, `content_id`, `author_name`, `comment_count`,
`vote_up_count`, `authority_level`, `edit_time`, and `thumbnail_url` when the
upstream source returns them. These fields support review and prioritization
only; they must not be interpreted as permission to republish or as verified
factual truth.

## Site Knowledge Composition

Web Search is external-web evidence. Site Knowledge remains site-owned evidence
through `npcink-cloud/site-knowledge-search`. Product flows should combine
them explicitly:

- time-sensitive external facts: Web Search first
- site-specific assertions: Site Knowledge first
- article generation preflight: duplicate/refresh Site Knowledge plus external
  Web Search when current facts or sources are needed

If the evidence gate returns `insufficient_evidence`, AI callers must not state
time-sensitive or external facts as verified by web search.
