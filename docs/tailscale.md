# 豆包大陆出口部署与故障处理

## 当前方案

GitHub-hosted Ubuntu 24.04 Runner 执行 Python、Xvfb、有头 Chromium 和 DrissionPage。大陆服务器只运行 Tailscale Exit Node，豆包目标流量由 tailscale0 和 Tailscale 路由转发，其余流量保持 Runner 原出口，不在 Chrome 配置 HTTP/SOCKS 代理，不再启动 mihomo。

当前服务器为 `192.168.1.245`，Tailscale IPv4 为 `100.124.220.89`。这两个地址用途不同，Runner 使用后者。服务器处于 NAT 后不影响方案，Tailscale 可直连或经 DERP 中继；没有承诺带宽与延迟。

OpenWrt `192.168.1.1` 已有 OpenClash。2026-11-11 按用户要求取消服务器 Wi-Fi MAC 的整机绕过，恢复正常规则分流；只对来源 `192.168.1.245` 的豆包清单域名和 `www.cloudflare.com` 出口检查优先直连。目标域名返回真实 DNS 地址，并开启域名嗅探以识别 Runner 发来的真实 IP 连接。服务器访问 Google、YouTube 仍走原有代理规则；远端 network Probe 已确认 Tailscale 目标路径为 CN。配置位置、备份与验收见 [245 分流记录](openclash-245-split.md)。OpenWrt 不安装 Tailscale，原因见 [评估](tailscale-openwrt-assessment.md)。

## 从零部署

1. 在中国大陆 Linux 服务器执行 `sudo bash scripts/setup_exit_node.sh`。脚本只在缺少 Tailscale 时从官方源安装，持久开启 IPv4/IPv6 转发并广播出口。首次登录需先执行 `sudo tailscale up` 并完成官方登录。
2. 检查脚本的公网 IPv4 和 `loc=CN`。若仍是境外出口，先检查上游路由器代理和 DNS 劫持，不能把物理位置当作实际出口。
3. 在 Tailscale Machines 找到该服务器，批准 **Use as exit node**。服务器只提供出口，不需要广播家中网段，也不需要开放内网 SSH 给 CI。
4. 为 Runner 定义 `tag:learnwords-ci`，标签所有者为管理员。对该来源只授权 `autogroup:internet`；现有的 `src: ["*"]` 全网放行规则会覆盖这个限制，必须按现有用户及旧标签收窄，保留其他设备权限。新 Runner 不应能访问 `100.124.220.89:22` 或路由器管理口。
5. 创建 LearnWords 专用 OAuth，只选 **Auth Keys / Write**，并限定 `tag:learnwords-ci`。不要借用其他项目的凭据。官方 GitHub Action 创建临时节点，工作流结束后退出并清理节点。
6. 保存下表配置到本仓库 `.env`、私有 Infisical 和 GitHub Actions；不要把真实值写入仓库、工作流输入、Issue 或日志。`BROWSER_PROFILE_KEY` 是 `base64.urlsafe_b64encode(os.urandom(32)).decode()` 生成的 URL-safe base64 32 字节随机密钥；丢失就无法解密已有归档，必须私有备份。
7. 手动运行 **Tests**，只在远端执行测试。随后运行 **Probe browser access and session**，先选择 `network`，确认 TUN、IPv4/IPv6、DNS、实际出口及豆包 HTTP。
8. 对现有未加密对象，只运行一次 Probe 的 `migrate`。它读取旧 `doubao-profile.tar.gz`，加密到独立对象，下载解密回读比对；不会打开浏览器，也不会重新发送短信。
9. 运行 Probe 的 `session`：新 Runner 解密完整用户目录，启动有头 Chrome，核对 Chrome 出口、登录、发送一次 approach 并解析完整内容。关闭后经 Runner 原出口加密保存更新。应再用一个新 Runner 复验。
10. 只有会话确实失效时才重新登录。**推荐方式**是在本机执行 `bash scripts/docker-login.sh`（详见下文“本机 Docker 扫码恢复登录态”），打开 `http://127.0.0.1:3000` 在 Linux Chromium 容器里直接扫码，脚本检测登录态有效后自动正常停止容器、加密打包 `chrome.ini` 与完整用户目录并上传私有 Supabase，同时清理本机明文临时目录。远端 **Login Doubao session** 仍保留作为备用通道（`login_id` 使用 UUID，通过私有 Supabase 单次指令交互）。遇站点本人验证，先完成验证，不能把登录页能打开算作登录成功。
11. 真实 Probe 通过后，用 **Make cards** 制作一个词，核对 Release ZIP/APKG/manifest 与音频。Telegram 仍按既有 Vercel 入口使用相同工作流；Anki 客户端导入由用户另机验收。

工作流均为手动入口；以后增加 `schedule` 时应沿用同一并发组和私有配置。当前没有自动定时发送豆包请求。

## 配置清单

| 名称 | GitHub 类型 | 用途 |
| --- | --- | --- |
| TS_OAUTH_CLIENT_ID | Secret | LearnWords 专用 OAuth client ID |
| TS_OAUTH_SECRET | Secret | 只可注册指定标签的临时节点 |
| BROWSER_PROFILE_KEY | Secret | 完整目录归档的 AES-256-GCM 密钥 |
| SUPABASE_URL | Secret | 已有私有会话项目 |
| SUPABASE_SERVICE_ROLE_KEY | Secret | 已有私有 bucket 的对象读写 |
| TS_EXIT_NODE | Variable | 服务器 Tailscale IPv4，当前 100.124.220.89 |
| TS_EXPECTED_IPV4 | Variable | 服务器实际公网 IPv4；宽带地址变化后重新核对并更新 |
| TS_EXPECTED_IPV6 | Variable，可空 | 服务器实际公网 IPv6；服务器没有公网 IPv6 时留空 |
| SESSION_MODE | Variable | 生产使用 profile |
| SUPABASE_SESSION_BUCKET | Variable，可选 | 默认 browser-sessions，必须为私有 bucket |
| SUPABASE_PROFILE_OBJECT | 工作流固定 | doubao-profile.tar.gz.enc |
| CHROME_PATH | 自动发现 | Runner 镜像中的 Chrome 路径 |

Telegram、GitHub 发布凭据沿用 README 配置。生产 Secrets 不注入不可信 PR；Tests 不需要真实账号和 Tailscale 授权。

## 用户目录与加密

源配置为 `configs/dp.ini`；运行时独立保存在 `.session/doubao-browser/chrome.ini`。完整 User Data 根目录为 `.session/doubao-browser/profile/`，包含 `Local State`、`Default/` 和其他会话数据。ini 不能代替用户目录，不能只保存 `Default/`。

关闭 Chrome 后，Python 将 ini 与整个根目录 gzip 打包，排除普通缓存、可重新下载的预测/搜索建议模型和离线语音引擎、锁、socket 与符号链接，再用 AES-GCM 认证加密上传。恢复时先验证并解密，再用 tarfile 的 data filter 解压；密钥错误或文件被篡改就停止，不降级到明文。新对象只存于已有私有 bucket，既不会提交 Git，也不会上传公开 artifact/Release。AESGCM 接口会将压缩档案放进内存，适合当前几十 MB 的会话目录，不适合无限增长的文件库。

沿用所有浏览器工作流共用的并发组，避免同时覆盖对象。实际去除下载模型后归档约 15 MB，已在新 Runner 恢复并再次保存。正常关闭 Chrome 后经 Runner 原出口上传加密档案；失败时仍执行退出路由、终止残留 Chrome 和删除私有工作目录；官方 Action 的 post 步骤负责退出 Tailscale。Chrome 未正常关闭时不归档其数据库，旧备份仍可恢复。未确认登录的目录不会覆盖正式归档。

Ubuntu 版本固定为 24.04，Chrome 由镜像提供，版本升级仍可能影响 profile。`--password-store=basic` 避免依赖跨 Runner 的桌面密钥服务，但运行目录在 Runner 上仍含敏感数据，必须依靠隔离环境、加密备份及清理。不能保证复制目录一定能恢复登录，应以新 Runner 的真实结果为准。

按用户要求使用 `--no-sandbox`；它会关闭 Chrome 浏览器沙箱，降低浏览器隔离强度，仅在受信任的一次性 Runner 运行。Xvfb 提供虚拟显示，Chrome 始终 `headless=False`。

## 本机 Docker 扫码恢复登录态

当远端制卡或 Probe 确认豆包登录失效时，使用仓库内置的本机 Docker 登录脚本实时扫码恢复，避免远端 Actions 截图转传导致的二维码过期问题。实现借鉴 [C0verSnow/TGMusic](https://github.com/C0verSnow/TGMusic/tree/main/scripts) 与 [linuxserver/docker-chromium](https://github.com/linuxserver/docker-chromium)。

1. 启动本机 Docker 运行时（OrbStack 或 Docker Desktop），确认已安装 `infisical` CLI 且仓库 `.env`（或通过 `--env-file` 指定的 `.env`）包含 Infisical 配置（默认读取 `/learnwords/github-actions` 路径下的 `BROWSER_PROFILE_KEY`、`SUPABASE_URL`、`SUPABASE_SERVICE_ROLE_KEY` 等）。
2. 在仓库根目录执行：

```bash
bash scripts/docker-login.sh
```

可选参数：`--port 3000`（本地 Web 界面端口，默认 3000，仅绑定 `127.0.0.1`）、`--env-file <path>`（指定 `.env` 路径）、`--timeout 1800`（等待扫码超时秒数）、`--upload-only`（上传中断时直接重试打包上传，不重开浏览器）。

3. 终端提示界面就绪后，在浏览器打开 `http://127.0.0.1:3000`（无访问密码），用「豆包 App」或「飞书 App」直接扫描实时二维码并在手机端确认。
4. 观察容器命中 `config.yaml` 的 `authenticated` 选择器并等待 3 秒落盘后，宿主脚本自动执行 `docker compose stop browser` 并校验容器已正常退出（非 `Running` 且退出码非 `137`），再通过 `src/session.py` 将 `configs/dp.ini`（保存为 `chrome.ini`）与完整 Chromium User Data 目录按原有 AES-256-GCM 格式加密上传至私有 Supabase `browser-sessions/doubao-profile.tar.gz.enc`，随后自动删除本机 `.session/docker-login/browser-config` 明文目录，仅保留 `0600` 权限的加密副本 `.session/docker-login/doubao-profile.latest.enc`。
5. 上传完成后，在 GitHub Actions 手动运行 **Probe browser access and session**（`target=session`）验证全新 Ubuntu Runner 能否解密恢复登录态并完成一次真实豆包查询。

## 常见故障

| 现象 | 检查与处理 |
| --- | --- |
| 安装 dnsmasq/espeak 前报 azure.archive.ubuntu.com 解析失败 | 这发生在连接 Tailscale 之前；安装入口先检查 Runner 与 _apt 用户的解析；原解析失败时仅在本 Runner 改用 1.1.1.1/8.8.8.8 并复验，随后移除镜像列表中的 Azure 条目，保留 Ubuntu 官方 archive/security 源，包签名校验不变。超时和重试有界，不无限等待。参见 [Runner 镜像 issue #14594](https://github.com/actions/runner-images/issues/14594) |
| Tailscale 授权失败或标签无效 | 核对 OAuth 的 Auth Keys 写权限和精确标签；不要输出 secret 排查 |
| 找不到出口或未选中 | 确认服务器在线、广播和后台批准均完成，TS_EXIT_NODE 填 Tailscale IPv4 |
| 没有 tailscale0 | 使用 Linux 内核 TUN，检查工作流 tailscaled-args，不改成 userspace-networking |
| IP 与服务器不一致 / 地区不是 CN | 停止豆包访问；检查选中出口、上游 OpenClash、DNS 与宽带动态公网地址 |
| IPv6 不通 | 目标 AAAA 同样进入 TUN 集合，不从 Runner 绕过；大陆服务器无公网 IPv6（`TS_EXPECTED_IPV6` 为空）时由 Runner 本地 `lw_v6_reject` 立即返回 `addr-unreachable` 促成毫秒级 IPv4 回退。普通流量只使用 Runner 原有 IPv6，原来没有就保持不可达 |
| DNS 返回 198.18.x.x | 通常是上游 fake-IP；检查服务器是否仍被 DNS 劫持，不能直接将假地址当真实网站 IP |
| 出口 CN 但豆包不能用 | 继续检查网页状态、区域限制提示、登录和单次真实查询；IP 地区不是可用性保证 |
| 解密失败 | 核对密钥及对象名，不重建密钥覆盖已有配置，不自动改读明文对象 |
| profile 下载 400/404 | 确认已执行显式 migrate，或已完成一次新 Login；不要把旧 gzip 对象直接改名为 .enc |
| 登录未确认 | 保存私有诊断，核对实际页面；确实失效才重新登录，不连续发短信 |
| 返回发送失败 / 710022004 | 若检测到登录失效、页面验证/频控提示、`send_rate_limit` 限流或 `710022004`/`STREAM_ERROR`/`semantic_reasoning`，立即停止剩余单词且不覆盖档案；若无上述风控信号仅单次偶发失败，按当前词重试上限自动重试 |
| GitHub/Supabase 下载超时 | 这些域名保持 Runner 出口；检查原始 DNS、直连预检与存储状态，收尾仍清理分流规则 |

## 当前 TUN 分流规则

`configs/doubao-domains.txt` 每行一个 DNS 后缀，匹配该名称及其子域名。当前包含 `doubao.com`，以及 [匿名浏览器实测 43051895812](https://github.com/C0verSnow/LearnWords/actions/runs/43051895812) 中出现的账户、安全组件、配置、统计和图片资源主机，逐项见清单；没有把整个字节 CDN 加入规则。新增域名须先观察真实请求，再通过 network Probe 复验。Probe 的 `domains` 入口用独立空白目录观察匿名页面，只输出主机名和 HTTP 状态，不发消息或保存正式会话。

| 目标 | DNS | 数据出口 |
| --- | --- | --- |
| 清单内域名及子域名 | 大陆 DNS 114.114.114.114 / 223.5.5.5 并行查询，经 Tailscale | 大陆 192.168.1.245 的 Exit Node |
| GitHub、Supabase、PyPI、其他地址 | Runner 原始 DNS | Runner 原出口 |
| Tailscale 自身连接 | 官方 underlay 标记及路由 | Runner 原出口 |

官方 Exit Node 并不原生支持域名规则。`.github/actions/tailscale-doubao` 先记录原网卡、DNS、`/etc/resolv.conf` 链接与公网出口，再连接 Tailnet、安装普通流量查 main 的规则，最后选择已有 Exit Node，避免安装过程短暂切换普通出口；仅在本次 Runner 安装 `dnsmasq-base` 与 `nftables`。dnsmasq 监听回环地址，把目标解析结果写入预建的 IPv4/IPv6 nft 集合；分流期间临时停止 `systemd-resolved` 并令 `/etc/resolv.conf` 直指 `127.0.0.1`，防止 `systemd-resolved` 二次追查 CNAME 目标（例如 `wss*.doubao.com -> *.bytelb.net`、`www.doubao.com -> *.cdnbuild.net`）落入 Runner 直连 DNS 漏进 nft 集合。Chrome 管理策略关闭 DoH 且禁用 QUIC，确保使用系统 DNS 与受 MSS 钳制的 TCP；未设置 HTTP/SOCKS 代理。

`inet learnwords` 的 output route 链给集合内地址打 `0x100` 标记，大陆 DNS 查询同样打标；postrouting 仅对这些出 TUN 的包做 masquerade，避免 output 改路由后保留原始网卡源地址。另在 postrouting 对 TUN 的 TCP SYN 按实际路由 MTU 限制 MSS；真实诊断发现改路由后 SYN 仍为 1460，超过 Tailscale 1280 MTU，豆包 TLS 握手超时。Tailscale 自身的 `0x80000/0xff0000` 标记优先保留。策略规则在官方 underlay 规则之后、默认 Tailscale 规则之前：5260 为目标标记查表 52，5261 保留 overlay 路由，5265 查原 main 表，5266 终止没有原生路由的流量，避免普通 IPv6 意外使用大陆出口。集合随任务结束清空，不维护静态 CDN IP 表。

预检先确认普通 HTTPS 仍是记录的 Runner 公网 IP；再临时把一个 Cloudflare 验证 IP 放进目标集合，实测同一打标/NAT/TUN 路径返回服务器公网 IP 和 CN，随后删除并复验原出口。该验证 IP 不属于持久分流规则。随后检查目标域名已入集合，GitHub/PyPI/Supabase 地址没有命中集合且走原网卡，并访问真实豆包页面。浏览器还会独立检查普通请求出口；登录和对话另做 session Probe。

按解析 IP 分流存在共用 IP 边界：其他域名若与目标共用 IP，也可能走大陆。DNS 缓存绕过、未知关联域名和后续 CDN 变化仍需通过实际页面观察维护清单，不能声称能区分共用 IP 上每一个 HTTPS 域名。当前不安装 App Connector，理由见 [研究](appconnector-notes.md)。

所有浏览器工作流的 `always()` 收尾先终止残留 Chrome，再取消 Exit Node，恢复系统 DNS、结束本任务 dnsmasq、删除专属规则/nft 表与 Chrome DNS 策略；官方 Action post 退出临时节点。手动诊断命令为 `python -m scripts.tailscale_split stop`，只在对应 Runner 上执行。

参考：[Tailscale Exit Nodes](https://tailscale.com/docs/features/exit-nodes)、[官方 GitHub Action](https://github.com/tailscale/github-action)、[dnsmasq nftset](https://thekelleys.org.uk/dnsmasq/docs/dnsmasq-man.html)、[Tailscale MTU/MSS 排障](https://tailscale.com/docs/reference/troubleshooting/network-configuration/tcp-connection-two-devices)、[nft MSS 规则](https://wiki.nftables.org/wiki-nftables/index.php/Mangling_packet_headers)、[AES-GCM](https://cryptography.io/en/latest/hazmat/primitives/aead/#cryptography.hazmat.primitives.ciphers.aead.AESGCM)。GitHub 检索与方案比较见 [设计记录](design.md)。

## 实际验收记录（2026-11-11）

- [真实登录与查询 43068019860](https://github.com/C0verSnow/LearnWords/actions/runs/43068019860)：新 Runner 恢复加密完整目录并确认已登录，39 秒得到可解析的完整单词内容；普通 Chrome 保持 Runner 出口，目标路径为 183.24.92.161/CN。更新后的加密档案为 14,994,993 字节。
- [制卡 43070141744](https://github.com/C0verSnow/LearnWords/actions/runs/43070141744)：从另一个 Runner 再次恢复同一会话，成功制作 approach、发布 Release、保存检查点并完成清理。该轮加密档案为 15,309,663 字节。
- [实际 Release](https://github.com/C0verSnow/LearnWords/releases/tag/learnword-verify-tun-1794418718)：ZIP 含 APKG、manifest、README；内外 APKG 字节相同。读取 APKG 的 SQLite 确认 1 条笔记、1 张卡片，两个音频字段引用各自的 UK/US WAV；两段 WAV 都有有效帧和 22050 Hz 采样率，约 0.8 秒。声音来自 eSpeak NG 合成，非网站真人音频。
- 最终富文本清空修复的同一源代码 `be55f35`：[Tests 43073535651](https://github.com/C0verSnow/LearnWords/actions/runs/43073535651) 和 [Tests 43073544831](https://github.com/C0verSnow/LearnWords/actions/runs/43073544831) 全部 13 项通过；[真实 Probe 43073545078](https://github.com/C0verSnow/LearnWords/actions/runs/43073545078) 再次完成登录恢复、查询、加密保存与清理。
- Anki 客户端导入与播放按约定由用户在另一台电脑验收。以上功能分支结果不会自动切换 main；合并前 Telegram 生产入口仍使用 main 原有代码。
