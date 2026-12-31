# 远程服务器会话接入教程

TokenBar 通过统一的 **远程来源（Remote Sources）** 接口接入任意远程服务器——无论是阿里云、腾讯云、AWS、GCP、公司内网 GPU 机、NAS、Docker/WSL，还是另一台个人 Mac。

接入后，你可以为每台服务器设置**自定义名称**（例如「公司 GPU 机」「阿里云开发机」「GCP 历史」）。主面板顶部下拉框一点即可切换 **全部来源 / 仅本机 / 任意自定义来源**，展开「会话」排行时会按来源名称区分远端会话。

## 隐私与离线说明

- 远端同步只输出匿名事件哈希、会话哈希、时间戳、智能体标识、模型名与 4 项 Token 计数（普通输入、输出、缓存读取、缓存写入），**不会**上传对话正文、提示词、回复、本地文件路径、用户名或主机名。
- 本机连接配置保存在本地 `usage.sqlite` 以便同步。通用快照仅展示 HTTP 协议、主机与端口或 SSH 主机，以及归类后的同步错误。完整地址、远程 Python 命令和私钥路径在编辑时按需读取，读取成功后才能测试或保存。
- HTTP Bearer 令牌**不以明文存入 `usage.sqlite`**：macOS 存入系统钥匙串（Keychain），Windows 使用 DPAPI 加密后写入独立文件 `remote_secrets.json`（Linux 使用 `0600` 权限的 `remote_secrets.json`），并与来源 origin 强绑定。
- 同步后的记录缓存在本机 `usage.sqlite` 中。服务器关机或断网时仍可查看历史，切换统计时区也能离线重新换日。
- 远程来源默认以 `remote_agent.py` 导出（纯 Python 3.9+ 标准库，零第三方依赖），同步支持 Claude Code、Codex、OpenCode、Antigravity、Gemini CLI、GitHub Copilot、CodeBuddy、WorkBuddy、Qoder CLI（国内版和国际版）、Grok Build、ZCode CLI、MiniMax Code、Muse、Mistral Vibe、Pi、OMP、OpenClaw 和 Kimi。工具检测结果和账户额度仅在本机设置中显示。
- 若服务器上存在额外 Antigravity 日志目录，可通过环境变量 `TOKENBAR_AGY_DIR` 指定本机绝对路径（不支持网络路径或 `sources.json`）。

---

## 方式一：SSH 拉取（推荐 · 免安装、免开端口）

适合所有已经能通过 SSH 免密登录的 Linux / macOS 服务器或跳板机。TokenBar 会直接把内置的 `remote_agent.py` 通过 SSH 标准输入交给 `python3 -I -B -`（隔离模式、禁用字节码缓存、禁用 TTY）在远端只读执行，无需在服务器上常驻进程或开放防火墙端口。

### 1. 确认免密登录与 Python 版本

在本机终端测试（将 `dev@your-server` 换成你的用户与主机，或 `~/.ssh/config` 中的别名）：

```sh
ssh -o BatchMode=yes dev@your-server python3 --version
```

确保返回 `Python 3.9` 或更高版本，且无需交互输入密码或二次确认指纹。

### 2. 在 TokenBar 中添加

1. 打开 TokenBar → **设置** → **远程来源** → **管理** → **+ 添加**。
2. **自定义名称**：填写方便辨识的名字，例如 `公司 GPU 机`。
3. **接入方式**：选择 **SSH 拉取**。
4. 填写 **SSH 目标**（`dev@your-server` 或 `~/.ssh/config` 别名）、可选端口（留空沿用 SSH 配置，填写需为 `1–65535`）、远程 Python 命令（默认 `python3`，仅支持命令名或 POSIX 绝对路径）及可选私钥路径。
5. 点击 **测试连接** 确认读取到的记录数与智能体列表。
6. 点击 **保存并同步**。

> 提示：若服务器位于跳板机后，可在 `~/.ssh/config` 中配置 `ProxyJump`，然后直接填写该 `Host` 别名即可。

---

## 方式二：HTTP(S) 接口（适合公网、内网 API 或自建采集服务）

适合多台本机电脑共享查看同一台服务器、无法直接 SSH 连接的环境，或你希望把第三方服务接入 TokenBar 的场景。

### 1. 在服务器上启动 `remote_agent.py`

将仓库或安装包中的 `remote_agent.py` 复制到服务器后运行：

```sh
# 生成随机令牌并仅监听本机回环地址（配合 Nginx/Caddy 反代 HTTPS 或 Tailscale 使用）
TOKENBAR_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
echo "保存你的令牌: $TOKENBAR_TOKEN"
TOKENBAR_TOKEN="$TOKENBAR_TOKEN" python3 remote_agent.py --serve --host 127.0.0.1 --port 8765
```

如需让局域网 / Tailscale 访问，可把 `--host` 改为内网 IP 或 `0.0.0.0`：**非回环监听默认强制要求设置 `TOKENBAR_TOKEN` 环境变量**（避免令牌出现在命令行进程列表中），否则服务拒绝启动；强烈建议通过 HTTPS 反代或 Tailscale 保护传输。如在完全隔离环境确需跳过鉴权，必须显式附加 `--allow-unauthenticated`。

### 2. 可选：systemd 守护进程示例

`/etc/systemd/system/tokenbar-remote.service`：

```ini
[Unit]
Description=TokenBar Remote Usage Endpoint
After=network.target

[Service]
Type=simple
User=dev
Environment=TOKENBAR_TOKEN=替换为你的随机令牌
ExecStart=/usr/bin/python3 /home/dev/tokenbar/remote_agent.py --serve --host 127.0.0.1 --port 8765
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
```

启用并检查：

```sh
sudo systemctl daemon-reload
sudo systemctl enable --now tokenbar-remote
curl -H "Authorization: Bearer 替换为你的随机令牌" http://127.0.0.1:8765/v1/health
```

### 3. 在 TokenBar 中添加

1. 打开 **设置** → **远程来源** → **+ 添加**。
2. **自定义名称**：例如 `阿里云开发机`。
3. **接入方式**：选择 **HTTP 接口**。
4. 填写接口地址（例如 `https://usage.example.com/v1/usage`）与可选 **Bearer 令牌**。
5. 点击 **测试连接** → **保存并同步**。

> 安全规则：
> - 客户端**拒绝所有 HTTP 自动重定向**，请填写最终接口地址。
> - 公网接口携带 Bearer 令牌时**必须使用 HTTPS**；本机回环（`localhost` / `127.0.0.1` / `::1`）直接放行；内网（RFC1918 / 链路本地 / IPv6 ULA）与 Tailscale（`100.64.0.0/10`）明文 HTTP 携带令牌需显式勾选「允许内网 / Tailscale 明文 HTTP 传输令牌」。
> - 编辑已有 HTTP 来源时，令牌输入框留空仅在**同 origin** 下保留原令牌；修改主机、端口或协议时必须重新输入令牌或勾选「清除已保存的令牌」。

---

## 方式三：离线 JSON 快照导入（适合隔离网络或历史归档）

### 两台运行 TokenBar 的电脑对账

先刷新各自的看板，再在每台电脑上运行对应命令。设备快照包含最近一次采集的本机 CC Switch 历史和去重后的日志增量，保留原始日期、时间戳、匿名会话和请求数。它会生成随机设备标识供下次更新使用，不包含远程来源、项目名、定价或连接配置。

```sh
# macOS，在应用的 Contents/Resources 目录运行
/usr/bin/python3 -IB remote.py export-local > ~/mac-device.json
```

```bat
:: Windows，在便携包目录使用 cmd.exe 运行
runtime\python.exe -IB runtime\remote.py export-local > "%USERPROFILE%\windows-device.json"
```

在对端「设置 → 远程来源」停用同一台机器的旧日志来源，再导入设备快照。再次导入同一设备会整份替换，重复导入不会累加。独立的 GCP 等来源需要分别接入两端。查看「全部来源」时，两端应选择相同的统计时区、时段和智能体筛选。默认情况下，后续新增用量需要重新交换快照。

### 可选的 Orca 双向自动同步

仓库根目录的 `orca_sync.py` 支持已互相导入设备快照的 Mac 和 Windows。它使用已配对的 Orca 终端，每轮在指定的 Windows 工作区短暂打开一个专用终端。两边按每 512 条一组核对缓存，传输变化的记录并验证完整性，复用原来源。其他来源和价格偏好保持独立。压缩后的匿名用量可能出现在 Orca 终端记录中，仅限自己信任的设备和工作区使用。

Mac 的用户级 LaunchAgent 每 5 分钟检查一次，要求 Mac 已登录、处于唤醒状态且两端 Orca 可连接。同步只读各自的本机采集缓存，TokenBar 退出后该端的新用量需要等应用重新采集。看板在自身下一轮刷新时显示更新。断线时保留已有缓存，下次运行继续对账。如果传输中断时仅一端完成写入，下次会补齐另一端。

**安装位置与配置**

1. Mac 应用安装在 `~/Applications/TokenBar.app`，Windows 应用安装在 `%LOCALAPPDATA%\Programs\TokenBar`。在两端各自的数据目录（Mac 为 `~/Library/Application Support/TokenBar`，Windows 为 `%LOCALAPPDATA%\TokenBar`）创建 `OrcaSync` 子目录，放入相同的 `orca_sync.py`。
2. 各自创建 `OrcaSync/config.json`，字段 `device` 为本机设备 ID（`usage.sqlite` 中的 `SELECT value FROM meta WHERE key='device_id'`），`peer` 为对端 ID（按来源名从 `remote_device_snapshots` 和 `remote_sources` 关联查询）。Mac 还需填写 `orca`（Orca CLI 绝对路径）、`environment`（配对的 Windows 环境 ID）和 `worktree`（目标工作区完整的 `id:` 选择器）。请勿将本机配置提交到仓库。
3. 在 Mac 的 `~/Library/LaunchAgents/org.tokenbar.orca-sync.plist` 配置 `Label` 为 `org.tokenbar.orca-sync`、`RunAtLoad` 为 true、`StartInterval` 为 300，`ProgramArguments` 依次为 `/usr/bin/python3`、`-IB` 和脚本的绝对路径。用下方恢复命令加载。

**运行状态与暂停**

两端的 `OrcaSync/status.json` 记录最近一次运行结果和时间。Mac 的 `state` 为 `ok` 表示双方完成本轮核对，`retry` 表示下一轮重试。没有变化时不重写快照，因此来源卡片上的导入时间可以早于最近一次成功核对时间。停用任一端对应的设备快照会阻止后续交换。要停止定时唤起终端，在 Mac 暂停 LaunchAgent。

```sh
# 暂停
launchctl bootout "gui/$(id -u)/org.tokenbar.orca-sync"
# 恢复
launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/org.tokenbar.orca-sync.plist"
```

### 只有智能体日志的服务器

在服务器上导出一次快照文件：

```sh
python3 remote_agent.py --output snapshot.json
```

也可以直接通过 SSH 重定向到本机文件：

```sh
ssh dev@your-server 'python3 -' < remote_agent.py > snapshot.json
```

然后在 TokenBar 中导入：

- **图形界面**：打开 **设置** → **远程来源** → **导入快照**，输入自定义名称并选择 `snapshot.json`。后续可在同一来源卡片上点击 **导入** 增量合并新快照。
- **命令行**（macOS / Linux 或 Windows）：
  ```sh
  # macOS
  /usr/bin/python3 -I /path/to/remote.py import --name "旧云主机归档" --file snapshot.json

  # Windows（便携包目录 CMD）
  runtime\python.exe -IB runtime\remote.py import --name "旧云主机归档" --file snapshot.json
  ```

---

## 查看、切换与重命名

- 配置至少一个启用的远程来源后，主面板顶部会出现来源选择器：**全部来源** / **仅本机** / 所有已启用的自定义名称。
- **全部来源**模式下，概览下方会显示本机与远程分项（悬停多来源汇总可查看每台服务器的独立消耗）；如果当前时段远程消耗为 0，可点击 **看全部历史** 快速展开。
- 展开明细并切换到 **会话** 排行后，远端会话会显示 `来源名 · 智能体 · 会话哈希`。
- 在 **设置 → 远程来源** 中可随时 **编辑** 自定义名称、**启用/停用**、**手动同步** 或两步确认 **删除**。

**多机总览** 位于远程来源列表顶部，启用至少一个 SSH 或 HTTP(S) 来源后显示。它只读取本机缓存，按统计时区汇总每个已启用在线来源的今日 Token，包含全部智能体，独立于看板筛选。尚无缓存且从未完整同步时显示「—」，完整同步后当日无用量显示 0。

「最近成功」记录上次完整同步，「最近尝试」也包含失败和局部异常。局部异常时，有效记录仍可入账。距上次完整同步满 24 小时会标注「过期」。状态反映最近一次同步结果，服务器当前是否在线需通过测试连接确认。

---

## 自定义第三方接口协议（`tokenbar.remote.v1`）

如果你使用其他云平台或自研脚本，只需提供一个返回 UTF-8 JSON（`GET`）的接口或快照文件即可。TokenBar 同时兼容**紧凑字典格式**与**对象数组格式**。

### 接口端点约定

- 健康检查（可选）：`GET /v1/health` → `{"ok": true, "schema": "tokenbar.remote.v1"}`
- 用量接口：`GET /v1/usage`（可选支持 `?since=<unix_ts>` 与 `Accept-Encoding: gzip`）
- 鉴权（可选）：请求头 `Authorization: Bearer <token>`

### 格式 A：紧凑字典格式（`remote_agent.py` 默认输出）

```json
{
  "schema": "tokenbar.remote.v1",
  "generated_at": 1767000000,
  "events": {
    "a1b2c3d4e5f60718": [1767000000, "0123456789abcdef", "claude-sonnet-4-6", 1200, 350, 800, 0, "claude"]
  }
}
```

数组顺序：`[unix_timestamp, session_id_or_hash, model, input, output, cache_read, cache_write, agent]`。

### 格式 B：对象数组格式（便于自建脚本生成）

```json
{
  "schema": "tokenbar.remote.v1",
  "events": [
    {
      "id": "req-001",
      "timestamp": "2026-12-29T10:30:00Z",
      "session": "session-alpha",
      "agent": "codex",
      "model": "gpt-5.6-luna",
      "input": 1200,
      "output": 350,
      "cache_read": 800,
      "cache_write": 0
    }
  ]
}
```

字段兼容说明：
- 对象数组格式中每条事件**必须提供非空且稳定的 `id` 字段**（禁止省略或依赖数组下标）；`session` 可选，缺失时在会话榜归入「会话未知」。
- `id` 与 `session` 可传原始字符串，TokenBar 入库时会自动做 SHA-256 前 16 位哈希。
- 字段别名兼容：`agent`/`app`、`timestamp`/`t`（ISO 8601 或 Unix 秒/毫秒）、`session`/`sid`、`input`/`input_tokens`、`output`/`output_tokens`、`cache_read`/`cache_read_tokens`、`cache_write`/`cache_write_tokens`。
- `schema` 字段若提供则必须为 `tokenbar.remote.v1`。

使用 `curl` 自检接口：

```sh
curl -sS -H "Authorization: Bearer YOUR_TOKEN" https://your-server.example/v1/usage | python3 -m json.tool | head -n 30
```

---

## 旧版 GCP 数据自动迁移

升级到本版本后，第一次读取 `usage.sqlite` 时，如果检测到旧版 `gcp_cache` 或 `gcp_remote` 表中有数据，TokenBar 会**一次性**自动迁移为名为 `GCP 历史`（ID: `legacy-gcp`）的离线快照来源。

- 迁移不会删除旧表，便于回滚。
- 迁移完成后你可以自由 **重命名**、**停用** 或 **删除** 该来源，删除后不会再次自动迁移。

---

## 常见问题排查

- **SSH 认证失败**：确保本机已用 `ssh-copy-id` 配置免密登录，或在设置中填写正确的私钥路径。TokenBar 固定使用 `BatchMode=yes`，不会弹出密码输入框。
- **SSH 主机指纹校验失败**：先在终端手动执行一次 `ssh user@host` 确认指纹并写入 `known_hosts`。
- **远程未找到 Python**：服务器若使用 conda / pyenv / 非默认路径，在 **远程 Python 命令** 中填写绝对路径（如 `/usr/local/bin/python3.11`）。
- **HTTP 返回 401/403**：核对 `TOKENBAR_TOKEN` 与 TokenBar 中填写的 Bearer 令牌是否一致（无需手工输入 `Bearer ` 前缀）。
- **TLS 证书校验失败**：确认反代证书链完整且域名匹配；内网自签证书建议改用 SSH 拉取或 Tailscale。
- **同步后没看到数据**：检查「设置 → 统计智能体」是否排除了对应智能体，以及主面板时段是否选了「全部」或对应日期。
