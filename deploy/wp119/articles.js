// WP119 development edge only. Forward the original signed bytes, never the parsed copy.
import fs from 'fs';
import crypto from 'crypto';

const siteId = 'site_127-0-0-1_p18020';
const editorKey = /^wp_ai_connector_[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/;
const envelope = 'ability_name contract_version execution_pattern input data_classification storage_mode timeout_seconds retry_max';
function within(value, limit) {
    return Number.isSafeInteger(value) && value > 0 && value <= limit;
}
function signedSite(h) {
    return h['X-Npcink-Site-Id'] === siteId && h['X-Npcink-Signature'] &&
        h['X-Npcink-Key-Id'] && h['X-Npcink-Timestamp'];
}
function knowledge(p, key) {
    const i = p.input;
    if (!i || i.direct_wordpress_write !== false || i.write_posture !== 'suggestion_only' ||
        p.storage_mode !== 'result_only' || p.retry_max !== 0 || typeof key !== 'string') return false;
    const article = p.data_classification === 'public_site_content';
    if (article && p.ability_name === 'npcink-cloud/site-knowledge-status') return statusRead(p, key);
    if (!keys(p, envelope + ' retention_ttl policy') || p.retention_ttl !== 86400 ||
        !keys(p.policy, 'allow_fallback')) return false;
    if (article && i.source_items) return cleanup(p, key);
    if (p.policy.allow_fallback !== false) return false;
    return article ? articles(p) : p.data_classification === 'internal' && media(p, key);
}
function singleMedia(items) {
    if (!Array.isArray(items) || items.length !== 1) return false;
    const row = items[0];
    return keys(row, 'source_id source_type') && row.source_type === 'media' && within(row.source_id, 2147483647);
}
function statusRead(p, key) {
    const i = p.input, base = 'contract_version write_posture direct_wordpress_write ';
    if (p.contract_version !== 'site_knowledge_status.v1' || i.contract_version !== p.contract_version ||
        p.execution_pattern !== 'inline' || !within(p.timeout_seconds, 20) ||
        !/^site_knowledge_site_knowledge_status_v1_[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(key)) return false;
    if (keys(p, envelope)) {
        if (keys(i, base + 'source_items')) return singleMedia(i.source_items);
        const ids = i.media_attachment_ids;
        if (keys(i, base + 'media_attachment_ids')) return Array.isArray(ids) && ids.length === 1 && within(ids[0], 2147483647);
        const page = i.media_source_page;
        return keys(i, base + 'media_source_page') && keys(page, 'after_source_id limit') &&
            page.limit === 100 && Number.isSafeInteger(page.after_source_id) && page.after_source_id >= 0;
    }
    if (!keys(p, envelope + ' retention_ttl policy') || p.retention_ttl !== 86400 ||
        !keys(p.policy, 'allow_fallback') || p.policy.allow_fallback !== true) return false;
    if (keys(i, base + 'include_coverage post_ids media_attachment_ids')) {
        const ids = i.media_attachment_ids;
        return i.include_coverage === false && Array.isArray(i.post_ids) && i.post_ids.length === 0 &&
            Array.isArray(ids) && ids.length > 0 && ids.length <= 20 &&
            ids.every((id, n) => within(id, 2147483647) && ids.indexOf(id) === n);
    }
    return keys(i, base + 'include_coverage post_ids') && i.include_coverage === true &&
        Array.isArray(i.post_ids) && i.post_ids.length <= 1000 &&
        i.post_ids.every((id, n, ids) => Number.isSafeInteger(id) && id > 0 && ids.indexOf(id) === n);
}
function cleanup(p, key) {
    const i = p.input;
    return p.ability_name === 'npcink-cloud/site-knowledge-sync' && p.contract_version === 'site_knowledge_sync.v1' &&
        i.contract_version === p.contract_version && p.execution_pattern === 'whole_run_offload' &&
        within(p.timeout_seconds, 60) && p.policy.allow_fallback === true && /^site_knowledge_source_[a-f0-9]{64}$/.test(key) &&
        keys(i, 'contract_version source_items write_posture direct_wordpress_write sync_mode') &&
        i.sync_mode === 'delete' && singleMedia(i.source_items);
}
function keys(o, names) {
    return o !== null && typeof o === 'object' && !Array.isArray(o) &&
        Object.keys(o).sort().join(' ') === names.split(' ').sort().join(' ') &&
        names.split(' ').every(k => Object.prototype.hasOwnProperty.call(o, k));
}
function one(list, item) { return Array.isArray(list) && list.length === 1 && list[0] === item; }
function articles(p) {
    const i = p.input;
    const surface = 'wordpress_native_articles_v1';
    if (p.ability_name === 'npcink-cloud/site-knowledge-search') {
        return p.contract_version === 'site_knowledge_search.v1' && p.execution_pattern === 'inline' && within(p.timeout_seconds, 20) &&
            keys(i,'contract_version search_surface query intent result_granularity max_results filters write_posture direct_wordpress_write') &&
            i.contract_version === p.contract_version && i.search_surface === surface && typeof i.query === 'string' && i.query.length > 0 &&
            i.intent === 'site_search' && i.result_granularity === 'document' && (i.max_results === 50 || i.max_results === 5) &&
            keys(i.filters,'post_types source_types status') && one(i.filters.post_types,'post') && one(i.filters.source_types,'post') && one(i.filters.status,'publish');
    }
    if (p.ability_name !== 'npcink-cloud/site-knowledge-sync' || p.contract_version !== 'site_knowledge_sync.v1' ||
        p.execution_pattern !== 'whole_run_offload' || !within(p.timeout_seconds, 60) ||
        !keys(i,'contract_version index_surface source_revision sync_mode post_ids documents withdrawn_post_ids write_posture direct_wordpress_write' +
            (i.operation_source === 'admin_start' || i.operation_source === 'admin_continue' ? ' operation_source' : '')) ||
        i.contract_version !== 'native_article_change.v1' || i.index_surface !== surface || i.sync_mode !== 'refresh' ||
        !Number.isSafeInteger(i.source_revision) || i.source_revision <= 0 || !Array.isArray(i.post_ids) || i.post_ids.length !== 1 ||
        !Array.isArray(i.documents) || !Array.isArray(i.withdrawn_post_ids)) return false;
    const id = i.post_ids[0], d = i.documents[0];
    if (!Number.isSafeInteger(id) || id <= 0) return false;
    if (!i.documents.length) return !i.operation_source && one(i.withdrawn_post_ids,id);
    return !i.withdrawn_post_ids.length && i.documents.length === 1 &&
        keys(d,'post_id post_type post_status title content_excerpt url modified_gmt taxonomies delivery_evidence') &&
        d.post_id === id && (d.post_type === 'post' || d.post_type === 'page') && d.post_status === 'publish' &&
        typeof d.title === 'string' && typeof d.content_excerpt === 'string' && typeof d.url === 'string' &&
        typeof d.modified_gmt === 'string' && keys(d.taxonomies,'category post_tag') &&
        ['category','post_tag'].every(k => Array.isArray(d.taxonomies[k]) && d.taxonomies[k].length <= 10 &&
            d.taxonomies[k].every(t => typeof t === 'string')) &&
        keys(d.delivery_evidence,'contract_version projection_version length_basis source_bytes source_chars delivered_bytes delivered_chars max_bytes truncated') &&
        d.delivery_evidence.projection_version === 'wordpress_public_text_bytes.v3';
}
// Exact bytes for both Smart Ask steps. No Workspace proof or reusable grant.
function askGrant(body) {
    return consume('/run/wp119-selector/ask-' + crypto.createHash('sha256').update(body).digest('hex'));
}
function selector(p, key, body, h) {
    const proof = h['X-Npcink-Workspace-Proof'];
    const direct = /^smart_ask_direct_[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(key);
    const ask = direct || /^smart_ask_[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(key);
    if (ask ? proof !== undefined || body.length > 8192 :
        body.length > 3200 || !/^smart_ask_read_followup_[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(key)) return false;
    if (!keys(p, envelope + ' profile_id execution_kind retention_ttl policy') ||
        p.ability_name !== 'npcink-toolbox/ai-content-support' || p.contract_version !== 'hosted_ai_content_support.v1' ||
        p.profile_id !== 'cloud.text-runtime' || p.execution_kind !== 'text' || p.execution_pattern !== 'inline' ||
        p.data_classification !== 'pii' || p.storage_mode !== 'no_store' || p.retention_ttl !== 0 ||
        !within(p.timeout_seconds, 15) || p.retry_max !== 0 || !keys(p.policy,'allow_fallback') || p.policy.allow_fallback !== false ||
        !keys(p.input,'messages params') || !keys(p.input.params,'temperature max_tokens') ||
        p.input.params.temperature !== 0 || !within(p.input.params.max_tokens, ask ? 600 : 1200)) return false;
    const m = p.input.messages;
    if (!Array.isArray(m) || m.length !== 2 || !keys(m[0],'role content') || !keys(m[1],'role content') ||
        m[0].role !== 'system' || m[1].role !== 'user' || typeof m[0].content !== 'string' || typeof m[1].content !== 'string') return false;
    if (direct) {
        // Forward only the plain composer envelope. Cloud verifies the signed key, bytes and nonce.
        const input = JSON.parse(m[1].content);
        return /^[a-f0-9]{64}$/.test(h['X-Npcink-Signature']) &&
            /^00-[a-f0-9]{32}-[a-f0-9]{16}-01$/.test(h.traceparent) &&
            keys(input, 'question source_hint') && input.source_hint === '' &&
            typeof input.question === 'string' && input.question.trim().length > 0;
    }
    if (ask) return askGrant(body);
    // Only the synthetic draft follow-up normalizes its fresh article UUID.
    const q = JSON.parse(m[1].content);
    if (!q.observation || typeof q.observation.reference !== 'string' ||
        !/^article_[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(q.observation.reference)) return false;
    q.observation.reference = 'article_UUID';
    m[1].content = JSON.stringify(q);
    const digest = crypto.createHash('sha256').update(JSON.stringify(p)).digest('hex');
    return consume('/run/wp119-selector/' + digest);
}
function review(p, key, body) {
    if (p.ability_name !== 'npcink-toolbox/review-article' || body.length > 8192 ||
        !/^toolbox_article_review_[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(key) ||
        !keys(p, envelope + ' channel execution_kind profile_id retention_ttl policy') ||
        p.contract_version !== 'article_review_cloud_request.v2' || p.channel !== 'toolbox_article_review' ||
        p.execution_pattern !== 'inline' || p.execution_kind !== 'text' || p.profile_id !== 'cloud.text-runtime' ||
        p.data_classification !== 'pii' || p.storage_mode !== 'no_store' || p.retention_ttl !== 0 ||
        p.timeout_seconds !== 30 || p.retry_max !== 0 || !keys(p.policy,'allow_fallback') || p.policy.allow_fallback !== false ||
        !keys(p.input,'instruction snapshot_sha256 language checks offset_unit blocks')) return false;
    return consume('/run/wp119-review/' + crypto.createHash('sha256').update(body).digest('hex'));
}
// One connector transport, separate authorities. Only Cloud interprets text prompts and schemas.
function connector(p, key, body, proof) {
    if (p.ability_name !== 'npcink-cloud/connector-runtime' || body.length > 49152 ||
        p.site_id !== siteId || p.contract_version !== 'cloud_connector_runtime.v1' ||
        p.channel !== 'editor' || p.ability_family !== 'text' || p.execution_kind !== 'text' ||
        p.execution_pattern !== 'inline' || p.data_classification !== 'internal' ||
        !within(p.timeout_seconds, 60) || p.retry_max !== 0) return false;
    const i = p.input;
    if (!keys(i, 'site_url platform_kind connector_id connector_version suggestion_only operation_contract') ||
        i.site_url !== 'http://127.0.0.1:18020' || i.platform_kind !== 'wordpress' ||
        i.connector_id !== 'npcink-cloud-addon' || i.suggestion_only !== true) return false;
    const op = i.operation_contract;
    if (!keys(op, 'contract_version task request') || op.contract_version !== 'wordpress_operation.v1') return false;
    const fields = envelope + ' site_id ability_family channel execution_kind retention_ttl';
    if (op.task === 'site_answer') {
        return proof === undefined && body.length <= 8192 && keys(p, fields + ' profile_id') &&
            p.profile_id === 'cloud.text-runtime' && p.storage_mode === 'result_only' && p.retention_ttl === 86400 &&
            /^site_content_answer_[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(key) &&
            op.request && within(op.request.max_tokens, 2400) && askGrant(body);
    }
    const digest = crypto.createHash('sha256').update(key + '\n').update(body).digest('hex');
    if (op.task === 'text_generation') {
        if (!keys(p, fields) || p.storage_mode !== 'result_only' ||
            p.retention_ttl !== 86400 || !editorKey.test(key) ||
            !op.request || typeof op.request.source_text !== 'string' || !op.request.source_text.trim() ||
            (op.request.max_tokens !== undefined && !within(op.request.max_tokens, 2048))) return false;
        return paired(proof, 'editor:' + digest);
    }
    if (op.task !== 'workspace_readonly' || !keys(p, fields + ' profile_id') ||
        !/^wp_ai_workspace_[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(key) ||
        p.profile_id !== 'cloud.text-model-source' || p.storage_mode !== 'no_store' || p.retention_ttl !== 0 ||
        !(keys(op.request, 'messages tools system_instruction max_tokens') ||
            (keys(op.request, 'messages tools system_instruction max_tokens final_answer') && op.request.final_answer === true)) ||
        !within(op.request.max_tokens, 2048)) return false;
    return proof === undefined ? consume('/run/wp119-workspace/' + digest) : paired(proof, digest);
}
// The editor and Workspace share a pairing, never a proof or fallback grant.
function paired(proof, digest) {
    if (typeof proof !== 'string' || !/^[a-f0-9]{64}$/.test(proof)) return false;
    const secret = fs.readFileSync('/run/wp119-daily.key', 'utf8');
    if (!/^[a-f0-9]{64}$/.test(secret)) return false;
    const expected = crypto.createHmac('sha256', secret).update(digest).digest('hex');
    let diff = 0;
    for (let j = 0; j < 64; j++) diff |= proof.charCodeAt(j) ^ expected.charCodeAt(j);
    return diff === 0;
}
function consume(file) {
    const grant = fs.statSync(file);
    const age = Date.now() - grant.mtimeMs;
    if (!grant.isFile() || grant.size !== 0 || !(age >= 0 && age < 600000)) return false;
    // Only one nginx worker can unlink this exact grant. Any exception denies.
    fs.unlinkSync(file);
    return true;
}
function deny(r) {
    r.headersOut['Content-Type'] = 'application/json';
    return r.return(403, JSON.stringify({error_code:'development.access_denied', message:'当前开发环境未允许此请求。'}));
}
function gate(r) {
    try {
        const h = r.headersIn, key = h['Idempotency-Key'];
        if (r.method !== 'POST' ||
            h['Content-Type'] !== 'application/json' || h['Content-Encoding'] || !key || !signedSite(h) ||
            !h['X-Npcink-Nonce']) return deny(r);
        // The Cloud handler owns signature verification, task binding and billing.
        if (r.variables.request_uri === '/v1/runtime/managed-agent') {
            if (typeof key !== 'string' || !/^ma_[a-z]+_[a-f0-9]{64}$/.test(key) ||
                !/^[a-f0-9]{64}$/.test(h['X-Npcink-Signature']) || !h.traceparent ||
                !within(r.requestBuffer.length, 96 * 1024)) return deny(r);
            return r.internalRedirect('@native_article_checked');
        }
        if (r.variables.request_uri !== '/v1/runtime/execute') return deny(r);
        const p = JSON.parse(r.requestText);
        if (knowledge(p, key) || selector(p, key, r.requestBuffer, h) || review(p, key, r.requestBuffer) ||
            connector(p, key, r.requestBuffer, h['X-Npcink-Workspace-Proof'])) return r.internalRedirect('@native_article_checked');
    } catch (e) { /* No request contents in logs. */ }
    return deny(r);
}
function receipt(r) {
    const uri = r.variables.request_uri, h = r.headersIn;
    const prefix = '/v1/runs/by-idempotency/';
    if (r.method !== 'GET' || !signedSite(h) || h['X-Npcink-Nonce'] ||
        typeof uri !== 'string' || !uri.startsWith(prefix)) return deny(r);
    const key = uri.slice(prefix.length);
    if (editorKey.test(key) || /^site_knowledge_source_[0-9a-f]{64}$/.test(key) ||
        /^article_[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(key)) return r.internalRedirect('@native_article_checked');
    return deny(r);
}
function media(p,key) {
    if (p.execution_pattern !== 'inline' || !within(p.timeout_seconds, 20)) return false;
    const i=p.input, common='media_surface action write_posture direct_wordpress_write ';
    if (i.media_surface !== 'wordpress_native_media_v1' ||
        !/^pixels_(search|index|withdraw)_[a-zA-Z0-9_-]{8,64}$/.test(key) || key.split('_')[1] !== i.action) return false;
    if (i.action === 'search') return p.ability_name === 'npcink-cloud/site-knowledge-search' && p.contract_version === 'site_knowledge_search.v1' &&
        keys(i,common+'query') && typeof i.query === 'string' && i.query === i.query.trim() && i.query.length > 0 && i.query.length <= 500;
    if (p.ability_name !== 'npcink-cloud/site-knowledge-sync' || p.contract_version !== 'site_knowledge_sync.v1') return false;
    if (i.action === 'index') {
        const fields = common + 'attachment_id sha256 source_artifact_id';
        const managed = keys(i, fields + ' generation') && typeof i.generation === 'string' && /^[a-f0-9]{32}$/.test(i.generation);
        return (keys(i, fields) || managed) && within(i.attachment_id, 2147483647) &&
        typeof i.sha256 === 'string' && /^[a-f0-9]{64}$/.test(i.sha256) && typeof i.source_artifact_id === 'string' && /^art_[a-f0-9]{32}$/.test(i.source_artifact_id);
    }
    if (!keys(i,common+'generation items') || typeof i.generation !== 'string' || !/^[a-zA-Z0-9_-]{1,64}$/.test(i.generation) || !i.items || typeof i.items !== 'object' || Array.isArray(i.items)) return false;
    const ids=Object.keys(i.items);
    return ids.length>0 && ids.length<=100 && ids.every(k=>/^[1-9][0-9]{0,9}$/.test(k) && Number(k)<=2147483647 && typeof i.items[k] === 'string' && /^[a-f0-9]{64}$/.test(i.items[k]));
}

export default {gate,receipt};
