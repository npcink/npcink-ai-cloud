# Trusted media reconciliation: prior proof (offline design, before change)

Baseline a94c3278 (merged tree only); 119 e1fce95f has the same old reconciliation path. app/domain/site_knowledge/media_host.py stdin → reconcile → locked _index/_manifest → replace changed pins and project. Generation alone lets a same-generation partial local inventory evict unrelated Cloud rows; stale refresh used to update only the WP generation. Replace that implicit assumption with SHA256 of compact sorted ASCII JSON attachment-id → thumbnail digest. Scope, site, generation, authorization and the existing 16 KiB ceiling remain separate checks. No new HTTP or dispatch. Old clients must fail closed; deploy the CLI and host as a pair. A refresh is a read, not permission to discard: re-read WP and only align a state matching the returned digest, else stop. Roll back the pair only with reconciliation paused, preserve grants and ledger. Test mismatched prior, stale withdrawal, lost replies, batch change, limits and replay before any activation. No deployment implied.
## 最终离线候选（覆盖第一版阻塞说明）

仅配对 ../cloud-fence22（非 Git，基于 a94c3278）与 Addon db13f48 + 独立预备 API。交付文件 media.py、media.php、withdraw.php、tick.sh；预算文件不变。严格 prior_complete，limit 只表示容量。每次变动两次 WP 完整快照，Cloud 同一事务锁内检查 prior_digest 后才允许任何差异；未知旧版本必须拒绝。refresh 只允许匹配本地旧或新清单，重新读取后 CAS，再复查、最多重试一次；即时撤回混合其他变化导致两边都不匹配时停下，不以返回摘要覆盖本地证明。仅可信 CLI，保持 16 KiB。

每轮在原互斥锁内只调用一次 process_media_withdrawal，容器内 timeout 20s + 2s 强制停止；true 是推进，false 停止本轮撤回，不改普通任务调度。超时或不可用停止，不自动重发。正式启用前确认容器 timeout 支持、预备 API 已合入、实际摘要一致、配对升级及真实失败回执。历史撤回未经新的窗口不得执行。此前基线测试说明以此为准。

离线：19 Python 组，6 个 timer、3 个撤回入口、6 个 db13f48 PHP 桥接场景、预备 Addon 测试集通过。Cloud 87 + 宿主联测 4：在 ../cloud-fence22 运行 `PYTHONPATH="$PWD:$PWD/../host-inventory22" python -B -m pytest -q tests/domain/test_native_media.py tests/domain/test_media_projection.py tests/api/test_native_media_runtime.py ../host-inventory22/test_pair.py`。数据库夹具和模拟向量后端，不代表真实部署。

## 旧授权子集恢复（覆盖上节 refresh 限制）

仅受信 stdin 的旧代响应增加 prior_ids（排序后的字符串 ID），与 prior_digest 同锁生成。若不是本地完整目标清单，宿主必须从旧授权逐项选出相同摘要的保留集合。PHP 仅允许原授权收缩，用授权原值重算摘要并 CAS，不把 Cloud 值写为新授权；重新盘点后再按正常资格、双快照、锁内证明与预算流程处理新增或恢复。缺失证据、未知 ID、摘要变化、重复项、超出一代或第二次 refresh 仍停止。若原附件不在后续发现窗口且收缩后未被重新发现，不自动扩大授权。

回归：20 组宿主、6 个计时器、3 个 CLI、6 个 PHP 桥接、6 个 PHP 子集 CAS、Cloud 87 + SQL 联测 10（共 97）。包含整批即时撤回、P→空→Q、撤回后同摘要恢复、删除与新增交错、回包丢失、免费模式与无证明拒绝。仅离线，未改现场。

## #1617 后的集成约定（取代上述临时版本要求）

- 使用 #1617 的站点预算与图文分价。此处只在锁内核对宿主授权及其 Milvus 投影，不新增 HTTP、凭据或计费入口。恢复时仍以站点、scope、代次和原清单摘要为准；不采信未知 ID，不将扫描进度作为授权。
- 每轮只处理一个发现窗口，始终复查全部已授权对象。已完成对账和 WP 条件写入后，发现进度可以独立于投递阻塞继续。`blocked` 不是可重试列表；只有 `missing` 可进入预算检查，紧急停止不返回待投递对象。
- 宿主需保留未确认清单的最小证明。丢失响应后核对原清单或已确认过的完整提案，重新检查当前资格，绝不按历史提案重发。普通媒体撤回与原生图片授权是两条不同路径；前者保持独立启用，不能用混合队列重放替代对账。
- 先验证 Addon 资格、缓存及父级并发修复，再协调宿主和 Cloud 同一窗口升级。旧宿主缺少 `prior_digest` 将被拒绝。回退也须配对，保留未决证明、账本及 SQL 标记。主线代码不表示已升级开发站或获准生产切换。

## 大清单候选（取代 100 总量，不改签名撤回上限）

见 [实测和离线验收](free-index-evidence.md)。可信 stdin 旧 `items` 全量消息保留 16 KiB；大清单改用 `changes`（摘要代表增加或替换，null 仅删除已知项），需 `target_digest`、原 `prior_digest`、代次、站点及 scope。只给差异消息 4 MiB 技术上界，超过直接拒绝，不截断。`discovery` 为可选前后游标，仅用于全新空清单首次连续扫描；不接受运行请求自行标明历史。丢响应只验证先前清单，不重发。宿主与 Addon 仍在本地检查全部旧授权和文件，差异协议不代表全链路恒定耗时。

### 扩容配对：首次扫描与阻止代次

宿主正常对账始终发送 `discovery`（包含空首批 `[0,0]`），查询旧提案的只读探测不附带分页。只有首次连续降序扫描的历史新增可归首建；空页也记录边界。仅允许上一个无变更页在相同旧清单下重复确认，出现其他断点则关闭后续首建分类。丢失变更响应时须用代次和摘要证明已提交，从已证实的下一页再次复核当前资格，不能重放旧提案。

若同一父级的大批撤回先封锁上传、在下轮前又恢复公开，受信宿主双盘点确认授权仍相同时可在 stdin 发送 `renew_fence: true`。仅对非空、同代、旧摘要一致且目标相同的清单换代；保持各图片的操作代次、已尝试状态与预算分类。旧代请求只返回刷新证明。无新增 HTTP 入口、无预算重置或自动重放；必须配对 Addon 与宿主，不允许手工删除阻止标记。
