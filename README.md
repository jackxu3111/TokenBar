<p align="center"><img src="Assets/TokenBar.png" width="116" alt="TokenBar 蓝水晶代币"></p>

# TokenBar

**macOS 菜单栏与 Windows 系统托盘里的 AI 用量看板。** 读取本地智能体日志，查看今日 Token、API 等价费用、53 周热力图和模型排行。无需代理或 API 密钥。

[下载发行包](https://github.com/jackxu3111/TokenBar/releases) · [MIT 许可](LICENSE) · [第三方声明](NOTICE.md)

## 快速开始

- macOS 15 及以上的 Apple Silicon Mac 可用本地签名构建。需安装 Apple Command Line Tools 提供的 Python 3.9+，应用未做 Apple 公证。也可以使用下文的构建脚本。
- Windows 10/11 x64 使用 .NET Framework 4.8。解压整个 TokenBar-win-x64.zip 后运行 TokenBar.exe。保留同目录的 runtime 和 collect.py。便携包未做代码签名。
- 首次启动会扫描支持的本机日志和可选的 CC Switch 数据库。有些机器只保留云端记录，没有本机用量时看板将显示零。金额是基于本地单价的估算，无法从名称判断的模型默认使用统一价。

## Windows 使用与构建

新版使用 WPF 绘制与 Mac 相同的白玻璃面板和蓝色热力图。悬停托盘图标约 180 毫秒展开，移出约 350 毫秒收起。单击打开后可继续操作，右键可打开设置或退出。Windows 任务栏在底部时，动画从下方向上滑出。系统无法启用模糊或处于高对比度时会使用实色背景。

- 从顶部拖动智能体图标，点击图标筛选。设置支持自动识别、手动多选、透明度、计数方式、登录自启及可搜索的 IANA 时区。Windows 托盘仅提供图标和提示，勾选「悬浮」可常驻显示今日 Token 或费用，拖动小窗可调整位置。
- 热力图可切换 Token 和费用。点击日期筛选，展开明细后可按项目、智能体、模型、会话查看排行，并切换按 Token 或 API 估值排序。点击项目行进入该项目视图：53 周热力图和各维度排行均只看该项目，可再下钻智能体的模型分布，顶部胶囊一键返回项目榜。模型定价页以美元录入，可预览人民币换算。汇率来自 Frankfurter。
- 项目归属按日志中的工作目录推导：能确认 Git 仓库的标记为 Git 仓库（跨 worktree 合并），否则按启动目录标记为工作目录（可能对应多个项目），无目录信息的早期汇总或历史记录归入「未归类」（固定排在项目榜末尾）。同名项目以短码消歧。
- 项目榜图标统一：已置顶为蓝色实心图钉，其他项目为文件夹，未归类为灰色空心圆。右键具体项目可置顶到顶部、上移/下移、自定义名称或恢复原名；「设置 → 项目管理」可搜索、改名、清空置顶与全部恢复原名。该页底部「记住自动识别的目录名」可选「记住」或「不保留并清除」。
- 数据及设置保存在 `%LOCALAPPDATA%/TokenBar`。程序会读取旧版 options.json 和 prices.json。关闭后可删除缓存目录。升级时要解压到新文件夹，保留所有文件和子目录。
- 已导入 GCP 快照时顶部显示来源切换。在包目录的 CMD 中执行 `runtime\python.exe -IB runtime\import_gcp.py < snapshot.json` 可导入由 gcp_export.py 生成的统计快照。无需上传会话或复制 SSH 凭据。

从源码构建需 Python 3.10+、.NET SDK 8+ 和网络连接。运行 `python Windows/build.py`，输出 build/TokenBar-win-x64.zip。脚本下载并校验固定版本的 Python 嵌入包、tzdata 和编译引用，支持在 Mac 交叉构建。Windows 上运行 `python Windows/smoke.py` 可用临时目录及模拟会话验证采集和窗体初始化，并生成九张仅含模拟数据的界面预览（含项目榜、项目置顶与项目管理）。运行 `swift Assets/windows-icons.swift` 可在 macOS 上重新导出 Windows 所需的图标。

## macOS 交互

macOS 菜单栏本机用量看板。悬停在菜单栏水晶代币或用量数字上约 180 毫秒自动展开，离开图标和看板约 0.35 秒后收起。默认展示概览与热力图。点「展开用量明细」显示排行和底部操作。面板从菜单栏下滑并轻微回弹，收起时向上淡出。开启系统「减少动态效果」后仅淡入淡出。直接点击也能打开，再次点击或点击外部关闭。定价页编辑时不会因移出而收起。默认显示近七个自然日。顶部默认显示今日 Token，可在设置中改为今日 API 估值，跟随当前币种。每两分钟、面板展开后和手动刷新时读取数据。用量统计在本机完成。仅汇率更新请求 Frankfurter 的公开 USD/CNY 接口，不上传用量、模型或对话。看板底部可开关「登录时自动启动」，状态与 macOS 登录项同步。若提示需要批准，点击「前往允许」。

面板保持浅色白玻璃外观，蓝色强调用量和筛选状态。macOS 26 及以上使用原生玻璃效果，旧版使用背景模糊。开启「减少透明度」时显示实色底。

## 使用

- 统计时区默认北京时间（Asia/Shanghai）。在设置中可跟随系统或搜索城市，按当地午夜换日，自动适配夏令时。菜单栏按当前来源与设置中选定的智能体合计，不随看板临时选中的单个图标和历史日期变化。按当前参考单价估算费用。

- 「设置 → 计数方式」默认沿用英文 K / M / B。中文模式按万、亿显示 Token 和用量记录，最多保留两位小数。悬停总量及排行仍能查看完整数字。金额和单价不受影响。

- 按住顶部智能体图标左右拖动，其他图标自动让位，蓝色占位框表示松手后的落点。松手自动保存。「全部」固定在左边。隐藏图标保留原位，设置页可恢复默认顺序。
- 在「仅本机」和「全部来源」之间切换时保留可用的智能体和日期。概览分项按选中时段计算，若当期 GCP 为零，可点「看全部历史」查看合计。热力图始终覆盖近 53 周。

- 点击右上角「设置」调节白色玻璃透明度（20% 至 80%，默认 56%）。系统「减少透明度」优先。
- 「自动识别」每次刷新检查支持的日志路径和 OpenCode 数据库，同时保留历史与 GCP 用量。日志存在不代表应用仍在运行或已安装。「仅选本机日志」会把当前检测到的智能体设为手动选择，来源筛选仍单独生效。
- 手动模式可多选、全选或清空，立即保存。菜单栏今日总量、看板、排行和定价列表仅使用所选智能体的数据。顶部图标可继续临时细分，「全部」表示所选范围内全部。选择只影响统计，不删除记录，也不停止后台采集。

- 在「用量概览」切换美元和人民币，自动记住选择。所有历史金额使用同一份最新参考汇率，模型单价始终以美元录入和保存，人民币模式提供换算预览。
- [Frankfurter](https://api.frankfurter.dev/v2/rate/USD/CNY) 报价每 6 小时检查一次，也可以点击刷新。人民币模式下方显示汇率及报价日期。失败时使用缓存并约 10 分钟后重试，首次无缓存时明确显示美元。

- 热力图覆盖最近 53 个自然周。悬停查看数字，点选某日，再点一次取消。颜色按当前智能体非零日期的十分位数划分。
- 排行默认按 Token 降序，点击表头 `Token` 或 `API 估值` 可切换排序依据，项目榜中「未归类」始终沉底。分段控件在项目、智能体、模型、会话之间切换，日期和智能体筛选同时生效。点击项目行后展示该项目的独立 53 周热力图与内部拆解（底部托盘或菜单栏今日合计保持全局不变）。会话只展示匿名标识，早期汇总缺少会话 ID。
- Git 仓库与工作目录区分展示：Git 仓库按仓库根目录/远端标识归并，工作目录按启动目录统计（同一目录可能承载多个项目），无目录线索的记录归入未归类。底部状态行显示已识别项目数与已归类 Token 占比。
- 项目榜可右键具体项目：置顶到顶部 / 取消置顶、上移一位 / 下移一位、自定义名称…、恢复原名。已置顶项目按自定义顺序排在普通项目之前，普通项目仍按 Token 或 API 估值排序，未归类始终沉底；项目图标统一为文件夹，已置顶为蓝色实心图钉。「设置 → 项目管理」可搜索并管理所有项目的自命名与置顶顺序。设置中的「记住自动识别的目录名」用「记住 / 不保留并清除」控制是否缓存自动识别的文件夹名。
- 设置价格中可按普通输入、输出、缓存读取、缓存写入填写每百万 Token 的美元单价。点保存后重算历史。自定义价优先，其次为 CC Switch 本地参考价，最后是可选统一价。未定价的 Token 在总量中保留，金额标星。相同模型跨供应商合并，移除 Free 后缀，DeepSeek V4.1 Flash 的地区和日期版本共用基础价。估值未考虑阶梯价、套餐或实际优惠。
- 缓存命中率为读取缓存占全部输入的比例。不同工具的用量记录粒度可能为请求、消息或轮次。

## 数据边界与隐私

原始对话留在本机，统计缓存中包含模型、哈希标识及用量。分享截图时请留意项目名称、用量和会话信息。不要将数据库、日志、凭据或个人配置提交到仓库。

只读使用 ~/.cc-switch/cc-switch.db 的历史汇总、未归档记录与价格表，并在 ~/Library/Application Support/TokenBar/usage.sqlite（Windows 为 `%LOCALAPPDATA%\TokenBar\usage.sqlite`）缓存统计结果、匿名标识与项目归属旁表。`project_labels` 旁表默认只缓存清理后的单级项目短名和类型（Git 仓库 / 工作目录），不写入完整路径、父目录段、用户名、仓库 URL 或对话正文。「设置 → 项目管理」底部「记住自动识别的目录名」选择「不保留并清除」会立即删除该表已缓存的短名并停止写入（本次运行仅在内存中延续已读到的短名，重启后不保留），分组用的匿名项目哈希标识不受影响。自定义名称与置顶顺序只存本地偏好，不写入 `usage.sqlite`。项目归属依赖近期日志中的目录线索，本版不做压缩归档（如 `.zst`）全历史回填或云端项目重导。自定义价在 local.jack.TokenBar 的 UserDefaults。不复制对话正文。首次导入后可退出 CC Switch。
按来源取历史最新时间作为分界，增量读取 Codex token_usage_record、Claude Code、OpenCode session_message、Antigravity transcript_full、CodeBuddy、Copilot、Grok usage.json、Gemini CLI 和兼容格式的 WorkBuddy。Claude Desktop 和 ZCode 仅有导入数据。无用量字段、已删除且未归档、云端或其他格式的会话无法还原。晚到的旧时间戳、同秒记录或软件格式变化可能导致遗漏。有时间戳的数据按所选统计时区换日，旧日汇总保留原始日期。

## 图标

蓝水晶代币的可编辑矢量源文件在 Assets/TokenBar.svg。macOS 上运行 `swift Assets/render.swift && ./Assets/make-icons.sh` 生成 PNG、ICO 和 ICNS。PNG 和 ICO 是应用和文档的源资源，构建产物及包含个人数据的测试预览保存在未跟踪的 build 目录。

## macOS 构建与验证

建议 Swift 6.2+ 和 macOS 26 SDK，采集脚本使用 /usr/bin/python3 标准库。在本目录执行 ./test.sh 运行模拟数据与本机汇总检查，生成 build/dashboard.png（含个人用量，请勿公开）。执行 ./build.sh 构建并本地签名。退出旧版后运行以下命令安装。

```sh
ditto build/TokenBar.app ~/Applications/TokenBar.app
open ~/Applications/TokenBar.app
```

智能体筛选栏使用 Lobe Icons 1.107.0（https://github.com/lobehub/lobe-icons），许可见 Icons/LICENSE。ZCode 图标取自官网 https://zcode.z.ai/favicon-192x192.png?v=20260707-transparent 。

Antigravity 与 OpenCode 使用官网原始图标 https://antigravity.google/assets/image/antigravity-logo.png 和 https://opencode.ai/favicon-96x96-v3.png 。

点击智能体排行的一行即可查看其模型分布，点顶部的智能体名称返回全部排行。点击下方待定价提示可进入定价页并筛出所有无单独价格的模型。定价适用于全部历史。

布局参考 [CodexBar](https://github.com/steipete/CodexBar) 的顶部工具切换、[Syrtis](https://github.com/Nanako0129/Syrtis) 的概览和排行，以及 [AI Usage Bar](https://github.com/PerthTheIamCat/ai-usage-bar) 的同步状态区。

## GCP 历史快照与 Claude Code 备份

顶部来源菜单默认合并本机和 GCP。选择「GCP 历史」自动显示全部历史和模型分布，切回时恢复原时间范围。本地备份部分只读 ~/Claude-Backup/按项目分类/会话来源索引.csv 中原路径包含 /projects/-home-dev-projects- 的主会话，按归档 SHA-256 校验。输入历史、无用量会话和合成消息不参与统计。备份按会话 ID 与消息 ID 的组合去重，与本机有同一标识的明细优先归本机。早期本机汇总无 ID，无法逐条校验。统计缓存只存匿名标识、时间、模型和用量。校验失败沿用上次有效缓存并提示。更新索引和对应归档后刷新即可，无需联网，不自动连接 GCP。

服务器部分使用 gcp_export.py 经 SSH 标准输入只读汇总 Claude Code 和 Antigravity，匿名 JSON 通过 import_gcp.py 导入本机 usage.sqlite 的 gcp_remote 表。重复导入按智能体、会话和消息或步骤的组合哈希更新，保留旧快照独有记录，合并备份时同一标识只计一次。此为手动快照，不自动访问服务器。云机停机后可查看历史。时间按所选统计时区换算。

## 模型估值规则

smart 和 smart:high 参考 Claude Opus 5.5，router 参考 Claude Sonnet 4.6。别名单独覆盖优先于目标模型的手动价格。gpt-reserve 按 GPT-5.6 Luna 基础价。mai-code-2-flash 按 GitHub Copilot 促销价（2027-05-17 到期，届时需复核）。以上无独立写入价格的模型，缓存写入按普通输入估算。codex-auto-review 对标 GPT-5.6 Luna，big-pickle 对标 DeepSeek V4 Pro，仅用于估值。

muse-ember 和 muse-ember-1.0 按 Meta Ember 1.0 估算。用 OpenCode 原始请求与日汇总核对，输入含缓存超过 200,000 时整次费用乘三。缺少可核对的请求明细时使用基础价并提示。手动修改的是基础单价。所有估值按当前规则回算历史。

## 别名与付费参考价（2026-12-28）

保留原始统计分组，定价时优先采用手动覆盖、明确对标和精确非零价格。对 Claude、GPT、Gemini 的常见日期或推理等级后缀逐层查找，只有命中价格表才采用。Claude 的 4.6 等版本号可匹配 4-6。Gemini 的 task、tiered 和 auto 变体按对应基础名估算。orchestrator-argon 参考 Gemini 4 Argon，GCP 的 Flash Worker 和 Pro Orchestrator 分别参考 Gemini 3.8 Flash 与 Gemini 3.1 Pro Preview，未确认实际底层型号。模型定价页显示参考关系。

下表均为每百万 Token 美元价格。未公布的缓存写入以输入价估算，K-EXAONE 的缓存读取也按输入估算。这些价格用于历史估值，不自动联网更新。

| 标识 | 输入 | 缓存读 | 输出 | 来源 |
|---|---:|---:|---:|---|
| k-exaone_v2.5 | 0.12 | 0.12 | 0.62 | [Core.Today 近似美元价](https://console.core.today/en/docs/models/k-exaone_v2.5)，[LG 免费 API](https://www.lgresearch.ai/news/view?seq=754) |
| inkling-2-small | 0.30 | 0.03 | 1 | [Tinker](https://thinkingmachines.ai/tinker/pricing/) |
| nemotron-3.5-lightning | 0.05 | 0.01 | 0.16 | [OpenRouter API 快照](https://openrouter.ai/api/v1/models) |
| nemotron-3.5-super-vl | 0.15 | 0.02 | 0.50 | [OpenCode](https://opencode.ai/docs/console/models) |
| glm-5.2-maas | 1.40 | 0.14 | 4.40 | [Google Cloud](https://cloud.google.com/model-garden/partner-models/pricing) |
| beam | 0.125 | 0.015 | 0.40 | [Beam 1.0 映射](https://github.com/anomalyco/opencode/issues/67639) 与 [OpenRouter API 快照](https://openrouter.ai/api/v1/models) |

unknown、balanced-model、fast-model、flint-40b、iceman 未确认对应的付费单价。默认按 DeepSeek V4 Flash 统一估算。单独价格优先，手动设置统一价后可用「恢复默认」重新跟随 DeepSeek V4 Flash。
