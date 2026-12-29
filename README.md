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
- 热力图可切换 Token 和费用。点击日期筛选，展开明细后可按智能体、模型、会话查看排行。点击智能体行查看其模型。模型定价页以美元录入，可预览人民币换算。汇率来自 Frankfurter。
- 数据及设置保存在 `%LOCALAPPDATA%/TokenBar`。程序会读取旧版 options.json 和 prices.json。关闭后可删除缓存目录。升级时要解压到新文件夹，保留所有文件和子目录。
- 已导入 GCP 快照时顶部显示来源切换。在包目录的 CMD 中执行 `runtime\python.exe -IB runtime\import_gcp.py < snapshot.json` 可导入由 gcp_export.py 生成的统计快照。无需上传会话或复制 SSH 凭据。

从源码构建需 Python 3.10+、.NET SDK 8+ 和网络连接。运行 `python Windows/build.py`，输出 build/TokenBar-win-x64.zip。脚本下载并校验固定版本的 Python 嵌入包、tzdata 和编译引用，支持在 Mac 交叉构建。Windows 上运行 `python Windows/smoke.py` 可用临时目录及模拟会话验证采集和窗体初始化，并生成五个仅含模拟数据的界面预览。运行 `swift Assets/windows-icons.swift` 可在 macOS 上重新导出 Windows 所需的图标。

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
- 排行按 Token 降序。切换智能体、模型或会话，日期和智能体筛选会同时生效。会话只展示匿名标识。早期汇总缺少会话 ID。
- 设置价格中可按普通输入、输出、缓存读取、缓存写入填写每百万 Token 的美元单价。点保存后重算历史。自定义价优先，其次为 CC Switch 本地参考价，最后是统一价。同名模型跨供应商合并，移除 Free 后缀。估值未考虑阶梯价、套餐或实际优惠。
- 缓存命中率为读取缓存占全部输入的比例。不同工具的用量记录粒度可能为请求、消息或轮次。

## 数据边界与隐私

原始对话留在本机，统计缓存中包含模型、哈希标识及用量。分享截图时请留意用量和会话信息。不要将数据库、日志、凭据或个人配置提交到仓库。

只读使用 ~/.cc-switch/cc-switch.db 的历史汇总、未归档记录与价格表，并在 ~/Library/Application Support/TokenBar/usage.sqlite 缓存统计结果和匿名标识。macOS 自定义价和偏好保存在 `org.tokenbar.TokenBar` 的 UserDefaults 中。自构建号 3 起使用新 Bundle ID，从早期预览版升级时请重新设置偏好、登录项和自定义价。原有用量数据库路径不变。不复制对话正文。首次导入后可退出 CC Switch。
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

## 发行包与隐私检查

macOS 执行 `./build.sh --zip` 生成 `build/TokenBar.zip`，Windows 构建脚本自动生成 `build/TokenBar-win-x64.zip`。两端仅打包新构建的应用目录，ZIP 条目使用固定时间 1980-01-01 和统一权限，不写入 UID、GID 或扩展属性。手动使用 `zip -X` 时还需单独统一文件时间，并从空白归档开始。发布前请解压检查可执行权限和签名，勿上传整个 build 目录、个人配置或真实数据截图。

## GCP 历史快照与可选目录

顶部来源菜单默认合并本机和 GCP。选择「GCP 历史」自动显示全部历史和模型分布，切回时恢复原时间范围。

两端默认只扫描标准客户端目录。以下环境变量可在启动应用前设置，需由应用进程继承，均使用绝对路径。通过 Finder 或开始菜单启动时，终端中临时设置的变量可能不会生效。

- `TOKENBAR_AGY_DIR` 指定额外的 Antigravity 配置目录，读取其下 `*/brain/*/.system_generated/logs/` 的完整日志与分块。关闭后停止扫描额外目录，已缓存的本地用量仍会保留。
- `TOKENBAR_ARCHIVE_INDEX` 指定 UTF-8 CSV 文件，首行为 `path,sha256`。每行对应一份选定的 Claude Code 主会话归档，填写相对于索引目录的 JSONL 文件路径和文件内容的 SHA-256 十六进制摘要。仅接受目录内的文件，校验失败时提示并沿用同一索引上次的有效缓存。旧版备份需按新格式建立索引。取消变量后，本地归档不再计入 GCP，已手动导入的服务器快照仍可用。

备份按会话 ID 与消息 ID 的组合去重，与本机有同一标识的明细优先归本机。早期本机汇总无 ID，无法逐条校验。统计缓存只存哈希标识、时间、模型和用量。请将归档与索引留在仓库外。

服务器部分使用 gcp_export.py 经 SSH 标准输入只读汇总 Claude Code 和 Antigravity，含时间、模型、用量和哈希标识的 JSON 通过 import_gcp.py 导入本机 usage.sqlite 的 gcp_remote 表。重复导入按智能体、会话和消息或步骤的组合哈希更新，保留旧快照独有记录，合并备份时同一标识只计一次。此为手动快照，不自动访问服务器。云机停机后可查看历史。时间按所选统计时区换算。

## 模型估值规则

定价优先采用模型的自定义价，其次使用 CC Switch 中的精确非零价格。未命中时，按常见日期、推理等级或版本格式查找基础模型，命中后可在定价页查看参考关系。基础模型的手动定价会应用于这些别名，单独设置的别名价格优先。模型分组保持独立。

未匹配的模型默认按每百万 Token 普通输入 0.30、输出 1.20、缓存读取 0.006、缓存写入 0 美元估算。在定价页可修改统一单价或为具体模型定价。「恢复默认」会移除相应的手动覆盖。新版取消了特定渠道的内置映射、促销价和长上下文倍率，升级后历史估值可能变化，Token 数不受定价规则影响。
