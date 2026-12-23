# 119 开发环境：重建优先，按需恢复数据

先问清目标：**只要可用环境**就从代码和新配置起空环境；**要原数据**才解密快照。文档能恢复结构，不能恢复未提交代码、历史数据、上传文件或密钥。以下是恢复操作说明，不是对共享机的变更授权，也不是已完成整机演练的声明。

## 先找材料

| 范围 | 从哪里重建 / 缺失时怎么办 |
|---|---|
| Cloud 代码、模型与配置 | GitHub `master` 和运行回执；用 `pnpm run dev119:status` 记下实际 API / 前端提交。快照中的镜像标签不是镜像本身，基础镜像和私有配置需另备或重新生成。 |
| Cloud 原数据 | 119 用户目录 `~/npcink/backup119/snapshots/` 或 M5 `~/.npcink/cloud-dev/daily/copies/` 的**同一批次**：PG16、artifacts、manifest、config 四个加密件及 checksums.json。配置含 cloud.json、cloud.conf、model.yml、model-v1.conf、relay.py。无 Redis 队列、代码、私钥、系统单元或 Ollama 权重。 |
| WordPress | 上述任务不包含 WP 数据库或 uploads。仅做联调可重新安装、从各仓同步插件，用新的测试数据和站点绑定；要保留原站则必须另有匹配的数据库和上传文件。先看 M5 `~/.npcink/wp119/README.md`。 |
| Milvus | 上述任务不包含 Milvus 卷。只做空环境可保留搜索未就绪；恢复原检索先核实 SQL、授权、来源站点、模型空间、维度和集合。媒体按[投影说明](engineering/native-media-milvus.md)区分空站初始化和非空修复，文章需另验。没有证据不要清库、重建、重新嵌入或连接生产 Zilliz。 |

## 恢复顺序（仅获准后，在隔离目标操作）

1. **保护现场。** 现有环境能读就先记录版本、挂载和故障范围。不要原地覆盖、全局清理或启动第二组调度器。按[共享机手册](119-rootless-development-pilot-v1.md)核对 SSH 指纹、dxy、Rootless、用户服务、配额及锁。缺失身份或证书时由管理员重新发放，不把密钥写进文档。
2. **先准备数据库和文件。** 新环境用空 PG16、Redis 和独立附件目录，按目标代码迁移数据库。若要旧数据，先在 M5 核对批次、四件摘要并解密验证，私钥只留在受信端。现有 M5 可用下方只读命令。确认目标是独立空库后，将经验证的 PG 自定义归档以标准输入交给 PG16 `pg_restore --single-transaction --exit-on-error --no-owner --no-acl -d <空库>`，先核对 manifest 表行数和 Alembic 版本，再按需升级。附件解至新目录逐文件比对摘要。任何不符停下，不覆盖原卷。原 `daily/restore-check.py` 依赖 M4，不能直接复跑。
3. **恢复 Cloud。** 在私有目录核对项目名、镜像、内部网络、数据卷和凭据；新建环境重新生成凭据，恢复原加密数据需原配套密钥。按[迁移手册](119-development-migration-v1.md)核对 `~/npcink/dev119` 布局。不要盲用旧快照里的 model.yml，按[退役回执](119-model-retirement.md)恢复 CPU 和模型文件，采用仓库断网配置，不启用旧转发。先核验数据库、API、前端、代理，再确认任务不会外发或重复消费后启用 Worker。`dev119:sync` 只更新已有栈，不负责从零安装。
4. **恢复 M5 入口与联调。** 复核私有 relay、SSH 隧道和套接字挂载。Cloud 与 WordPress 分别检查 `18010/api/health`、`wp119 option get home`（应为 `http://127.0.0.1:18020`），再验站点签名。不要把旧站授权带给新站。按需单独验模型，检查旧地址没有恢复。最后核对 `pnpm run dev119:status`、资源门禁和下一份快照。失败时保留旧环境，只撤销本次隔离变更。

```sh
# 仅 M5，已核对本地脚本和快照来源时使用。没有私钥不要尝试绕过。
cd ~/.npcink/cloud-dev/daily || exit 1
python3 -B -c 'import pull; p=pull.copies()[0]; pull.verify(p); print(p.name, "verified")'
```

## 本轮验证边界

119 定时器最近结果 success，119 与 M5 各三批，三份校验清单跨机一致；M5 三批共 12 个密文摘要通过。最近检查批次 `20261222T183003Z` 解密、归档头、配置结构、清单及 6 个附件校验通过，**其中仍是旧 Nginx 模型配置**。该批次号来自机器，不代表当前时间。没有启动恢复库、演练整机或确认 WP / Milvus 的独立备份。沿用现有 Cloud 每日备份，不新增任务。

旧快照还可能带回 `ollama_m4_embedding` 及原向量绑定。恢复后、允许业务请求前，按[退役回执最新状态](119-model-retirement.md)核实连接不存在、`embed.default` 是显式空链；若后续另有授权配置，按最新记录核对，不覆盖新绑定。
