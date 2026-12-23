# 119：M4 模型链路退役与本地连通性验证

## 实施前归档（代码基线 24df7b8b）

M4 已退役。原 API / worker → `host.docker.internal:11434` → 内网 `model` Nginx（容器 546bf1525560）→ `entry/model.sock` → dxy 的 `npcink-model.socket` / `npcink-model.service` → M4。之前还有 SSH 模板。原限制、验收和协议见[历史通道](119-m4-ollama-channel-v1.md)、[代理配置](../deploy/nginx.119-model.conf)和[固定命令](../scripts/dev119_model_gate.py)。转发仍 active 不是上游可用证据。开发库一条旧连接仍 enabled/ready，列出的四个模型不含本次小模型；保留记录，不把状态当探活，不更换路由、计价或索引。

计划仅移除旧代理容器、停用用户级转发。`scripts/cloud119_remote.py` 对服务名、个数和预算有硬约束；直接删掉 model 会阻断现有工作树同步。保留 Compose 服务名，改为无网络、只在容器内监听的 CPU Ollama，复用[已校验的离线资产和独立 Cloud 测试](119-ollama-smoke.md)。不向 Cloud 常驻 API、局域网或公网开放，不承接旧模型、向量、视觉、重排或质量评测。不新增供应商。每日配置备份仍读取 model.yml 和 model-v1.conf，保留后者但不加载。模型文件按上述文档另行恢复。

验收：先持共享锁，检查基线与预算，留存原 model.yml；只重建 model。检查旧 ID 消失、socket 禁用且转发停止、无发布端口、合成推理成功、其他容器 ID 不变、Cloud 健康和同步预算正常。失败时持锁恢复原文件并仅重建 model；不得自动恢复 M4。仅在明确授权恢复旧供应端、地址身份与四类能力重新验证后，才考虑重新启用原 socket 和服务。需要真实业务模型时另行核对调用方与费用，不直接暴露 Ollama。

## 已执行与实测（归档提交 41a5831a 之后）

- 在专用锁内保存 `~/npcink/dev119/model-retired.jhkaKkZ6/`（原 Compose、Nginx 配置及用户单元）。核验现有 qwen2.5:0.5b 清单、全部 blob 长度和摘要。将[本地配置](../deploy/ollama119/model.yml)安装为 `~/npcink/dev119/model.yml`，两端 SHA-256 一致。仅执行 `docker --context rootless compose -f model.yml -f cloud.json up -d --no-deps model`，不用整栈 up/down。恢复时先按离线资产说明恢复相邻的 `../ollama-smoke/{cpu,models}`，核对镜像 ID 和预算，获准后持同一锁操作。仅恢复每日配置快照不包含这些资产。
- 旧容器 ID 已不存在。用户 socket 已 disable，socket 和 service 均 inactive，`entry/model.sock` 消失；保留静态配置、历史密钥及未连接新容器的原网络，不改他人资源。API 和 worker 均已无法解析原别名。旧连接不代表可用，依赖它的业务测试须暂停或另行指定经授权的供应商。
- 新容器 `c1bb2b7d9db4` 沿用 `npcink-cloud-119-dev-model-1`，无网络、无端口映射、非 root、只读、禁云。仅服务进程常驻，0.25 CPU / 1 GiB 上限，单并发、2048 上下文。合成请求返回 `OK.`，CPU 模型显示 458 MB，30 秒空闲后 `ollama ps` 为空，容器快照 0.00% CPU / 27.29 MiB。
- 其余 8 个 Cloud 容器 ID 不变。M5 `18010/api/health` HTTP 200；`pnpm run dev119:status` 当时 API `111f7ce8`、前端 `710a4b40`，常驻限额合计 7.5 核 / 16.875 GiB，剩余 4 核 / 6.125 GiB，两种构建均符合门禁，未实际构建。配置备份的五个源文件可读，未执行恢复演练。
- 另跑 `bash ~/npcink/ollama-smoke/run.sh`：独立临时容器、固定测试镜像，不连接常驻实例。合成标题 43/11 tokens，一次零价成功；停机后 `provider.network_error`，未重试、未回退，临时容器无残留。不是共享 API、WordPress 或生产验收。

### 后续 AI 最短检查

从 M5 先看 `pnpm run dev119:status`。获准做真实推理时，经[专用 SSH](119-rootless-development-pilot-v1.md)在 119 运行以下命令。锁忙则退出，不打断其他同步。不要输入业务数据。

```bash
cd ~/npcink/dev119 || exit 1
exec 9<../.p2-cdb94abe.lock || exit 1
flock -n 9 || exit 1
docker --context rootless exec npcink-cloud-119-dev-model-1 /usr/bin/timeout 60 /opt/cpu/bin/ollama run qwen2.5:0.5b 'Reply with just OK.'
```

要验证 Cloud 连接器的成功与失败路径，另开会话按[隔离测试手册](119-ollama-smoke.md)执行，不要持有外层锁。正常开发无需每次跑两套测试。
