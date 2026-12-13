# 本文档为4象限的任务清单，全文书写大白话

## 问题1及解决模板：Actions 只显示退出码

- [1795139443] 遇到的问题是失败日志只给退出码，具体原因在任务清单里。先确认失败步骤和运行的提交，再查 manifest 和检查点，最后对比同一批词的成功运行与代码差异。

## 问题2及解决模板：浏览器打开同一个地址时页面可能不刷新

- [1795139612] 重试如果还在原地址，直接刷页面。如果已经跳到另一个地址，就先回入口。用真实 Chrome 测试核对每次重试都访问了页面。

## 问题3及解决模板：改版后旧规则找不到输入框

- [1795139912] 先去 GitHub 查有维护的网页适配项目，确认不同版本用过什么控件。保留原规则优先，在原等待时间内加范围明确的候选。用真实 Chrome 测试隐藏、禁用、只读和无关控件会被跳过，再确认新旧输入框都能提交。

## 问题4及解决模板：Chrome 有时点完按钮却没有回答

- [1795140349] 同一个有真实 Chrome 的会话恢复测试有时通过、有时超时。先用失败时的点击目标、按钮就绪和回复状态找出是哪一步，再针对这一步补回归。

## 问题5及解决模板：冷启动渲染未稳就操作控件导致超时和日志误导

- [1795666690] 遇到的问题是页面刚打开或刷新时前端还在渲染，直接点按钮会报节点丢失或未找到，随后超时；同时日志无条件打印“已处理”，让人误以为失败的词也成功了。通用解决步骤：先等页面加载完成并多等 1 秒让渲染稳定，确认按钮不是禁用状态再点，节点丢失时在当前步里重找一次；日志里把“已制卡”和“已跳过”分开写清楚并带上累计成功/失败数。

## 问题6及解决模板：远端截图传二维码容易过期，且网页改版外层容器导致已登录被误判

- [1797143476] 遇到的问题有两个：一是用远端 Actions 截图再转传二维码，一来一回几分钟二维码就过期；二是豆包新版侧边栏去掉了外层 `[data-sidebar-footer-account-menu]` 属性，就算档案恢复登录成功，旧选择器还是会报“登录未确认”。通用解决步骤：扫码登录改用本机 Docker 跑 Linux Chromium（`bash scripts/docker-login.sh`，打开 `http://127.0.0.1:3000` 实时扫码，确认登录后先正常停整个容器再加密上传）；遇到“登录未确认”时先看私有诊断截图和控件列表，如果头像 `data-testid="chat_header_avatar_button"` 已经出现而登录按钮消失，说明是外层选择器过严，优先放宽到稳定的内部 `data-testid` 并用远端 Probe 实测验证。

## 问题7及解决模板：Tailscale 分流 CNAME 漏走直连、加载中止风暴、水合切框与偶发发送失败误杀整批

- [1797151224] 遇到的问题有五个连锁环节：一是 Ubuntu Runner 上的 `systemd-resolved` 收到 `dnsmasq` 返回的 CNAME 后，会单独二次直查 CNAME 目标（如 `wss*.doubao.com -> direct.frontier-doubao-broker-v4.hl.bytelb.net`、`www.doubao.com -> l7-online-self-max.s.dsa.cdnbuild.net` 等 10 余个 CNAME），绕过 `doubao-domains.txt` 走美区直连 DNS 且不进 `@doubao4`，导致豆包 Frontier WebSocket 失败弹出 `message_box_failed_icon`；二是 DrissionPage 默认 `normal` 模式叠加 `page_load = 30s` 和 `retry_times = 3` 在 DERP 下反复中止重载页面，且无公网 IPv6 目标 AAAA 空等回退、QUIC 绕开 TCP MSS 钳制；三是抢先命中未水合的 SSR `<textarea>` 或水合切框吞点击/抛 `NoRectError`，导致发送按钮置灰或草稿滞留干等 180 秒；四是把所有 `message_box_failed_icon` 一刀切抛成 `LoginExpired` 直接杀死整批 5 个词；五是失败退出时仍把失败态档案写回 Supabase。通用解决步骤：分流期间停 `systemd-resolved` 并令 `/etc/resolv.conf` 直指 `127.0.0.1`（收尾按基线恢复），无公网 IPv6 时用 `lw_v6_reject` 本地快拒 `@doubao6`；浏览器切 `eager`、`page_load >= 60s` 并加 `--disable-quic`；优先等 TipTap 水合最多 20 秒再回退 `<textarea>`，点击全链路防 `(ElementLostError, NoRectError)`；点完发送后按钮置灰先静等 15 秒不打扰，若草稿仍滞留在 `page_timeout` 内补点/回车仍未提交就快速抛可重试 `SendFailed`；命中失败图标先查登录态、页面风控词与 `send_rate_limit`/`chat/completion`，仅真风控或登录失效才抛 `LoginExpired` 停整批并禁回写档案，0 词经浏览器成功时同样禁覆盖档案。

## 想做：

- [1797151224] 等待 PR #22 最终提交的远端 `Tests` 通过后，合并 PR #22 到 `main` 并关闭 Issue #21。

## 做完：

- [1795139443] 同步 LearnWords 到本地，在 feature/issue-13-doubao-retry 上工作。对比两次 Actions、任务清单和成功的 Release，确认运行之间只有任务数据变化。
- [1795139443] 查了仓库历史 PR，确认登录未确认和豆包明确拒绝发送时的停止逻辑。查过 DrissionPage 上游，沿用现有浏览器和页面导航接口。
- [1795139612] 开了 PR #14，给旧版脚本加上真实 Chrome 回归。随后修好输入框缺失时直接结束整批的问题，默认每个词最多试三次。
- [1795139612] 更新 README 和设计文档，把两次运行的区别、重试和手动恢复方式写清楚。按四类重新整理了任务记录。
- [1795139912] 旧版 Chrome 回归确认两种缺输入框场景都只打开一次。重试修复后的远端 24 项测试全部通过。成功历史卡包也已核对，含 5 张卡、5 条笔记和 10 个 WAV。
- [1795139912] 按用户补充先查了 OpenCLI、Ophel 和 universal-web-api 的豆包适配。加了五组备用定位规则，覆盖七种页面结构的回归也已写好。来源和取舍记到设计文档。
- [1795140349] 最终规则版的 25 项远端测试中，输入框和重试用例通过，已有的会话恢复测试偶发超时。回查旧代码也发生过同一错误。
- [1795140789] 远端诊断把会话恢复用例单独跑了三次，再跑完整 25 项，全部通过。超时没有再出现。移除临时诊断和重复步骤，保留全部原有断言。
- [1795666690] 查完 Actions 运行 45750175852 日志、tg-654645744 清单和 Release：drought 前两次失败是冷启动页面没渲染稳就点按钮导致 RuntimeError 和 ElementLostError，第三次 120 秒 TimeoutError 没发出或没等到回答；后面 4 个词都成功了，TG 汇报的“请求5、已制卡4、失败1”是对的，错在日志无条件打印了“已处理 1/5：drought”。
- [1795666690] 改好 config.yaml（timeout 延到 180 秒，加 page_timeout 30 秒和 render_settle 1 秒）、src/doubao.py（等页面加载稳定、节点丢失重找、发送前等按钮可用）和 src/main.py（日志区分“已制卡”和“已跳过”），并补了测试和 README、设计文档。
- [1796644895] 同步 LearnWords 到本地并切到 feature/issue-17-etymology-rules，和用户确认两个关键点：保留原有 6 字段并追加可选的词根词源、同根家族两字段，Anki 模型升为 v2 兼容旧缓存；音标继续沿用现有 eSpeak NG 英美音标与发音。
- [1796644992] 改完 src/content.py（追加可选 Etymology 和 WordFamily、更新大白话+词根词源+同根家族+记忆小梗提示词、兼容旧 6 字段缓存）、src/anki.py（升级 LearnWord v2 模型避免和旧 v1 字段数冲突）、templates/back.html（条件显示词根与词源和同根家族、记忆提示改记忆小梗），并补完 tests/test_cards.py、README.md 和 docs/design.md。
- [1797143476] 克隆 LearnWords 到本地并切出 `feature/issue-19-docker-login`；清理 Supabase 临时 `login/49f81262-1540-4e5f-97c8-7ae39664d878/` 对象，在 GitHub 检索比较 `linuxserver/docker-chromium`、`SeleniumHQ/docker-selenium` 并参考 `C0verSnow/TGMusic` 实现本机 Docker Linux Chromium 扫码登录与加密上传脚本。
- [1797143476] 启动本机 OrbStack 并运行 `scripts/docker_login.py`，用户在 `http://127.0.0.1:3000` 实时扫码完成豆包登录；脚本自动校验容器正常停止、加密上传 `doubao-profile.tar.gz.enc`（212 个文件，1,483,535 字节）并清理本机明文临时目录。
- [1797143476] 排查 `main` 分支 `probe-session.yml`（49076446190）私有诊断，确认 Docker 档案在新 Ubuntu Runner 已恢复登录，定位豆包新版侧边栏去掉 `[data-sidebar-footer-account-menu]` 导致旧选择器误判，已更新 `config.yaml` 为 `css:[data-testid="chat_header_avatar_button"]` 并补完测试与文档。
- [1797143732] 开启 PR #20，远端 `probe-session.yml`（49077156541）在新 Runner 成功解密恢复登录并在 40.4 秒完成 `approach` 真实查询，远端 `tests.yml`（49077156024）全部 31 项测试通过，PR #20 已合并至 `main` 并关闭 Issue #19。
- [1797151224] 同步最新 `main` 并切出 `feature/issue-21-doubao-send-failure` 开启 PR #22；完整复盘 `tg-654645764`（`49077960307`）日志与 manifest，结合匿名域名 Probe（`49079576768`）及多轮远端会话 Probe（`49080072559`、`49080902385`、`49081550748`、`49082055319`、`49083934537`、`49084393553`、`49085768089`、`49086200911`、`49086396568`、`49087023651`、`49087683634`）查实全部 6 个连锁根因（核心包含 `systemd-resolved` 追查豆包 CNAME 漏走美区直连导致 `message_box_failed_icon`）。
- [1797151224] 在 GitHub 核对 `g1879/DrissionPage` 与 `XDTrees/dsh-xdpool`、`jackwener/OpenCLI`、`linuxhsj/openclaw-zero-token`、`smart-open/TraeWorkAssistant`、`foxhui/WebAI2API`、`lumingya/universal-web-api`、`LauZzL/doubao-downloader`，落地 `scripts/tailscale_split.py`、`src/doubao.py`、`src/main.py`、`src/content.py`、`scripts/session.py`、`config.yaml`、`.github/workflows/make-cards.yml` 修复并补齐 5 项真实 Chrome 回归和文档。
- [1797151224] 远端实测验收全部跑通：`Probe 49086797720`（零 CNAME 泄漏，首次 56.6 秒直通，`编辑器：div`）、`Probe 49088017524`（冷启动草稿滞留 34.6 秒快失败后 `reopen=True` 第 2 次 52.3 秒自愈通过，总计 97.7 秒，零 CNAME 泄漏、零 `failed_icon`），以及 `Tests 49087687542` 全部 36 项测试通过。

## 没做：

- [1797151224] 按仓库约定未执行本地构建、编译或本地测试，全部交由远端 GitHub Actions `tests.yml` 与 `probe-session.yml` 验证。
- [1797151224] 本机受 macOS 局域网权限边界限制未直连 SSH `192.168.1.245`，未改动大陆出口服务器与路由器配置（远端分流预检与多轮真实 Probe 已验证大陆出口正常）。

## 在做：

- [1797151224] 按规范在最终提交前重整 `tasklist.md` 与文档并推送 PR #22，待最终 `Tests` 绿灯后合并 PR 并关闭 Issue #21。
