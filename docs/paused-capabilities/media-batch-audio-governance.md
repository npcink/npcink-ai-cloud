# 文章音频、媒体批处理与治理：退役交接

状态：以下 Cloud 与 Addon 执行链已从本地候选移除。检索原实现使用 Cloud `3a8a5449`、Addon `23e9e43`；不要按旧文档开启试点。未修改迁移历史或删除数据库记录。

## 文章音频

旧链路：后台音频工作台或 Toolbox → Addon → `audio_generation_request.v1` → 朗读或先生成摘要脚本 → 供应商返回音频 → 校验并落为短期文件。摘要和语音可能分别产生费用，不是一次普通文本调用。

- 删除 `app/domain/audio_generation/workbench.py`、三个 `audio-jobs` 接口、文章请求校验、运行分派、文件落盘与 Addon 提交方法。Toolbox 的 `Provider_Article_Audio_Service.php` 在调用前检查函数是否存在。
- 已移除 `model_capabilities/probes.py` 的语音验证与指纹、`adapters/providers/minimax.py` 的专用 T2A 适配器、音频字节下载工具、配置及目录绑定。该适配器仅支持 speech；未删除通用兼容模型连接。保留历史结果投影、价格与账务事实。若重做，须重新验证 HTTPS 来源白名单、解析地址固定、大小与超时上限、实际音频格式；脚本由 WordPress 审阅并单独确认费用，不自动导入媒体库。

## 媒体规划、治理与批次

- `media_batch_plans` 曾把自然语言转换成分块参数；`media_governance` 按库存快照、来源摘要、引用覆盖和容量筛选候选。旧试算最多十张，要求尺寸不变、WebP、节省至少 15%，不合格不产出文件。引用覆盖不完整不能推断文件可删除。
- `media_derivatives/batch_runtime.py` 曾用 PostgreSQL 租约、站点槽位和逐项状态处理清单。已移除规划、审计、试算、`/v1/runtime/media/batches` 提交与查询、专用调度、试点配置和 Addon 传输。保留旧表映射和过期清理；普通队列不认领历史批次，不能通过单条修复入口重新执行。
- Toolbox `8feea387` 的 `Smart_Ask_Media_Batch_Preview::enabled()` 检查传输类是否存在，提交和替换清单均经过此判断。未修改 Toolbox、Toolkit 或 Core，不代表这些仓库内部已清理。Addon 仍可验证旧结果，但不能提交批次或治理任务。
- `save_as_new.v1` 只允许经完整契约验证的单张预览。不能仅凭用途字段放行，不能把批次降级为逐张付费调用。保留来源验证、可选水印、站点队列限制、授权下载、确认、过期清理和 WordPress 最终写入权。无障碍 ALT 视觉输入和常规图片生成独立于本批次。

回归：`tests/api/test_media_runtime_resources.py`、`tests/domain/test_runtime_feature_pauses.py`、`tests/api/test_cloud_batch_runtime.py`、`tests/api/test_wordpress_ai_connector_runtime.py` 和 Addon `tests/behavior-media-derivative.php`。恢复任何执行能力前先取得具体用户工作流、失败样本和授权；旧实现不作为恢复清单。

资源投影不再提供音频组合配置、模型候选或验证入口。`wp-ai.audio-generation`、`audio.narration.*` 旧请求不能转入文本模型；音频探测在请求校验时拒绝，不产生供应商调用。
