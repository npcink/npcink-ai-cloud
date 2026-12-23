# 119：M4 模型链路退役与本地连通性验证

## 实施前归档（代码基线 24df7b8b）

M4 已退役。原 API / worker → `host.docker.internal:11434` → 内网 `model` Nginx（容器 546bf1525560）→ `entry/model.sock` → dxy 的 `npcink-model.socket` / `npcink-model.service` → M4。之前还有 SSH 模板。原限制、验收和协议见[历史通道](119-m4-ollama-channel-v1.md)、[代理配置](../deploy/nginx.119-model.conf)和[固定命令](../scripts/dev119_model_gate.py)。转发仍 active 不是上游可用证据。开发库一条旧连接仍 enabled/ready，列出的四个模型不含本次小模型；保留记录，不把状态当探活，不更换路由、计价或索引。

计划仅移除旧代理容器、停用用户级转发。`scripts/cloud119_remote.py` 对服务名、个数和预算有硬约束；直接删掉 model 会阻断现有工作树同步。保留 Compose 服务名，改为无网络、只在容器内监听的 CPU Ollama，复用[已校验的离线资产和独立 Cloud 测试](119-ollama-smoke.md)。不向 Cloud 常驻 API、局域网或公网开放，不承接旧模型、向量、视觉、重排或质量评测。不新增供应商。每日配置备份仍读取 model.yml 和 model-v1.conf，保留后者但不加载。模型文件按上述文档另行恢复。

验收：先持共享锁，检查基线与预算，留存原 model.yml；只重建 model。检查旧 ID 消失、socket 禁用且转发停止、无发布端口、合成推理成功、其他容器 ID 不变、Cloud 健康和同步预算正常。失败时持锁恢复原文件并仅重建 model；不得自动恢复 M4。仅在明确授权恢复旧供应端、地址身份与四类能力重新验证后，才考虑重新启用原 socket 和服务。需要真实业务模型时另行核对调用方与费用，不直接暴露 Ollama。
