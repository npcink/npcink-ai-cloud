# 119 共享开发机：受限账户与 Rootless Docker 试点

更新：2026-12-16（上海）。**个人引擎已常驻，专用 SSH、默认容器总限额及六份离线镜像通过复核。119 的 P2.1 首页与 Worker 停机补验通过，包括 P3.1b 在内的三个隔离项目均已停止，M4 现用服务没有迁移。** 本文是试点记录，不替代 [M4 开发规范](m4-preview-ai-development-standard-v1.md) 和 [跨仓兼容矩阵](compatibility-matrix.md)。实际 SSH 目标、管理员名、主机指纹、登录凭据和镜像源地址不写进仓库。

> 开发目标和下一步以[极简落地方案](119-development-migration-v1.md)为准。本文只负责共享机操作限制与环境取证。119 上次[匿名实机回执](119-m4-ollama-channel-v1.md)为 `~/npcink/p31/P31-HANDOFF.md`；M5 离线回放不代表已登录。不再单独重跑匿名演练。`--p21` 只检查 P2.1，不能检查 P3.1；不要为了复核清理引擎。

## 其他 AI 从这里开始（2026-12-15，迁移前）

**下方为环境准备阶段快照。** 准备时开发源基线为 `npcink-ai-cloud` 的 `8f49b4b8`，不是未来迁移的版本承诺。M4 仍是 Cloud 现用开发目标，原有 `18010` 隧道、模型、监控和生产均不动。119 已有隔离候选，不承接现用流量。仅在任务涉及 119 且获准访问时做对应阶段的只读复核；不要自动开始迁移、同步代码、挂载数据、启动 Worker、连接真实 Provider、发起付费调用或切换入口。

- 先读 [AGENTS.md](../AGENTS.md) 和 [README.md](../README.md)。先确认 `master` 是否已包含本次 P2 回执；未合入时须对照本地交接提交。M5 主工作区 `.runtime/119/README.md` 和 119 用户目录 `~/npcink/README.md` 是准备阶段的快照；其中的临时分支指引不再适用。操作前核对最新授权和实机状态。
- 只从已配置的 M5 使用 `ssh -F ~/.ssh/npcink-119.conf npcink-119 '命令'`。公钥带 `restrict`，该入口适合非交互命令，不提供 PTY 或 SSH 转发。没有配置、主机指纹变化、登录失败或校验失败时停止，不能去掉校验、索取聊天密码或改用管理账户。新机器单独申请密钥，不共享私钥。
- 119 是共享主机。只在 `dxy` 家目录下操作，Docker 必须显式 `--context rootless`，不能用 sudo、系统 Docker、`docker system prune` 或未经确认的删除命令。不得修改同事的服务、全局 Docker、网络、SSH、镜像源和 `/data`。不收集环境变量、认证配置或业务正文。

### 可直接交给下一个 AI 的任务说明

> 先读 119 交接和迁移文档，按当前阶段完成只读复核，报告源版本、用户、引擎、资源限制、已有容器和镜像差异。复核失败就停下；通过只代表准备就绪，不授权迁移。不要读取密钥内容，不用管理账户，不切换 M4，不把回执中的旧版本当作本次目标。

### 首次部署前的一次性复核（历史，P2 后不再运行）

```sh
ssh -F ~/.ssh/npcink-119.conf npcink-119 'LC_ALL=C bash -seu' <<'CHECK119'
set -o pipefail
[ "$(id -un)" = dxy ] && [ "$(id -Gn)" = dxy ] || exit 1
[ ! -w /var/run/docker.sock ]
[ "$(loginctl show-user dxy -p Linger --value)" = yes ]
systemctl --user is-enabled docker.service
systemctl --user is-active docker.service
[ "$(docker context inspect rootless -f '{{.Endpoints.docker.Host}}')" = "unix:///run/user/$(id -u)/docker.sock" ]
d() { docker --context rootless "$@" </dev/null; }
[ "$(d info -f '{{.DockerRootDir}}')" = "$HOME/.local/share/docker" ]
d info -f '{{.SecurityOptions}} {{.CgroupDriver}} {{.Containers}} containers, {{.Images}} images' | grep -F 'name=rootless'
[ "$(d info -f '{{.CgroupDriver}}')" = systemd ]
[ "$(python3 -c 'import json,pathlib;print(json.loads((pathlib.Path.home()/".config/docker/daemon.json").read_text())["cgroup-parent"])')" = npcink.slice ]
[ "$(systemctl --user show npcink.slice -p CPUQuotaPerSecUSec --value)" = 8s ]
[ "$(systemctl --user show npcink.slice -p MemoryMax --value)" = 17179869184 ]
if systemctl --user is-active --quiet npcink.slice; then
  cg="/sys/fs/cgroup$(systemctl --user show npcink.slice -p ControlGroup --value)"
  [ "$(cat "$cg/cpu.max")" = '800000 100000' ]
  [ "$(cat "$cg/memory.max")" = 17179869184 ]
else
  echo 'Slice inactive: live limit check incomplete. Stop and review.' >&2
  exit 1
fi
existing=$(d ps -aq)
[ -z "$existing" ] || { echo 'Existing personal containers: stop and check ownership.'; exit 1; }
cd "$HOME/npcink/staging/base-8f49b4b8-amd64"
echo '3d3f870318976fb79ec67d747f944d8d3637b4cc6172ec05b074dc4dfda3fe6f  SHA256SUMS' | sha256sum -c -
echo 'bed626ead05fc6f0159ddc7468c495cd6dc7440e43b7b8206605214d7303ced3  ../../receipts/base-8f49b4b8-amd64.json' | sha256sum -c -
sha256sum -c SHA256SUMS
python3 - <<'PY'
import hashlib,json,pathlib,subprocess
root=pathlib.Path.home()/'npcink'
p=json.loads((root/'receipts/base-8f49b4b8-amd64.json').read_text())
if p['revision']!='8f49b4b8b60c390bf0cff1777ebe21752adbf24d' or set(p['images'])!={'uv','python','node','nginx','postgres','redis'}: raise SystemExit('Inventory mismatch')
for name,item in p['images'].items():
    with open(name+'.tar','rb') as f:
        h=hashlib.sha256()
        for chunk in iter(lambda:f.read(1048576),b''): h.update(chunk)
    if 'sha256:'+h.hexdigest()!=item['archive_sha256']: raise SystemExit('Archive mismatch: '+name)
    meta=json.loads(subprocess.check_output(['docker','--context','rootless','image','inspect',item['source']]))[0]
    if (meta['Os'],meta['Architecture'])!=('linux','amd64') or not any(x.endswith('@'+item['amd64_manifest']) for x in meta['RepoDigests']): raise SystemExit('Image mismatch: '+name)
    print(name,'linux/amd64 verified')
PY
printf '%s\n' '119 preparation checks passed; migration NOT authorized.'
CHECK119
```

### 准备时的后续事项（实际进展见迁移交接）

1. 重新核对目标分支、精确提交、Dockerfile / Compose / 锁文件和镜像摘要。已缓存是基础镜像，不含 Cloud 应用、用户数据、站点绑定和密钥。不要自动把 ECR 标签当成 Docker Hub 标签。单平台 manifest 摘要也不是多平台 index 摘要，尚未验证原 Dockerfile 能离线构建。
2. 独立设计开发专用镜像映射、依赖下载和候选隧道。模型链路、隔离测试数据、WordPress 编辑器闭环、备份恢复、回退方案、人工验收和切换各自留证。仅凭个人引擎和镜像通过检查，不得把 119 当成现用服务。
3. 如要部署，先取得该阶段授权，确认共用时间窗口、单一写入方、磁盘和构建峰值。按实际任务分配容器限额；所有常驻开发容器共用 8 CPU 时间配额、16 GiB 内存上限。不能覆盖 `cgroup_parent` 绕开限制。

## 环境准备阶段记录（非最新候选状态）

| 阶段 | 证据 | 还缺什么 |
| --- | --- | --- |
| 119 只读调查 | 本机已信任的 ED25519 指纹与实时值一致，严格校验后使用已有 SSH 密钥。实机数据见下表。 | 同事高峰负载、迁移窗口、磁盘配额及恢复能力未确认。 |
| 个人账户 | `dxy` 私有主组，家目录 `0700`，无 sudo 和宿主 Docker 权限。M5 专用密钥直连通过。 | 未测试密码登录；本轮未配置个人 SSH 转发。 |
| 用户级 Docker | 仅新增两包；用户服务常驻，两个测试容器实测共用限额。 | 未重启主机、未压测；用户级默认容器组不是整机或全账户硬配额。 |
| Cloud 候选与模型 | 仅预置公共基础镜像，无 Cloud 应用容器或业务卷。 | 独立授权后再安排开发候选、模型联调和现用服务迁移。 |
| 切换 | 未动 M4、原隧道、自动化、生产或其他项目。 | 人工验收并单独确认切换；119 候选不等于 M4 验收、CI 通过或生产发布。 |

## 119 初始现场记录（后续变化见常驻准备回执）

| 项目 | 实测与限制 |
| --- | --- |
| 主机 | Debian 12.10 / `6.1.0-32-amd64`，96 逻辑 CPU，125 GiB RAM。采样时可用 121 GiB，负载 0.25 / 0.14 / 0.10；这不是可独占配额。 |
| 存储 | `/home`、`/var/lib/docker` 和 `/` 共用 NVMe ext4，约 1.8 TiB 可用；`/data` 是另一挂载，约 1.7 TiB 可用。阵列、磁盘健康及恢复未核实，不占用平台备份目录。 |
| 共享运行时 | Engine 29.10.1、Compose v5.8.1；3 个 Compose 项目、5 个运行容器。操作后仍为 5 个运行容器，宿主 Docker 主进程及启动时刻未变。未做同事应用层验收。 |
| 网络 | 试点端口启用前重新确认没有占用或冲突。PyPI 和 npm 首页探测 HTTP 200；Docker Hub `/v2/` 两次超时，宿主已有两个镜像入口返回 401，均不证明可拉取镜像。不要复制共享认证配置。 |
| 隔离条件 | cgroup v2、systemd、用户命名空间、`dbus-user-session`、`docker-ce-rootless-extras` 已有。现有用户可见 cpu/memory/pids；`dxy` 限额另见下文常驻准备回执。 |

### 账户变更及安全边界

1. 创建前确认同名用户、组、家目录、从属 ID 记录不存在。在宿主受保护目录（root 所有、`0700`）保留账户文件的变更前副本并逐个比对。备份包含敏感系统数据，不导出、不上传，按管理员留存规则处置。
2. 用 `useradd` 创建私有主组和 `/home/dxy`，登录 shell 为 Bash。创建后核对 `passwd`、`group`、`shadow`、`gshadow`、`subuid`、`subgid`，除了新账户行，其余内容与备份一致。两种从属 ID 各 65,536 个，与已有范围不重叠。
3. `id -Gn dxy` 只有 `dxy`；管理员查询 sudo 策略明确拒绝。以该身份访问 `unix:///var/run/docker.sock` 返回权限拒绝，不能写共享 containerd socket 或宿主 Docker 数据目录，不能读 shadow 及其备份。**能运行 Compose 客户端不代表可用 Docker 引擎。**
4. 密码由操作者自行设置，本轮未读取或传递密码。不要复用聊天里出现过的密码。长期自动化优先使用经批准的个人 SSH 公钥，不复制管理账户的授权文件，不修改全机 SSH 策略。
5. 这是普通 Linux 用户，不是沙箱或仅允许运行 Docker 的受限 shell。不能加入宿主 `docker` 组、授权 `sudo docker`、放宽 socket 权限或挂载共享 socket。Rootless 不能阻止宿主管理员访问用户数据，也不会自动限制磁盘、对外访问或其他普通用户可读的文件。

## 2026-12-15：个人 Docker 安装与验收

以下是安装历史，不是日常操作步骤。管理员当时执行的账户、包管理及常驻设置不属于后续 AI 的默认权限。

### 1. 最小依赖

安装前缺少 `newuidmap`、`newgidmap`。常规 APT 模拟会连带升级 `login` 和 `passwd`。经授权，仅对本次事务指定两者原版 `1:4.13+dfsg1-1+b1`，明确指定新增两包版本 `1:4.13+dfsg1-1+deb12u2`。119 从现有 Debian bookworm 源下载约 400 kB 后再次模拟，确认清单相同后离线安装，**0 升级、2 新增、0 删除**。`dpkg --audit` 无输出，无持久 hold。以下为安装前的模拟示例，并非要求重装：

```sh
sudo -n env LC_ALL=C apt-get -s --no-install-recommends --no-remove install \
  uidmap libsubid4 "login=$(dpkg-query -W -f='${Version}' login)" \
  "passwd=$(dpkg-query -W -f='${Version}' passwd)"
```

- 已安装 `uidmap`、`libsubid4`。`uidmap` 提供系统级特权映射工具，不能当普通用户目录文件私装。RootlessKit 3.3.0 帮助标注内置 `gvisor-tap-vsock` 为实验性，本轮确认实际选用该驱动；基本网络通过，长期稳定性未验证。
- 备选：若备用网络驱动不适用，另行审批 `slirp4netns`、`libslirp0`、`libglib2.0-0`。两项合并模拟 0 升级、5 新增、0 删除。不要自动扩包。
- 执行前重查已安装版本、APT 来源、事务清单和维护窗口；任何升级、移除、额外包、共享服务重启、策略修改或签名错误均停止。不可为通过检查修改系统 Docker、内核参数、全局委派或防火墙。

### 2. 验证个人引擎

**双引擎的理由**：共享 Docker API 的管理员权限并不按 Compose 项目隔离。个人引擎使用独立的 Unix socket、镜像、卷、构建缓存和用户服务，避免个人命令直接管理同事的容器。两套引擎共享内核与物理资源，不是运行两台虚拟机；同一基础镜像可能各占一份磁盘。用户态网络会增加转发工作，不能根据空载推算 Cloud 吞吐。

通过 `systemd-run --uid=dxy --gid=dxy -p PAMName=login` 取得独立用户会话，确认无既有个人 Docker 配置冲突后执行 `dockerd-rootless-setuptool.sh check` 和 `install`，未用 `--force`。[Rootless 安装说明](https://docs.docker.com/engine/security/rootless/)。实际用户服务为 `~/.config/systemd/user/docker.service`，已 enable，默认 context 为 `rootless`，数据目录 `~/.local/share/docker`。未改全局 Docker、SSH、内核、镜像源或同事的 Compose 配置。

初装时的身份与权限检查记录。日常复核仅使用本文顶部的只读流程，不连接宿主 Docker：

```sh
id -Gn
systemctl --user is-active docker.service
docker context inspect rootless --format '{{.Endpoints.docker.Host}}'
docker --context rootless info --format '{{.SecurityOptions}} {{.DockerRootDir}} {{.CgroupDriver}}'
test ! -w /var/run/docker.sock
```

| 检查 | 119 实测结果 |
| --- | --- |
| 服务及权限 | Engine 29.10.1、RootlessKit 3.3.0、Compose v5.8.1、`overlayfs`、systemd cgroup v2。安全选项含 `rootless`，socket 为 `/run/user/$(id -u)/docker.sock`，上级目录 `0700`。宿主 socket 仍拒绝访问，sudo 策略仍拒绝。 |
| 初装会话生命周期（启用常驻前） | 不同 PAM 会话下引擎进程变化，个人 context 和镜像保留。最后退出后 个人 systemd 用户服务 为 inactive，`Linger=no`，故不能把它用作无人值守服务。未做主机重启测试。 |
| 镜像获取 | 119 拉取 `busybox:1.37.0` 时 Docker Hub 连接被重置；M5 的 Docker Hub 探测超时。M5 从 Alpine 官方 HTTPS 下载 `alpine-minirootfs-3.22.8-x86_64.tar.gz` 并对照官方 SHA-256，SSH 传入后复核相同摘要，再由 `dxy` 导入为临时 `linux/amd64` 本地镜像。此方式验证引擎，不是拉取 OCI 镜像成功。 |
| 构建及运行 | 本地镜像作为基础，BuildKit `--network=none` 构建、非 root 容器读回构建文件成功。Compose 运行只读根文件系统、无额外能力的 HTTP 测试服务；另一个容器按服务名访问 200，宿主仅回环监听并读回相同正文。容器内 DNS 和 npm HTTPS 200。 |
| 限额 | 容器实际 `cpu.max=50000 100000`、`memory.max=134217728`、`pids.max=64`，对应 0.5 个 CPU、128 MiB、64 个任务。仅针对测试容器，不代表设置了整个账户上限。 |
| 空载开销 | 无容器、无镜像、独立会话，读取用户 `docker.service` cgroup `cpu.stat` 和 `memory.current`，20.01 秒累计 0.019775 CPU 秒，约单核 0.099%；内存 137.25–139.60 MiB，平均 138.45 MiB。不是与宿主引擎的对照测试，不含业务容器。 |
| 初装清理与复核（预置镜像前） | 临时容器、镜像、项目网络、端口、临时文件均已移除。个人卷 0，保留个人构建缓存 3.672 MB，个人 Docker 数据目录约 13 MiB。共享 Docker 和 containerd 主进程及启动时刻未变，3 个项目、5 个运行容器 ID 集合摘要一致；未做同事应用功能测试。 |

后续操作始终指定 `docker --context rootless`，若 socket、目录或账户不符即停止，不回退到宿主。撤销个人引擎需另行确认；先检查个人数据及服务，再由 `dxy` 用 `dockerd-rootless-setuptool.sh uninstall` 卸载用户服务，不删除数据目录，不对共享引擎做清理。

## 2026-12-15：常驻准备回执

### 登录和资源隔离

- M5 独立 SSH 配置 `~/.ssh/npcink-119.conf`，专用 Ed25519 身份仅本机保管、权限 `0600`。未修改原 `~/.ssh/config`。远端新建 `~/.ssh`（`0700`）与 `authorized_keys`（`0600`），只添加本次专用公钥。`restrict` 不等于只读 shell；会话可执行 `dxy` 的普通命令，不能共享该身份。
- 仅对 `dxy` 启用 `loginctl enable-linger`。个人 Docker 已 `enabled`，在个人配置变更时确认无容器后仅重启个人引擎。退出全部登录会话后查得 `State=lingering`、`Sessions=`、`Linger=yes`，个人主进程未变。未做硬件重启试验。
- 新建 `~/.config/systemd/user/npcink.slice`（`CPUQuota=800%`，`MemoryMax=16G`）和 `~/.config/docker/daemon.json`（`cgroup-parent` 为 `npcink.slice`）；不是 `/etc/docker/daemon.json`。两份文件先通过 `systemd-analyze --user verify` 和 `dockerd --validate`。用本机 BusyBox 组装的临时镜像启动两个无网络的非 root Compose 探针，各自 `/proc/<pid>/cgroup` 落入同一 `npcink.slice` 的两个子 scope。父级 `cpu.max=800000 100000`、`memory.max=17179869184`，不是每容器 8 CPU / 16 GiB，也不代表独占。未覆盖个人 shell、守护进程、独立构建器或显式换组的任务。
- 两个探针及临时镜像已移除。对比本轮前后宿主 Docker 和 containerd 的 PID 和启动时刻未变，3 个项目、5 个运行容器的 ID 集合摘要一致，TCP 监听集合无新增。没有做同事应用验收；未改 M4、本机 WordPress、隧道、自动化、生产或共享引擎配置。

### 离线基础镜像（不是业务快照）

基线见 [开发 Compose](../docker-compose.dev.yml)、[后端构建文件](../Dockerfile) 和 [前端开发构建文件](../frontend/Dockerfile.dev)。119 Docker Hub 连接重置，GHCR 直接拉取在限定时间内未完成。M5 通过 HTTPS 从 GHCR 和 ECR Public 拉取索引，选择 linux/amd64，按摘要核对平台 manifest、config 和每个 layer，组装单平台 OCI 归档。两端核对归档 SHA-256，使用 `docker --context rootless load` 导入，不运行镜像、不改写项目引用。未改共享镜像源。

| 已导入引用 | 来源检查 | amd64 manifest 前 12 位 |
| --- | --- | --- |
| `ghcr.io/astral-sh/uv:0.12.10` | 与仓库固定索引摘要相符 | `34c0f9a55abe` |
| `public.ecr.aws/docker/library/python:3.15.2-alpine3.24` | 与仓库固定索引摘要相符 | `a943ed02f4e2` |
| `public.ecr.aws/docker/library/node:22-alpine` | 按开发标签获取的快照 | `ffa7e4953a77` |
| `public.ecr.aws/docker/library/postgres:16-alpine` | 按开发标签获取的快照 | `5d522d058681` |
| `public.ecr.aws/docker/library/redis:7-alpine` | 按开发标签获取的快照 | `e4ee3e03ce8f` |
| `public.ecr.aws/docker/library/nginx:1.27-alpine` | 按开发标签获取的快照 | `62223d644fa2` |

- 119 `~/npcink/staging/base-8f49b4b8-amd64/` 内含六个 tar 与 `SHA256SUMS`，合计归档 260,782,080 字节。`~/npcink/receipts/base-8f49b4b8-amd64.json` 含来源、索引、平台 manifest、配置摘要、归档哈希和大小。不可在此目录放密码或客户数据。准备结束时 `docker system df` 报告个人镜像约 951.6 MB，容器和卷均为 0。
- 后续刷新要按新提交复核，放在独立新版本目录，先确认旧标签是否被占用，勿直接覆盖。ECR 标签不能代替对 Docker Hub 同名镜像的同一性验证。摘要检查不是发布者签名或漏洞评估。不要为了离线构建移除 Dockerfile 摘要锁定；还需验证 BuildKit 解析、依赖包下载和真正的应用构建。

### 回退边界（未执行）

撤销任何准备项须另行确认。先核对当前会话、作业、用户文件和新增数据，保留恢复副本。公钥撤销按指纹匹配单行，保留其他记录；需要管理权限时交由授权管理员。关闭 linger 只针对 `dxy`。若撤销限额，先确认个人引擎空闲、文件与本次一致，再移除本次新增的父组设置及 slice，重载用户单元，仅重启个人服务。镜像按回执确认引用、摘要和使用者，未授权不清理。不得对宿主执行全局清理。

## 原规划：隔离 Cloud 候选和模型（P2.1 已补验，模型未接入）

- M5 保留 Git、WordPress、Addon、Toolbox、轻量检查及人工验收。119 先仅一套独立候选；目标为 API、前端、Nginx、PostgreSQL、Redis 和三个 Worker。已设置默认容器组上限；NVMe 150 GiB 仅为预算建议，并未设置磁盘限额。构建缓存、日志、临时任务也要核算。重型测试、临时 WordPress 和 Eval Lab 后置。
- 独立项目名、镜像标签、网络、卷、开发密钥、脱敏数据。禁止导入生产或现有 M4 凭据、复制真实队列或双跑回调。数据库与 Redis 仅在容器网络可达，P2 代理不发布端口，后续优先私有 socket，回环加认证仅作备选；共享主机的回环不等同于个人私有网络，仍需认证。使用空闲的独立本机 SSH 隧道端口，校验 Host、Origin、Portal 跳转与回调，不抢占 `18010`。
- 按顺序验证 amd64 构建、空库迁移、健康检查、Admin/Portal 登录、Worker、PC 浏览器及重启恢复。M4 原生 Ollama 通过受控、限来源且经过认证的通道接入。分别从 API 和 Worker 验证，不把宿主回环地址当成容器可达地址，不向全网暴露模型端口。
- 用开发样本核对标题、摘要、选区改写及既有向量链路，按 `run_id` 关联执行和错误证据，测试离线和超时，不让失败自动触发付费调用。WordPress 仍负责审阅、采纳和保存。记录源版本、测试范围、性能、失败项及人工验收，不含客户正文和令牌。

## 相关文件与回退

| 文件 | 试点检查点 |
| --- | --- |
| [基础 Compose](../docker-compose.dev.yml)、[M4 覆盖层](../docker-compose.m4-preview.yml) | 资源、回环端口、数据卷、镜像标签、浏览器来源。不能原样当共享主机配置。 |
| M4 预览脚本 (`384d3ac6:scripts/m4-preview.sh`)、[开发流程](m4-preview-development-v1.md) | macOS 路径和 `launchctl` 绑定；不要仅替换 SSH 目标。 |
| 模型连接 (`384d3ac6:scripts/configure_m4_ollama_preview.py`)、[向量契约](../app/domain/site_knowledge/vector_profile_contract.py) | 两处均依赖 `host.docker.internal:11434`，迁移后需分别验证，不改正式 Provider 边界。 |
| [隧道对齐规范](m4-preview-target-alignment-standard-v1.md)、[兼容矩阵](compatibility-matrix.md) | 人工确认切换后才调整默认目标、回退路径、监测和文档。 |

当前无需回切：M4 仍为开发目标。若撤销账户，管理员先核对身份、活动会话、从属 ID 和新数据，再按授权只撤销该账户；不得把整套账户文件覆盖回共享主机。若撤销整个个人运行环境，先确认个人项目和会话、停相关用户服务并保留数据；系统包需复查反向依赖并单独批准才能移除。禁止全局 prune、重启共享 Docker 或删除他人卷。

正式切换前另行备份并验证恢复，明确唯一写入方；建议保留原 M4 环境 7–14 天。若需回退，先停止 119 候选写入，核对增量数据，恢复原 M4 隧道和开发连接，重新检查健康、登录、编辑器闭环。生产不在本试点内。
