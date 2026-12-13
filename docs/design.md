# 设计与开源参考

## 2026-11-13 只从 Release 下载并发送 APKG（issue #9，当前行为）

在 GitHub 检索本仓库的 `send_document`，确认 issue #6 已实现 multipart 上传和 `GitHub.download_asset`，本轮直接复用，不新增 SDK，也不复制第三方代码。已有开源比较与来源见下节的 [python-telegram-bot](https://github.com/python-telegram-bot/python-telegram-bot) 和 [pyTelegramBotAPI](https://github.com/eternnoir/pyTelegramBotAPI)。

首次发布、重跑已发布任务、恢复交付记录都使用同一个发送函数：先发结果通知，按任务号查找公开 Release，下载名称为 `LearnWord-<任务号>.apkg` 的资产，再以 multipart 上传到发起任务的 Telegram 聊天。取消首次发送本地产物的旁路和 ZIP 发送循环；ZIP 与 manifest 仍作为 Release 资源保存。没有聊天 ID 或 Bot token 时直接跳过下载和发送。

结果通知失败仍尝试发 APKG。下载、上传失败或超过现有 50 MB 上限时，保留已发布状态，提示 Release 下载和重跑原任务；下载失败时不会拿旧的本地文件冒充下载结果。沿用原有恢复方式，不新增发送状态表或去重逻辑。远端 Tests 在真实制卡、Git 检查点、Release HTTP 服务和 Telegram multipart 服务之间验证完整流程，核对首次和恢复路径都只下载、发送 APKG，且发送字节与 Release 资产一致。

### 真实浏览器发送按钮就绪问题

用户报告 `authenticated` 登录检查失败后，真实 Probe 43557857104 在原配置下确认登录恢复成功，但查询超时。当前私有截图显示提示词仍在编辑器里，发送没有生效，因此没有凭此前提示重做登录或更换账号选择器。

在 GitHub 检索 [DrissionPage 等待与点击实现](https://github.com/g1879/DrissionPage/blob/master/DrissionPage/_units/clicker.py)，再读取 [固定 4.1.1.4 发布包](https://pypi.org/project/DrissionPage/4.1.1.4/) 核对：`click()` 默认等待 1.5 秒，按钮不可用时默认返回 `False`；旧代码忽略结果，随后只等回答。使用真实 Chrome 测试页，在输入后延迟 2 秒启用按钮复现。发送使用现有原生点击，等待 15 秒并检查结果；没有完成点击时明确报“消息未发送”，不改为 JavaScript 点击或自动连点，也不新增依赖。

### 真实制卡验收

[Make cards 43558629987](https://github.com/C0verSnow/LearnWords/actions/runs/43558629987) 在 feature 分支成功完成：使用已有私有档案恢复登录，在线生成尚未缓存的 `longitude`，生成英美音标和 WAV，发布 [Release](https://github.com/C0verSnow/LearnWords/releases/tag/learnword-verify-apkg-1794631798)，保存交付记录，再从对应 Release 下载 APKG 并上传到用户原私聊。Bot token 和聊天 ID 均已传入，文件上传经过 Telegram HTTP 状态和 `ok` 响应检查，没有触发下载或发送失败提示。只发送 APKG；ZIP 和 manifest 保留在 Release。

对下载产物进行静态读取：APKG 为 144,486 字节，SHA-256 为 `93a4c17ed083ba5e667b6143cd2ad268289237aaa3efe7df7d3ebaaf07442aea`，与 Release digest 一致。SQLite 内为 1 条笔记、1 张卡片，单词为 `longitude`；两个 sound 字段分别引用 UK/US WAV，媒体均已打包，采样率 22,050 Hz，帧数分别为 21,285 和 22,021。本机只读取 ZIP、SQLite 和 WAV，未构建、编译或运行测试。Anki 客户端导入仍需用户另机检查；PR 未合并，生产入口仍使用 main。

## 2026-11-13 Telegram 发送制卡文件（issue #6，历史方案，已由 issue #9 调整）

先在 GitHub 检索同类实现，比较以下维护活跃、许可明确的候选；不复制第三方源码，也不新增 SDK。

| 项目 | 本次核对的维护和许可 | 实现思路与依赖 | 已知限制与本项目选择 |
| --- | --- | --- | --- |
| [python-telegram-bot/python-telegram-bot](https://github.com/python-telegram-bot/python-telegram-bot) | 29,584 stars，2026-11-12 有推送，GPL-3.0；[issue #5341](https://github.com/python-telegram-bot/python-telegram-bot/issues/5341) 有成员回复 | 异步 Bot、HTTPX，通过文件输入封装上传；见 [send_document](https://github.com/python-telegram-bot/python-telegram-bot/blob/master/src/telegram/_bot.py) | 远程 URL 发文件有格式限制，不能把 APKG 下载链接直接当文档发送；借鉴上传实际文件的方式，本项目不引入异步客户端。 |
| [eternnoir/pyTelegramBotAPI](https://github.com/eternnoir/pyTelegramBotAPI) | 8,796 stars，2026-10-31 有推送，GPL-2.0；[issue #2653](https://github.com/eternnoir/pyTelegramBotAPI/issues/2653) 有协作者回复 | 同步接口使用 requests，把文件对象和原文件名放进 multipart；见 [send_data / _make_request](https://github.com/eternnoir/pyTelegramBotAPI/blob/master/telebot/apihelper.py) | 网络失败、API 拒绝和超时仍需调用方处理；沿用本项目已有 requests，只实现所需的 sendDocument 调用。 |

依据 [Telegram 官方文件发送规则](https://core.telegram.org/bots/api#sending-files) 和 [sendDocument](https://core.telegram.org/bots/api#senddocument)：按 URL 发送文档仅保证 PDF、ZIP，multipart 上传支持 APKG；公共 Bot API 单文件上限 50 MB。上传前按 50,000,000 字节检查，超限提示 Release 下载，不为大文件引入自建 Bot API 服务或分片。

发布 Release 并保存交付记录后，发送结果通知，再分别上传 APKG、ZIP。每个文件独立处理失败，不改变已发布状态，也不阻止另一个文件。重跑已发布任务或恢复最后交付记录时，通过 GitHub 资产下载接口取回原文件，仍以 multipart 补发；不重新制卡或重建 Release。保留重复补发两个文件的简单行为，不增加额外去重存储。远端 Tests 使用真实 HTTP 请求、multipart 解析和现有真实制卡/发布/恢复流程验证，不联系真实 Telegram。

2026-11-10 在 GitHub 检索浏览器自动化、Anki 制卡和发音合成实现；没有直接复制第三方项目代码。

| 项目 | 检索时的维护情况 | 依赖与思路 | 已知限制与采用方式 |
| --- | --- | --- | --- |
| [g1879/DrissionPage](https://github.com/g1879/DrissionPage) | 12,568 stars，最近提交 2026-10-27；关闭 issue #709 有回复 | 直接用 CDP 驱动 Chrome，无需匹配 chromedriver；官方有 Cookie、网页存储、独立用户目录 API | 当前 README 是附带非商业限制的自定义条款，不能宣称为 MIT/OSI 许可证。作为 issue 指定的依赖使用，不复制源码；[Chrome 136 连接问题 #556](https://github.com/g1879/DrissionPage/issues/556) 说明独立用户目录必要。核对 PyPI 4.1.1.4 源码中的 API 后固定版本。 |
| [microsoft/playwright-python](https://github.com/microsoft/playwright-python) | 15,094 stars，最近提交 2026-11-10；关闭 issue #3330 有回复，Apache-2.0 | 独立浏览器上下文，显式 storage state，需额外浏览器安装 | 符合活跃和许可要求的比较候选。会话并非只含 Cookie 的思路可借鉴，但本任务明确选用 DrissionPage，不再引入第二套浏览器框架。 |
| [kerrickstaley/genanki](https://github.com/kerrickstaley/genanki) | 2,804 stars，最近提交 2024-12-30；issue #165 在 2026-08-11 有回复，MIT | 固定 Model/Deck ID，稳定 Note GUID，media_files 与原生 sound 字段 | 没有近期代码提交，不算满足全部活跃门槛的新候选；作为 issue 明确要求的成熟依赖使用。借鉴官方媒体与 GUID 设计；Anki 实际更新效果仍需客户端验证。 |
| [espeak-ng/espeak-ng](https://github.com/espeak-ng/espeak-ng) | 7,017 stars，最近提交 2026-11-08，GPL-3.0；近期 issue 有关闭处理 | 外部命令行同时输出 IPA 和 WAV，Actions 通过 Ubuntu 包安装，不依赖云 TTS 密钥 | 满足活跃与明确许可条件；声音机械，多音词与语境可能不符。选择英美两种 voice，来源进入 manifest，不抓取网站发音文件。 |

不把维护不活跃或许可不明的豆包网页脚本当作实现来源。业务存储和会话存储分开：业务只写 `docs/`，Supabase 只读私有会话对象；是否需要、是否足够由实验决定。

网页 UI 可能调整，因此选择器集中在 `config.yaml`。输入、发送、账户按钮、新聊天、生成中和回答这六项需在真实账号页面核对。当前真实页面的富文本框填入后按 Enter 没有提交，远端探测确认发送按钮 `chat_input_send_button` 可见且可用，因此使用明确的发送按钮，不把 Enter 当成提交契约。回答必须对应目标单词且六个解释字段均为非空文本才进入缓存；代码只检查结构，内容事实和例句质量需要人工抽检。

GitHub 请求去重采用 Contents API 创建以 update_id 命名的文件，避免 Vercel 内存去重随实例消失。任务之间按 Actions 队列串行执行。正常处理单词失败与发布失败，不加入推测性竞态锁或额外数据库。

接口依据：

- [DrissionPage 4.x 网页信息](https://www.drissionpage.cn/dp40docs/ChromiumPage/get_page_info/)、[启动配置](https://www.drissionpage.cn/dp40docs/ChromiumPage/browser_opt/)。Cookie 读取 API 不等于整个 Chrome 用户目录导出。
- [genanki 媒体与 GUID 官方说明](https://github.com/kerrickstaley/genanki#media-files)。
- [Vercel Python /api 入口](https://vercel.com/docs/functions/runtimes/python#existing-projects-using-api)：BaseHTTPRequestHandler。
- [GitHub 并发与 queue: max](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency)。
- [Telegram Webhook](https://core.telegram.org/bots/api#setwebhook)：secret_token 请求头、message 更新。
- [Supabase 私有对象下载](https://supabase.com/docs/reference/python/storage-from-download)：只在 Runner 下载，不给 Webhook 访问会话的权限。

## ini 与用户目录实验

2026-11-10 再次检索并比较 [microsoft/playwright](https://github.com/microsoft/playwright)（99,802 stars，Apache-2.0，最近提交 2026-11-10，issue #44038 有 5 条讨论）和 [puppeteer/puppeteer](https://github.com/puppeteer/puppeteer)（95,822 stars，Apache-2.0，最近提交 2026-11-10，issue #667 有 19 条讨论且当天更新）。Playwright 使用 `launch_persistent_context(user_data_dir)`，Puppeteer 使用 `userDataDir`；两者都复用浏览器独立目录，分别依赖自身 Python/Node 浏览器驱动与浏览器安装。采用“持久化独立用户目录”的设计，不引入这两套依赖、不复制代码。参考 [Playwright 官方持久上下文说明](https://playwright.dev/python/docs/api/class-browsertype#browser-type-launch-persistent-context) 和 [Puppeteer 启动参数](https://pptr.dev/api/puppeteer.launchoptions)。

DrissionPage 的 [ini](https://www.drissionpage.cn/advance/ini/) 只管理启动配置；真正登录状态在 [用户目录](https://www.drissionpage.cn/browser_control/connect_browser/)。现有 JSON 恢复实验在新 Ubuntu Runner 遇到地区限制，用户同意继续验证 ini 加完整用户目录：登录完成先关闭 Chrome，再打包 ini、Cookie 数据库、网页存储等文件，上传已有私有 Supabase；运行时下载解压，在 ini 基础上调整本 Runner 的用户目录与 Chrome 路径。归档不包含进程锁、socket 和符号链接，也不会进入 Git、Release 或 Actions artifact。

这只是同平台新 Runner 的实验，不代表目录跨操作系统可迁移，也不能保证能绕开服务端会话或地区要求。多个实例不能同时使用一个目录，沿用既有串行工作流，不新增锁。目录归档由 Python 标准库 tarfile 生成与读取，不新增依赖。


## 2026-11-11 DeepSeek 网页迁移

用户指定使用 https://chat.deepseek.com/，并保留 ini + 完整用户目录。沿用现有 DrissionPage、私有 Supabase 和串行 Actions，不新增网页 API 代理或浏览器框架，不复制第三方代码。

| 检索项目 | 维护与许可 | 实现与依赖 | 比较结论 |
| --- | --- | --- | --- |
| [cv-superding/dsh-deepseek-web-login](https://github.com/cv-superding/dsh-deepseek-web-login) | 372 stars，2026-11-04 有提交，Apache-2.0；[issue #23](https://github.com/cv-superding/dsh-deepseek-web-login/issues/23) 有维护者回复 | Node/Electron 登录捕获、独立浏览器 profile、私有接口与 SSE 适配 | 借鉴独立 profile 的边界；其私有接口方案有账号异常反馈，不采用请求重放或挑战求解实现。 |
| [ForgetMeAI/FreeDeepseekAPI](https://github.com/ForgetMeAI/FreeDeepseekAPI) | 483 stars，2026-10-07 有提交，MIT；尚未核实 issue 响应，不纳入最终采用候选 | Node 代理、独立 Chrome 登录目录、导出认证文件 | 用于对比登录数据与运行环境的差异；不引入代理或其代码。 |
| [microsoft/playwright](https://github.com/microsoft/playwright) | 99,813 stars，2026-11-11 有提交，Apache-2.0；已有活跃 issue 记录见上文 | 持久上下文，额外 Playwright 与浏览器依赖 | 继续借鉴关闭浏览器后保存独立目录的设计，用既有 DrissionPage 实现。 |
| [CloakHQ/cloakbrowser](https://github.com/CloakHQ/cloakbrowser) | 32,825 stars，2026-11-10 有提交；仓库包装器 MIT | 修改后的 Chromium、Playwright/Puppeteer 包装器、约 200 MB 下载；当前 README 表明每次启动需要许可证 key，支持持久用户目录 | 用户指定的条件性备选。现不引入；若实际遇到自动化检测，再核实 DrissionPage 二进制接入、浏览器发行许可与已有 key。README 的检测通过宣传不等于 DeepSeek 已验证可用。 |

新会话对象默认 `deepseek-profile.tar.gz`，不覆盖豆包对象。登录成功后关闭 Chrome，再归档 chrome.ini 和 profile 下的 Cookie、Local Storage、IndexedDB 等文件；仍排除普通网页缓存与运行中锁/socket。账号密码由 Infisical 读取，兼容用户现有键 `DEEPSEEK_USRE`，通过现有私有一次性指令通道填入远端网页，不进入公开 Actions 输入或日志。图形验证码保留同一个浏览器等待处理，不自动循环尝试。

## 2026-11-11 回退豆包并使用香港 mihomo

本次在 GitHub 检索并核对 [MetaCubeX/mihomo](https://github.com/MetaCubeX/mihomo)（35,669 stars，2026-11-11 有提交，当前仓库声明 MIT；近期关闭 issue #3409、#3408 有讨论）与 [clash-verge-rev/clash-verge-rev](https://github.com/clash-verge-rev/clash-verge-rev)（157,705 stars，GPL-3.0，2026-11-11 有提交，近期发布 v2.5.10，2026-11-10 的 issue #8618、#8616 有回复）。后者是 Rust/Tauri 桌面壳并使用 mihomo 内核，Runner 无需桌面管理器，因此直接用官方 mihomo 发布二进制，不引入 GUI 或其他代理框架，不复制第三方代码。

参考 [mihomo 配置](https://wiki.metacubex.one/en/config/general/)、[代理组](https://wiki.metacubex.one/en/config/proxy-groups/) 与 [DrissionPage 浏览器启动代理](https://www.drissionpage.cn/browser_control/browser_options/)。采用回环 HTTP/mixed 代理和固定 select 组：启动时筛选香港节点，逐个验证真实 HK 出口后保持当前节点，不按测速自动切换。只让 Chrome 使用代理，不设置全局 HTTP_PROXY，也不安装 TUN 或改 Runner 路由。节点显示香港不代表实际出口为香港，所以以 Cloudflare trace 国家检查为准；Chrome 再独立核对其真实出口。香港出口可用不等于豆包一定接受，仍以真实页面查询为准。

固定 mihomo v1.19.33 的 linux-amd64-compatible 压缩包，SHA-256 取自官方 Release asset digest。订阅需为含 proxies 的 Clash/mihomo YAML；不实现其他订阅格式转换。订阅与节点配置沿用现有私有 Supabase 通道及 .session 忽略目录，不扩展 GitHub token 权限。控制接口与 mixed 端口只监听 127.0.0.1，进程随一次性 Runner 结束销毁。

回退时恢复了原豆包按钮提交方式和已有“发送失败只发一次，停止后续单词”的远端浏览器回归。页面出现明确失败图标时，沿用现有停止流程，不连续重试被拒绝的消息。

## 2026-11-11 单次 TUN 对照

用户明确要求开启 TUN 后再测试一次。继续使用前文已比较过的 mihomo 与同一份香港订阅，在 GitHub 检索了 [官方 TUN 文档源码](https://github.com/MetaCubeX/Meta-Docs/blob/main/docs/config/inbound/tun.en.md)，核对 [TUN 配置](https://wiki.metacubex.one/en/config/inbound/tun/) 和 [DNS 配置](https://wiki.metacubex.one/en/config/dns/)。对比 system/mixed 与 gvisor：前者使用内核 TCP 栈，后者用用户态协议栈；本轮选择已有二进制内置的 gvisor，不引入依赖。参考 [system/IPv6 DNS 问题 #2560](https://github.com/MetaCubeX/mihomo/issues/2560) 和 [systemd-resolved 问题 #2907](https://github.com/MetaCubeX/mihomo/issues/2907)，采用官方 auto-route、auto-redirect、strict-route 与 DNS 劫持配置，不增加系统 DNS 管理器的额外适配。

仅 Probe 工作流设置 MIHOMO_TUN=1；Login 与 Make cards 仍沿用此前 HTTP 代理，避免本次对照扩大到生产流程。mihomo 通过 Runner 自带 sudo 获得创建虚拟网卡和配置路由的权限，启用 LearnWords TUN 网卡，DNS 使用 fake-ip、respect-rules 与独立节点域名解析。Chrome 显式传入 --no-proxy-server，不设置 BROWSER_PROXY。先核对控制接口实际 tun.enable、虚拟网卡存在，以及忽略 HTTP 代理环境变量时出口为 HK，再在 Chrome 内独立检查 HK，最后恢复同一 profile 并只发送一次查询。

失败时私有诊断只保存 completion 的 HTTP 状态和固定错误布尔值，不保存原始响应或验证凭据。无论成功失败，Probe 都停止 root 运行的 mihomo，再执行 Runner 清理。此项用于比较 TUN 与此前 HTTP 代理，不代表 TUN 能解除豆包的账号验证要求。

## 2026-11-11 香港 TUN 下重新迁移 DeepSeek

用户明确授权从 Infisical 输入现有账号密码、选择 +86 地区、勾选页面条款。复用前文已在 GitHub 检索比较的 DeepSeek 独立 profile 设计，以及已有 DrissionPage 私有 Supabase 控制通道，不引入新依赖或复制第三方代码。浏览器从实际已返回 200 的 /sign_in 开始；制卡主页面路径和账户控件在真实登录后核对，不能把登录页可访问算作登录成功。

Login、Probe、Make cards 均使用已通过实际网卡与无 HTTP 代理出口检查的香港 TUN。DeepSeek JSON 与 profile 使用专用对象名，不覆盖豆包对象。私有登录指令读取后删除，账号密码只从 Infisical 进入一次性指令，不进入工作流输入、Git 或公开日志。页面 DOM 控件、输入长度与截图只保存在同一私有 bucket，便于同一个远端浏览器选择地区和处理条款；未凭登录框推断已登录。复杂本人验证保留当前浏览器等待用户。

远端真实 Chrome 回归发现固定 DrissionPage 版本的 clear/by_js=False 与 input(clear=True) 在本轮重复填写时仍追加旧值。读取官方固定版本发布包和[元素交互文档](https://www.drissionpage.cn/browser_control/ele_operation/)后，使用输入框原生 focus/select 创建选区，再发送真实 Backspace，随后输入新值；不修改浏览器中的认证令牌或调用私有登录接口。同一回归先失败（42976487856）后通过（42977868125），不升级依赖或引入第二套浏览器工具。

## 远端普通窗口模式对照（已获用户明确指示）

两个香港节点在无头模式下均出现前端 Network Error。第二个节点的私有网络摘要只捕获到 AWS WAF challenge/inputs/mp_verify 等 200 响应和遥测，没有捕获账号登录接口请求；页面没有可点击的验证框，不能判断账号密码错误，也尚未取得地区请求字段。

用户随后明确指示“不要无头模式，不要沙箱”，据此采用普通窗口 Chrome，并保留 --no-sandbox 关闭浏览器沙箱。GitHub Actions 使用 Xvfb 虚拟屏幕显示窗口，继续使用现有 DrissionPage、Chrome、香港 TUN 和私有指令通道，不创建额外容器。参考 [Playwright 官方 CI headed 说明](https://playwright.dev/python/docs/ci#running-headed) 和 [GitHub Runner 镜像软件清单](https://github.com/actions/runner-images/blob/main/images/ubuntu/Ubuntu2404-Readme.md)，只借鉴虚拟显示方式，不引入 Playwright。

Login、Probe、Make cards 和 Tests 统一通过 xvfb-run 启动，屏幕大小 1440x1000x24。浏览器默认 headless=False，并移除原先额外的 /dev/shm 调整。此模式只改变实际运行方式，不保证服务端一定放行，也不修改站点验证 SDK 或认证凭据。所有真实结果继续记录到 tasklist.md。


## 2026-11-11 大陆 Tailscale Exit Node 与加密归档

用户指定以 Tailscale 替换香港 mihomo；继续保留 GitHub-hosted Runner，不把浏览器迁到出口服务器。未复制第三方代码。

| GitHub 候选 | 维护和许可（本次核对） | 依赖与设计 | 采用与已知限制 |
| --- | --- | --- | --- |
| [tailscale/tailscale](https://github.com/tailscale/tailscale) | 38,918 stars，2026-11-11 提交，BSD-3-Clause；[issue #22324](https://github.com/tailscale/tailscale/issues/22324) 有回复 | Go 守护进程、内核 TUN、直连或 DERP 中继、Exit Node | 使用官方客户端管理路由，无额外 TUN 代理；NAT 后可用，但中继性能仍须实测。 |
| [tailscale/github-action](https://github.com/tailscale/github-action) | 965 stars，2026-11-03 提交，BSD-3-Clause；[issue #319](https://github.com/tailscale/github-action/issues/319) 有讨论 | 官方 Node Action，临时节点、OAuth 标签和 post 清理 | 使用 v4 和固定客户端 1.104.5，显式 tailscale0；凭据只放仓库 Secrets。 |
| [juanfont/headscale](https://github.com/juanfont/headscale) | 45,577 stars，2026-11-10 提交，BSD-3-Clause；本次未核实 issue 响应，不纳入采用候选 | 自建控制面，仍需 Tailscale 客户端及独立控制服务器 | 与官方托管控制面对比；本项目已有 tailnet，无需再运维控制面。 |
| [pyca/cryptography](https://github.com/pyca/cryptography) | 7,843 stars，2026-11-11 提交，Apache-2.0/BSD-3-Clause 双许可 | Python 官方 AESGCM 认证加密接口，认证后解密 | 使用成熟加密库保护 gzip 归档，不自行拼接加密算法；会将压缩归档装入内存，适用于当前约几十 MB 的目录，不能用于无限大的档案。 |
| [vernesong/OpenClash](https://github.com/vernesong/OpenClash) | 28,142 stars，2026-10-11 提交，MIT；[issue #5400](https://github.com/vernesong/OpenClash/issues/5400) 有回复 | 既有 OpenWrt 插件，支持局域网设备绕过和 DNS 劫持排除 | 只使用已有的 lan_ac_black_macs 配置，让出口服务器直连；不新增代理或改其他设备分流。 |

依据：[官方 Exit Node 配置](https://tailscale.com/docs/features/exit-nodes)、[GitHub Action](https://github.com/tailscale/github-action)、[AES-GCM 认证加密](https://cryptography.io/en/latest/hazmat/primitives/aead/#cryptography.hazmat.primitives.ciphers.aead.AESGCM)、[OpenClash 设置源码](https://github.com/vernesong/OpenClash/blob/master/luci-app-openclash/luasrc/model/cbi/openclash/settings.lua)。OpenWrt 容量与规则评估另见 [评估记录](tailscale-openwrt-assessment.md)。

归档保留完整 User Data 根目录（不是只存 Default），只排除普通缓存、运行锁、socket 与符号链接。先关闭 Chrome，再加密上传；解密验证成功后才解压。旧对象迁移是显式入口，不对明文或错误密钥做自动降级。新对象使用独立名称，迁移回读完成也不等于登录恢复成功。

为保持不同 Linux Runner 的 Cookie 密钥机制一致，Chrome 使用 password-store=basic；静态存储由独立的 BROWSER_PROFILE_KEY 保护。固定 Ubuntu 24.04，Chrome 版本由镜像提供，仍可能升级；跨 Runner 复用必须通过真实 Probe，失效时重新人工登录。以用户所要求的 --no-sandbox 启动会降低 Chrome 沙箱隔离，因此仅在一次性受信任 Runner 使用。

第一阶段普通流量通过 Exit Node；Python 依赖和 GitHub Action 下载在启用出口前完成，后续 GitHub/Supabase/Telegram 仍走当前全局出口，收尾恢复 Runner 路由。第二阶段的域名/IP/App Connector 分流仅预留设计边界，尚未实现，也不声称 Exit Node 原生支持任意域名规则。

节点探测参考 [Tailscale 1.104.5 ping 源码](https://github.com/tailscale/tailscale/blob/v1.104.5/cmd/tailscale/cli/ping.go)：默认 until-direct=true，成功经 DERP 返回也可能因未建立直连返回非零。检查显式接受中继，节点 ping 作为诊断；真正出口是否可用仍由无代理 HTTPS、期望公网 IP 和 CN 地区比对决定。

现有旧 gzip 归档为 42,578,475 字节。Fernet 会把密文 Base64 编码，体积增长约三分之一，不适合当前约 50 MB 的上传边界。最终使用同一 cryptography 库的 AESGCM 接口：现有 URL-safe Base64 32 字节随机密钥不变，每次使用 os.urandom(12) 生成新 nonce，存储 nonce 与带 128 位认证标签的二进制密文，固定 associated data 标识归档格式版本；额外体积 28 字节，不自行实现密码算法。不支持明文降级；正式对象改为 doubao-profile.tar.gz.enc。本轮原 Fernet 上传未确认保存，旧对象未覆盖。

远端 Tests 43012893373 在补充 no-first-run 后全部 13 项通过；同一测试此前 43012241551 在正确端口和启动参数下连接失败。故障来自首次启动引导，采用标准 no-first-run 跳过初始浏览器向导，仍为有头 Chrome、禁用沙箱，不修改指纹；临时启动日志和参数输出已清理。

真实二进制归档迁移 43013404238 的包体为 42,578,541 字节，已小于原始存储边界，但经大陆出口向 Supabase 上传在 120 秒后发生 ConnectionError。因此不能把此次异常直接归因于提供商容量，也不能断言换 R2 就能解决。将路由切换与浏览器生命周期明确绑定：浏览器期间维持全局中国大陆出口，关闭后恢复 Runner 默认路由再上传加密备份；显式 migrate 在读取旧档后恢复默认路由再写新档。它是按阶段切换，没有部署第二个代理或引入任意域名分流。


## Runner 域名分流（替代上面的全局/按阶段切换）

用户要求豆包经中国大陆，其余走 Runner。GitHub 检索核对时间为 2026-11-11：

| 候选 | 维护、许可 | 实现思路、依赖及边界 | 本次选择 |
| --- | --- | --- | --- |
| [tailscale/tailscale](https://github.com/tailscale/tailscale) | 38,922 stars，2026-11-11 提交，BSD-3-Clause；已有 issue 响应核对记录见前文 | 官方 App Connector 解析域名并广播 IP 路由，需要相应 Tailnet 配置；共用 IP 无法按域名区分 | 保留其已验证的 Exit Node/TUN；不引入 Connector 身份和全网 DNS 变更，见 appconnector-notes.md |
| [v2fly/domain-list-community](https://github.com/v2fly/domain-list-community) | 9,884 stars，2026-11-10 提交，MIT | 维护域名分类，需 V2Ray 等路由运行时；宽分类可能误带无关 CDN | 借鉴明确域名清单的设计，不引入代理运行时或整个供应商列表 |

另阅读 [mossdef-org/pbr](https://github.com/mossdef-org/pbr)（原 stangri/pbr）作为实现对照：19 stars，2026-11-09 提交，AGPL-3.0，因迁移后星数低不作为主要候选。OpenWrt 依赖 UCI/fw4，不能直接装到 Ubuntu；[issue #112](https://github.com/mossdef-org/pbr/issues/112) 记录同域名多策略 nftset 的限制。本次只有一个目标集合，不引入多出口策略生成器，也不复制其代码。实际使用的是 [dnsmasq 官方 nftset 接口](https://thekelleys.org.uk/dnsmasq/docs/dnsmasq-man.html) 以及 Ubuntu 已有的 nftables/ip rule。

规则仅存在于短命 Runner；本地 DNS 动态填 IPv4/IPv6 集合，nft output route 标记和专用 postrouting SNAT 交给 Tailscale 表 52，其余查 main。不得仅靠 `ip route get` 宣称成功：远端 network Probe 会实际比较普通 HTTPS 与临时目标 HTTPS 的公网出口，并检查 GitHub/PyPI/Supabase 走原网卡。详细规则、共用 IP 边界与清理步骤见 tailscale.md。


## 已观察到的 Chrome 组件缓存膨胀

真实归档从约 42 MB 增至 83.9 MB，目录统计显示主要新增量来自 optimization_guide_model_store（单组约 37.6 MB）、WasmTtsEngine（25.5 MB）和 OnDeviceHeadSuggestModel（7.9 MB）。按 Chromium 官方实现，前者为下载的模型仓库，WasmTtsEngine 为组件更新器安装的离线朗读引擎；本任务使用 eSpeak 生成音频。归档排除这三类可重建组件，继续保留整个根目录下的网站 Cookie、LocalStorage、IndexedDB、Service Worker 数据，以及 Safe Browsing/CertificateRevocation。迁移按实际归档的文件清单逐个回读比对。

来源：[Chromium 模型仓库路径](https://chromium.googlesource.com/chromium/src/+/9f653591077777c26d771184a67d647258fa7478/chrome/browser/optimization_guide/chrome_browser_main_extra_parts_optimization_guide.cc)、[Wasm TTS 组件安装器](https://github.com/chromium/chromium/blob/main/chrome/browser/component_updater/wasm_tts_engine_component_installer.cc)。Supabase Free 单文件上限为 [50 MB](https://supabase.com/docs/guides/storage/uploads/file-limits)，不通过关闭安全数据库或删网站会话数据挤进限制。

富文本残留回归在远端 Tests 43068013679 再次失败。固定 DrissionPage 4.1.1.4 的 clear() 调用 DOM.focus 后用 Ctrl+A/Delete，实际 contenteditable 仍可能拼接旧草稿。按标准 DOM Range 只选择该编辑器的内容，再用原生 Backspace 删除，保持网站收到正常输入事件；不直接改 textContent，也不改网站验证逻辑。继续使用上表已检索的 DrissionPage，不引入依赖。


## Issue #11：默认制卡数量与上游配置漂移

`/make` 按 `/make 5` 解析，显式数量和 next/random 沿用原有规则；默认值仍经过 MAX_CARDS 上限校验。手动 Make cards 的默认数量同步为 5。命令测试与真实 HTTP Webhook 测试覆盖默认 5 张和显式数量，不启动新的解析器或额外服务。

[原失败任务 43792473303](https://github.com/C0verSnow/LearnWords/actions/runs/43792473303) 与 [feature 分支复现 43794590784](https://github.com/C0verSnow/LearnWords/actions/runs/43794590784) 都在网络预检失败，生成步骤尚未开始。只读 SSH 检查确认：245 的 Tailscale 正常提供出口，但访问 www.cloudflare.com 的实际出口为 US；豆包和检查域名返回 198.18 假地址。OpenClash 当前运行配置只保留两条 245 的 Tailscale UDP 直连规则，缺少此前的 15 条域名直连规则。旧 reliability 脚本仍含真实 DNS 例外，但当前覆写入口没有调用它，运行配置也没有这些例外。尚未确定规则丢失的具体操作，不能仅凭文件时间归因。

这是预期配置与实际配置不一致的故障。通用处理顺序：确定唯一配置来源，通过正式持久入口生成，核对运行配置，再用真实 DNS、目标 HTTPS 出口与完整制卡流程验收；失败时保留校验并按备份回滚，不能删除 IP/CN 检查来让任务表面成功。

| 方案 | 取舍 |
| --- | --- |
| 恢复精确域名规则 | 保留 245 的其他代理需求；需维护清单，相关真实 DNS 例外影响其他设备对这些域名的解析。最小变更是追加现有自定义规则和覆写入口，保留新的 UDP 与嗅探配置。 |
| 245 整机绕过 OpenClash | 可使用已有设备访问控制，减少代理与 DNS 分流耦合；245 其他网站也将直连，需要先确认它是否仍需代理。 |
| 制卡专用直连网络 | 与家用代理配置隔离；需要独立网关或网络环境，超出本轮最小修复范围，不能未经用户选择直接实施。 |

本轮 GitHub 检索核对 [tailscale/tailscale](https://github.com/tailscale/tailscale)（39,174 stars，BSD-3-Clause，2026-11-15 有提交）与 [vernesong/OpenClash](https://github.com/vernesong/OpenClash)（28,219 stars，MIT，2026-11-15 有提交），并读取有维护者回复的 [Tailscale #16286](https://github.com/tailscale/tailscale/issues/16286) 和 [OpenClash #5310](https://github.com/vernesong/OpenClash/issues/5310)。Tailscale 管理内核 TUN 与路由；OpenClash 继续使用已有 Mihomo 内核和 Ruby 覆写，不增加第二个代理或新依赖。这些上游讨论只用于确认设计边界，不代表本次命中了同一个上游缺陷，也未复制其代码。

参考 [OpenClash 自定义覆写示例](https://github.com/vernesong/OpenClash/blob/master/luci-app-openclash/root/etc/openclash/custom/openclash_custom_overwrite.sh)、[设备访问控制实现](https://github.com/vernesong/OpenClash/blob/master/luci-app-openclash/luasrc/model/cbi/openclash/settings.lua)、[Mihomo DNS 配置](https://github.com/MetaCubeX/Meta-Docs/blob/main/docs/config/dns/index.md) 与 [预期状态和实际状态的核对思路](https://kubernetes.io/docs/concepts/architecture/controller/)。用户明确允许 245 本机方案不适用时修改路由器；真实 IP 直连也被上游送往 US 后，已在告知用户的情况下按备选方案修复两份路由器持久源文件，保留原 UDP 与嗅探配置。只有 dns、rules 两项运行配置变化，出口与真实 DNS 已恢复；备份和回滚见 [实际修复记录](openclash-245-split.md#2026-11-15issue-11-配置漂移修复)。不直接手改 OpenClash 生成的 config.yaml。


Issue #11 最终按用户追加要求改为 [JS 生成器](../scripts/generate_openclash_override.js) 产出独立 OpenClash 原生片段；原始配置恢复为用户指定的较早备份，加载过程只修改生成的运行配置。原自定义规则列表已撤回本轮直接追加，原覆写入口只新增加载独立片段，不在路由器安装 Node。[最终方案、原始文件哈希和验收](openclash-245-split.md#最终方案js-生成独立覆写原始配置恢复)记录了 23 项远端测试与真实 network Probe 的通过结果。

## Issue #13 豆包输入框缺失

- `tg-654645739` 的 Runner 安装、会话配置和 Tailscale 分流步骤通过。脚本进入制卡后识别到了登录控件并找到新对话按钮，但随后等了 15 秒仍找不到输入框。旧代码把这当成登录失效，跳过重试，把全部 5 个词标为失败。任务没有发布卡包。 [失败 Actions](https://github.com/C0verSnow/LearnWords/actions/runs/44453253892) · [任务清单](manifests/tg-654645739.json)
- `tg-654645740` 的代码和配置相同。上次没有交付，所以 `next` 再次选中 `ore`、`mineral`、`marble`、`quartz`、`granite`。这次 5 个词都生成了新的解释，成功发布 APKG、ZIP 和任务清单。 [成功 Actions](https://github.com/C0verSnow/LearnWords/actions/runs/44652711992) · [任务清单](manifests/tg-654645740.json) · [卡包](https://github.com/C0verSnow/LearnWords/releases/tag/learnword-tg-654645740)

两次任务的提交之间只新增了任务数据。失败运行没有保留当时页面，因此只能确认输入框没有匹配上。页面加载不完整、跳转或页面结构变化都可能造成这个结果。Tailscale 的退出警告发生在失败之后的清理阶段。

脚本现在把输入框缺失当作可重试错误。重试时回到豆包入口，同地址时显式刷新，再检查登录并开新对话。沿用现有 DrissionPage，参考上游对 `get()` 打开同地址时可能不触发导航的说明。 [DrissionPage #351](https://github.com/g1879/DrissionPage/issues/351)

远端 Chrome 回归用带登录控件但缺少输入框的测试页检查两种情况。第三次打开后有输入框时成功制卡。三次都找不到时把具体原因写入任务清单。旧版两种情况都只打开一次，修复后通过 24 项远端测试。已有回归继续检查页面明确拒绝发送时只送出一次请求。 [旧版回归](https://github.com/C0verSnow/LearnWords/actions/runs/44656585591) · [重试修复回归](https://github.com/C0verSnow/LearnWords/actions/runs/44656887431)

### 输入框的备用定位规则

- OpenCLI 的豆包适配器（Apache-2.0）给旧版 `textarea` 按测试标识、聊天容器和发消息提示分层定位。项目还提供浏览器桥接，历史 Issue 有发出请求后等待超时的记录。 [OpenCLI 适配器](https://github.com/jackwener/OpenCLI/blob/9bc5f5ca132ec4d4e48d7ee517d4303bf159e8e8/clis/doubao/utils.js) · [超时问题](https://github.com/jackwener/OpenCLI/issues/2240)
- Ophel（GPL-3.0）是浏览器扩展，记录了输入区域内的可访问性角色和 TipTap/ProseMirror 类名。维护者指出豆包不同页面的结构可能不同。 [Ophel 适配器](https://github.com/urzeye/ophel/blob/77dde8bc8ba644680a3ba00194a659b98e29346a/src/adapters/doubao-config.ts) · [页面结构讨论](https://github.com/urzeye/ophel/issues/771)
- universal-web-api（AGPL-3.0）用网页适配配置对接多站点。发布记录明确提到豆包从 `textarea` 换成 TipTap 后，旧规则失效。 [版本记录](https://github.com/lumingya/universal-web-api/releases) · [豆包配置](https://github.com/lumingya/universal-web-api/blob/17c217125d3c6ad2026d211e5662ccf764b563a3/config/sites/www.doubao.com.json)

LearnWords 沿用 DrissionPage，在原规则后按顺序检查五组备用候选。先查聊天标识直接挂在富文本元素上的情况和带聊天标识的 `textarea`，再查带文本框角色的聊天区域、TipTap 编辑器和带发消息提示的 `textarea`。保持原 15 秒查找时限。Chrome 回归覆盖七种页面结构，同时放入隐藏、禁用、只读和搜索控件，检查提示词发到了正确的编辑器，并清掉旧草稿。

新增的输入框和重试用例通过。已有的会话恢复用例在旧版和规则版各出现过一次等待回复超时。本轮用同一版业务代码单独重复该用例三次，再跑完整 25 项，均通过。超时没有再次出现，之前两次的具体原因仍未确定。 [诊断运行](https://github.com/C0verSnow/LearnWords/actions/runs/44658355192)

## Issue #15 渲染等待超时与日志/TG 统计核对

- 任务 `tg-654645744` 的真实运行日志显示：`drought` 第 1 次尝试在约 32.7 秒后报 `RuntimeError`，第 2 次在约 5.5 秒后报 `ElementLostError`，第 3 次在约 137.3 秒后报 `TimeoutError`（`timeout: 120`）；而随后的 `flooding`、`torrent`、`earthquake`、`seismic` 4 个词均在 11–18 秒内成功。 [Actions 日志](https://github.com/C0verSnow/LearnWords/actions/runs/45750175852/job/139675787905) · [任务清单](manifests/tg-654645744.json) · [Release](https://github.com/C0verSnow/LearnWords/releases/tag/learnword-tg-654645744)
- 根因一（冷启动渲染与等待时间不足）：冷启动打开或刷新豆包页面后未等待 `document.readyState === "complete"` 及前端水合稳定即操作 `new_chat`、输入框或发送按钮，导致节点未就绪（`RuntimeError`）、水合期间节点被替换（`ElementLostError`）或未真正发出消息后干等 120 秒超时（`TimeoutError`）。现将 `timeout` 延长至 180 秒，新增 `page_timeout: 30` 与 `render_settle: 1.0`，在打开、刷新及新建对话后等待页面就绪与渲染稳定，等待发送按钮可见且非 `aria-disabled` 再点击，并对 `ElementLostError` 做局部重定位重试。
- 根因二（日志与 TG 汇报看起来“账目不一致”）：核对 `docs/manifests/tg-654645744.json`、`docs/explanations/`（仅有 4 个成功词的 JSON）和 Release（APKG 实际 4 张卡）可知，**TG 播报“请求 5、已制卡 4、失败 1”与后台实际制卡数完全一致**；造成误解的原因是 `src/main.py` 在重试循环结束后无论成败都无条件打印 `已处理 1/5：drought`。现改为成功时打印 `已制卡 ...`，失败用尽重试时打印 `已跳过 ...（失败：...）` 并附带当前成功/失败累计计数，使 Actions 日志与 TG 通知完全一致。

## Issue #17 词根词源、同根家族与记忆小梗规则

- 在保留原有 6 个必填解释字段（`Intuition`、`Meaning`、`Usage`、`Examples`、`Comparison`、`MemoryTip`）及 eSpeak NG 英美音标与发音的基础上，追加 2 个可选字段 `Etymology`（词根与词源）和 `WordFamily`（同根家族）。
- 提示词明确要求全程使用大白话、避免学术黑话，将 `MemoryTip` 升级为接地气的记忆小梗；同时明确 `Etymology` 和 `WordFamily` 按词条实际情况填写，对没有清晰词根或同根词的词条允许留空 `""`，绝不硬编，也不让豆包返回音标或音频。
- `parse_content` 对原有 6 个字段保持非空字符串校验，对 2 个可选字段允许缺省、`None` 或空字符串并统一归一化为 `""`（仅在传入非字符串类型时报错），从而完全兼容仓库内既有 `docs/explanations/*.json` 旧缓存。
- `src/anki.py` 将模型升级为 `LearnWord v2`（`MODEL_ID = 1794210803`，GUID 命名空间 `LearnWord-v2`，牌组仍沿用 `DECK_ID = 1794210802` 的 `LearnWord`），避免导入 Anki 时与旧 11 字段 `LearnWord v1` 模型字段数冲突。`templates/back.html` 使用 Anki 原生 Mustache 条件区块 `{{#Etymology}}...{{/Etymology}}` 和 `{{#WordFamily}}...{{/WordFamily}}`，有内容才展示对应小节。不引入新依赖。

## Issue #19 本机 Docker 扫码登录恢复与 `authenticated` 选择器适配

- **现象与根因**：[失败制卡 49071100624](https://github.com/C0verSnow/LearnWords/actions/runs/49071100624) 报 `豆包登录未确认，请重新登录并检查 authenticated 选择器`。使用远端 `login-session.yml` 截图转传二维码存在二维码快速过期问题；用户明确要求改用「本机 Docker 启动 Linux Chromium 实时扫码 -> 停容器后加密上传」方案。扫码上传新档案后，在 `main` 分支跑 [Probe 49076446190](https://github.com/C0verSnow/LearnWords/actions/runs/49076446190) 的私有诊断证实：Docker 收集的加密档案已在全新 Ubuntu 24.04 Runner 成功恢复登录（侧边栏完整显示历史对话和当前账号，且 `data-testid="chat_header_avatar_button"` 头像可见、`to_login_button` 消失），但豆包新版侧边栏移除了外层 `[data-sidebar-footer-account-menu]` 容器属性，导致旧选择器 `css:[data-sidebar-footer-account-menu] [data-testid="chat_header_avatar_button"]` 误判为未登录。
- **GitHub 开源检索与比较（2026-12-13）**：

| 候选项目 | 维护与许可 | 实现思路与依赖 | 取舍与采用方式 |
| --- | --- | --- | --- |
| [linuxserver/docker-chromium](https://github.com/linuxserver/docker-chromium) | 419 stars，2026-12-05 提交，GPL-3.0；[issue #80](https://github.com/linuxserver/docker-chromium/issues/80) 有成员回复 | 预构建 Linux Chromium + Selkies/Web GUI（端口 3000），支持 `PUID/PGID` 与 `/config` 持久化用户目录，跨 arm64/amd64 | 采用固定 SHA-256 摘要镜像，仅绑定 `127.0.0.1:3000`，以 `--password-store=basic` 启动；不把会话写入镜像 |
| [SeleniumHQ/docker-selenium](https://github.com/SeleniumHQ/docker-selenium) | 8,664 stars，2026-12-13 提交，Apache-2.0（仓库含复合许可声明） | Selenium Grid + VNC/noVNC 浏览器容器，绑定 WebDriver/Selenium 运行时 | 本仓库基于 DrissionPage + CDP，不引入 Selenium 驱动层 |
| [C0verSnow/TGMusic](https://github.com/C0verSnow/TGMusic/tree/main/scripts) | 同组织已验证模板（[docker_login.py](https://github.com/C0verSnow/TGMusic/blob/main/scripts/docker_login.py)、[docker_session.py](https://github.com/C0verSnow/TGMusic/blob/main/scripts/docker_session.py)） | `browser` + `observer` + `uploader` 三阶段 Compose 编排，宿主校验容器正常停止（非 `Running` 且退出码非 `137`）后再加密上传 | 借鉴架构并适配 LearnWords 的 Infisical `/learnwords/github-actions`、`config.yaml` 选择器与 `src/session.py` 的 AES-256-GCM + Supabase Storage 归档格式，不改动现有存储后端 |

- **改动要点**：
  1. `config.yaml` 将 `authenticated` 更新为 `css:[data-testid="chat_header_avatar_button"]`，兼容豆包新旧侧边栏布局（未登录页面实测 0 命中，登录页面稳定命中）。
  2. `src/session.py` 为 `save_profile` 增加可选 `profile_dir`、`ini_path`、`encrypted_copy` 参数并新增 `check_profile_storage`，保持原有 tar.gz + AES-256-GCM + `PROFILE_AAD` 归档结构与排除规则完全不变。
  3. 新增 `docker-compose.login.yml`、`scripts/docker-login.sh`、`scripts/docker_login.py`、`scripts/docker_session.py`、`scripts/docker-entrypoint.sh`，并补齐 `tests/test_docker_login.py` 远端回归测试。
- **远端验收**：[Probe 49077156541](https://github.com/C0verSnow/LearnWords/actions/runs/49077156541) 在全新 Ubuntu 24.04 Runner 解密 Docker 收集的档案并确认登录，40.4 秒完成 `approach` 真实查询并刷新加密归档（1,853,865 字节）；[Tests 49077156024](https://github.com/C0verSnow/LearnWords/actions/runs/49077156024) 全部 31 项测试通过。未执行本地编译或本地测试。

## Issue #21 豆包发送失败、DNS CNAME 漏分流、页面加载中止与水合切框根因修复

- **现象与复盘**：PR #20 合并后，用户触发 `/make` 任务 `tg-654645764`（[Make cards 49077960307](https://github.com/C0verSnow/LearnWords/actions/runs/49077960307)）时 5 个词全部报 `豆包发送失败，请检查网络出口或页面验证后再重试`。日志显示第 1 词 `hail` 先耗时约 239 秒报 `TimeoutError`，第 2 次重试 49 秒后命中 `[data-testid="message_box_failed_icon"]` 触发 `LoginExpired` 立即终止整批，且退出时仍将失败态的 27.7 MB 档案覆盖上传到 Supabase。
- **远端分步诊断定位的 6 个连锁问题**：
  1. **`systemd-resolved` 追查 CNAME 导致豆包 Frontier WebSocket 与核心域名漏分流（`message_box_failed_icon` 主因）**：[Probe 49086396568](https://github.com/C0verSnow/LearnWords/actions/runs/49086396568) 的 `dnsmasq` 查询日志实锤：`systemd-resolved` 在收到 `dnsmasq` 返回的 CNAME 后会剥离附带 A 记录、单独向 `127.0.0.1` 二次查询 CNAME 目标——`wss*.doubao.com -> direct.frontier-doubao-broker-v4.hl.bytelb.net`、`www.doubao.com -> l7-online-self-max.s.dsa.cdnbuild.net` 以及 `99uri.com` / `bytetcc.com` / `ibytedapm.com` / `bytedance.com` / `byteimg.com` / `byteacctimg.com` 共 10 余个 CNAME 目标均未匹配 `doubao-domains.txt`，全部落到 Runner 美区直连 DNS 且 IP 不进 `@doubao4`，导致豆包 Frontier WebSocket 绕开 Tailscale 大陆出口直接失败并弹出 `message_box_failed_icon`。
  2. **DrissionPage 30 秒 `page_load` 中止重载风暴**：[Probe 49080902385](https://github.com/C0verSnow/LearnWords/actions/runs/49080902385) 抓到 `page.get()` 在默认 `normal` 模式 + `page_load = 30s` + `retry_times = 3` 下反复中止在途请求（55 条 `net::ERR_ABORTED`，拖满 162 秒导致页面空白误报未登录）；[Probe 49080072559](https://github.com/C0verSnow/LearnWords/actions/runs/49080072559) 则在第 1 次中止后重载导致页面未水合完、发送按钮保持禁用。
  3. **无公网 IPv6 目标 AAAA 拖慢与 TUN 上未限流 QUIC**：大陆出口无公网 IPv6，但 `doubao.com` 与 CDN 返回 5–12 条 `240e:...` AAAA 记录进入 `@doubao6` 经 DERP 空等回退；同时 Chrome QUIC（UDP 443）不经过 `lw_mss` 的 TCP SYN MSS 钳制。
  4. **SSR `<textarea>` 切换 TipTap `contenteditable` 吞点击与草稿滞留**：[Probe 49082055319](https://github.com/C0verSnow/LearnWords/actions/runs/49082055319)、[49083934537](https://github.com/C0verSnow/LearnWords/actions/runs/49083934537)、[49084393553](https://github.com/C0verSnow/LearnWords/actions/runs/49084393553) 与 [49087023651](https://github.com/C0verSnow/LearnWords/actions/runs/49087023651) 证实脚本抢先命中未水合的 SSR `<textarea>` 或在水合切框瞬间点击发送，导致发送按钮禁用或草稿留在框内干等 180 秒触发 `TimeoutError`；[Probe 49086200911](https://github.com/C0verSnow/LearnWords/actions/runs/49086200911) 另发现水合瞬间点击会抛 `DrissionPage.errors.NoRectError`。
  5. **单次偶发发送失败被一刀切误判为 `LoginExpired`**：[Probe 49081550748](https://github.com/C0verSnow/LearnWords/actions/runs/49081550748) 证实 `message_box_failed_icon` 出现时 `authenticated` 仍为真、`/im/message/send_rate_limit` 返回 `200 / is_limit: false`、页面无任何验证/频控弹窗、也无 `710022004` / `STREAM_ERROR` / `semantic_reasoning`。旧逻辑对所有失败图标无条件抛 `LoginExpired`，导致单次失败直接杀死整批 5 个词。
  6. **失败会话覆盖上传档案且缺乏安全诊断输出**：`wait_for_answer` 触发 `failed` 图标及 `generate_cards` 0 词成功时未置 `persist = False`，把失败态档案写回 Supabase；同时 `parse_content` 未兼容豆包在 JSON 外层附带少量寒暄文字的情况。
- **GitHub 开源检索核对（2026-12-13）**：核对上游 [g1879/DrissionPage](https://github.com/g1879/DrissionPage)（`DrissionPage/_configs/chromium_options.py`、`DrissionPage/_units/listener.py`、`DrissionPage/_units/clicker.py`）确认 `set_load_mode("eager")`、`set_timeouts(page_load=...)`、`click(by_js=...)`、`listen.listening` 与 `listen._caught` 队列接口（并确认 4.1.1.4 仅 attach 单页 target、未自动挂载 SharedWorker/WebSocket）；同时检索并对照维护活跃且许可证明确的豆包网页适配项目——[XDTrees/dsh-xdpool](https://github.com/XDTrees/dsh-xdpool)（MIT，705 stars，2026-12-12，核实新版 `/chat/completion` 三行 SSE 与 `710022004 rate limited`）、[jackwener/OpenCLI](https://github.com/jackwener/OpenCLI)（Apache-2.0，33,260 stars，2026-12-09）、[linuxhsj/openclaw-zero-token](https://github.com/linuxhsj/openclaw-zero-token)（MIT，5,216 stars，2026-09-24）、[smart-open/TraeWorkAssistant](https://github.com/smart-open/TraeWorkAssistant)（MIT，635 stars，2026-12-10）、[foxhui/WebAI2API](https://github.com/foxhui/WebAI2API)（MIT，1,440 stars，2026-07-10）、[lumingya/universal-web-api](https://github.com/lumingya/universal-web-api)（AGPL-3.0，553 stars，2026-11-26）、[LauZzL/doubao-downloader](https://github.com/LauZzL/doubao-downloader)（GPL-3.0，1,812 stars，2026-12-12），不引入新依赖、不复制第三方源码。
- **核心改动**：
  1. `scripts/tailscale_split.py` & `.github/workflows/make-cards.yml`：分流启动时记录原 `/etc/resolv.conf` 符号链接，临时停止 `systemd-resolved` 并令 `/etc/resolv.conf` 直指 `127.0.0.1`（`dnsmasq`），彻底消除 CNAME 二次直查泄漏（收尾 `stop` 时停 `dnsmasq`、恢复原符号链接并重启 `systemd-resolved`）；当 `TS_EXPECTED_IPV6` 为空时增加 `chain lw_v6_reject` 促成毫秒级 IPv4 回退；`make-cards.yml` 补齐 `SESSION_MODE` 的 `profile` 兜底。
  2. `src/doubao.py` & `config.yaml`：将 TipTap/contenteditable 候选提至 `<textarea>` 之前，且 `find_chat_input` 优先等待 TipTap 水合（至多 `min(20s, page_timeout * 0.7)`）再回退 `<textarea>`；启用 `set_load_mode("eager")`、`page_load >= 60s`、`--disable-quic`；全链路点击捕获 `(ElementLostError, NoRectError)` 并校验 `has_rect`；发送按钮持续禁用超过 5 秒时唤醒 `onChange`；发送后若按钮进入禁用提交态则先静等至多 15 秒不打扰编辑器，若草稿持续滞留则在 `page_timeout` 窗口内交替补点、`by_js=True`、`Enter` 与重触发输入，仍未提交则快速抛可重试的 `SendFailed`（不再空等 180 秒）；按可见性与发送前基线区分真实风控/登录失效（`LoginExpired`，禁 `persist` 并熔断整批）与单次偶发失败（`SendFailed`）。
  3. `src/main.py`、`src/content.py`、`scripts/session.py`：引入跨词 `needs_reopen`；整批 0 词经浏览器生成成功时禁止覆盖上传档案；日志附无敏感字段的诊断摘要；`parse_content` 兼容带前后缀文本包裹的 JSON 对象；Probe 失败（捕获全部异常）禁 `persist` 并输出脱敏 DNS/WS/发送探测摘要，同时支持 `SendFailed` 单次 `reopen=True` 重试验证（`LoginExpired` 仍零重试失败）。
  4. `tests/test_browser.py`、`tests/test_cards.py`：新增 5 项真实 Chrome 回归（偶发发送失败重试与 0 成功不上传、`<textarea>` 切 TipTap 吞点击自动补点、SSR 延迟水合 `<textarea>` 自动唤醒 `onChange`、SSR `<textarea>` 优先等待 TipTap 与滞留草稿快速抛 `SendFailed`、历史残留 `#failed` 基线与外部监听 `710022004` 熔断）及包裹文本 JSON 解析测试。
- **远端验收**：
  - [Probe 49086797720](https://github.com/C0verSnow/LearnWords/actions/runs/49086797720)：绕过 `systemd-resolved` CNAME 追查后 `dns_direct` 全部豆包 CNAME 泄漏清零，首次尝试 **56.6 秒** 完成登录恢复（8.0 秒）与 `approach` 真实查询（`编辑器：div`）。
  - [Probe 49088017524](https://github.com/C0verSnow/LearnWords/actions/runs/49088017524)：第 1 次冷加载草稿滞留在 34.6 秒快速抛 `SendFailed`（未干等 180 秒），自动 `reopen=True` 后第 2 次 **52.3 秒** 完成 `approach` 真实查询（总耗时 97.7 秒，`编辑器：div`，零 CNAME 泄漏、零 `failed_icon`）。
  - [Tests 49087687542](https://github.com/C0verSnow/LearnWords/actions/runs/49087687542) 与 PR 最终提交 `Tests` 全部 36 项测试通过。未执行本地编译或本地测试。
