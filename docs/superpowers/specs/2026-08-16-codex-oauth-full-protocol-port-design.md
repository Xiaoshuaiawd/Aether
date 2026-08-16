# Codex OAuth 完整纯协议移植设计

## 背景与修正

现有 `services/codex-oauth-worker` 只重新实现了精简版 PKCE、Sentinel、Graph 取码和回调流程，没有完整带入源项目的浏览器会话画像、请求头、Cookie、网络重试以及 JavaScript Sentinel SDK Runner。这不满足“完整复刻源项目中已有账号纯协议 Codex OAuth 能力”的要求，也可能让预检通过后的正式授权因会话形态不同而收到 HTTP 403。

本次替换精简实现。移植源固定为：

```text
/Users/zhang/Downloads/turb-gpt-free-register-main
Git HEAD: e04d1c6 (feature/cli)
```

只迁移“为已有账号重新执行 Codex 纯协议 OAuth”所需的完整依赖闭包。注册新账号、浏览器自动化、短信接码、CPA/Sub2、源项目 WebUI、数据库和运行数据不进入 Worker。

## 选定方案

采用“冻结上游源码快照 + 薄适配层”，不再用 Aether 自行压缩重写协议细节。

Worker 中新增独立的上游快照目录。被选中的 Python 和 JavaScript 文件从源项目复制，并保留源文件相对路径、版权声明和实现结构。Aether 适配层只负责：

- 将 Gateway 请求转换为上游 OAuth 输入；
- 将邮箱凭据提供给 Outlook 取码接口；
- 禁用本次范围外的注册、浏览器驱动、短信、CPA/Sub2 和落盘入口；
- 将上游结果转换为现有 Worker 的结构化成功或错误响应；
- 对敏感字段执行脱敏并保持 Worker 无持久化。

任何不得不修改的上游文件都必须在 `UPSTREAM_PATCHES.md` 逐项记录原文件、修改原因和行为影响。不得无记录地删减上游协议逻辑。

## 上游快照清单

以下文件构成完整纯协议 OAuth 依赖闭包，必须迁入：

```text
config/browser.py
config/codex.py
config/humanize.py
config/openai_protocol.py
core/codex_oauth.py
core/humanize.py
core/openai_auth.py
core/otp_utils.py
core/session.py
core/sentinel.py
core/sentinel_runner.py
sentinel/sdk.js
sentinel/sentinel-runner.js
LICENSE
```

Outlook 取码逻辑从 `core/outlook_client.py` 迁移完整的 Microsoft OAuth token、Graph 拉信、邮件规范化、时间过滤和 OTP 提取依赖闭包。由于源文件同时包含账号池、文件导入、IMAP 和其他邮箱后端，迁入时必须做到：

- Graph 取码算法和错误处理逐段保留；
- 账号来源替换为 Worker 请求中的 `email/password/client_id/refresh_token`；
- 不复制账号池文件解析、数据库访问、IMAP 密码登录和其他邮箱服务；
- 在补丁账本中列出保留和排除的函数及原始行号；
- 用契约测试证明 Graph 请求、邮件时间截止线和 OTP 选择与源实现一致。

快照根目录必须生成 `UPSTREAM_MANIFEST.json`，每项至少包含：

```json
{
  "source_repository": "/Users/zhang/Downloads/turb-gpt-free-register-main",
  "source_commit": "e04d1c6",
  "files": [
    {
      "source_path": "core/session.py",
      "vendored_path": "upstream/core/session.py",
      "source_sha256": "...",
      "vendored_sha256": "...",
      "status": "verbatim"
    }
  ]
}
```

`status` 只能是 `verbatim` 或 `patched`。所有 `patched` 项都必须能在 `UPSTREAM_PATCHES.md` 找到对应记录。构建和测试需要验证清单完整、文件存在且哈希与声明一致。

## 不迁移内容

以下内容不属于已有账号的纯协议 OAuth 依赖闭包，不复制：

- `.env`、邮箱账号文件、OAuth 成功文件、日志、缓存和数据库；
- `accounts/`、`codex_accounts/`、`注册日志/` 等运行数据目录；
- 注册新 ChatGPT/OpenAI 账号的服务；
- Selenium、Playwright、RoxyBrowser、CloakBrowser、Browser Use 和 Skyvern；
- SMS 接码及手机号注册流程；
- CPA/Sub2 管理接口和本地凭据落盘；
- 源项目 WebUI、配置编辑器和账号池管理页面。

排除这些内容不得导致 OAuth 协议函数被静默裁剪。源 `core/codex_oauth.py` 中和纯协议 local 模式共用的所有 Session、Sentinel、OTP、授权链接解析、callback、workspace/consent 与 token exchange 逻辑必须保留。范围外分支通过适配器显式不可用，不在运行时被选择。

## Session 与网络一致性

正式 OAuth 必须直接使用源项目 `BrowserSession` 的完整行为，包括：

- `curl_cffi` TLS impersonation；
- 稳定的 `oai-did`、auth session ID、OAI session ID 和 RUM/Datadog 标识；
- 同一个 Cookie Jar；
- 浏览器画像、语言、时区和 Client Hints；
- Auth、ChatGPT、Sentinel 的导航/API 请求头；
- Cloudflare Cookie 观察；
- 请求级重试、熔断和 403/429 处理；
- 配置代理后的固定出口。

网络预检和正式 OAuth 必须使用同一个 `BrowserSession` 实例。预检不能创建一个会话后丢弃，再用精简 Session 执行 OAuth。执行顺序为：

```text
创建完整 BrowserSession
→ ChatGPT/Auth/Sentinel 预检并保留 Cookie
→ Codex authorize bootstrap
→ 提交邮箱并发送 OTP
→ 取码与验证
→ 跟随 workspace/consent/callback
→ 交换 token
→ 关闭 Session
```

配置 Worker 代理时，所有 OpenAI、ChatGPT、Auth、Sentinel 请求都必须经过该代理。代理连接失败、超时或 403 时停止，不允许回退直连。未配置代理时才允许服务器直连。

出口 Geo 检测保留源项目能力，但必须遵守固定代理规则。Geo 检测失败只能回退默认浏览器画像，不能切换网络出口。

## Sentinel 完整实现

必须迁移源项目的：

```text
core/sentinel.py
core/sentinel_runner.py
sentinel/sdk.js
sentinel/sentinel-runner.js
```

正式请求使用源 `request_sentinel_token()` 和 `build_sentinel_header()` 路径。JavaScript Runner 在 Node.js VM 中运行真实 `sdk.js`，并继承同一 Session 的 device ID、Sentinel SID、浏览器画像、React key、User-Agent 和可见 Cookie。

必须支持并正确组装：

- requirements token；
- Proof of Work；
- Turnstile challenge 字段；
- `so` challenge 和 `openai-sentinel-so-token`；
- `openai-sentinel-token`。

当前精简实现中“遇到 Turnstile/SO 立即转人工”的逻辑被移除。只有源 SDK Runner 明确无法完成挑战或上游拒绝时，才返回 `risk_controlled`/`manual_required`。

Worker Docker 镜像必须包含受支持的 Node.js 运行时和 Runner 所需文件。Runner 的临时文件只能写入 Compose 提供的 tmpfs，不得持久化 challenge、Cookie 或 token。

## Codex OAuth 主流程

从源 `core/codex_oauth.py` 保留完整 local 纯协议路径：

- PKCE verifier/challenge 和 state；
- Codex authorize URL 参数；
- authorize 会话 bootstrap 与可重试会话重建；
- Sentinel `authorize_continue`；
- 邮箱提交和 passwordless OTP 发送；
- OTP 时间截止线、轮询和验证；
- 服务端授权链接递归解析；
- redirect、workspace/consent 和 callback 跟随；
- callback hostname/path、state 和 code 校验；
- OAuth code/token 交换；
- access token、refresh token、ID token 和 expires_in 提取；
- 明确的账号封禁、停用、删除识别；
- 瞬时网络错误重试和安全失败。

Aether 适配层强制选择 local 纯协议模式，不调用 CPA/Sub2，不保存本地授权文件。成功结果仅返回 Gateway 写回原 key 所需的 OAuth 字段。

若服务端返回手机验证分支，由适配层返回 `phone_verification_required`，不调用源项目短信模块。若返回注册新账号分支，立即停止并标记人工处理，不创建账号。

## Outlook Graph 取码

Graph 使用独立 Session，显式绕过 `HTTP_PROXY`、`HTTPS_PROXY`、`ALL_PROXY` 及小写环境变量。OpenAI Worker 代理不得传递给 Microsoft token/Graph 请求。

保留源实现的以下行为：

- 使用 Microsoft `client_id` 和 Outlook refresh token 换取 access token；
- 识别 fatal OAuth 错误；
- 规范化 Graph 邮件结构；
- 解码邮件主题和正文；
- 只选择 OpenAI 发件邮件；
- 按发送 OTP 前记录的时间截止线过滤旧邮件；
- 在多个候选中选择最新验证码；
- 轮询、超时和安全错误摘要。

错误必须区分 `mail_auth_401`、`mail_forbidden_403`、`otp_timeout` 和一般 Graph 网络失败，且不得把邮件正文、密码或 refresh token写入日志。

## Worker 接口与 Aether 集成

Gateway 到 Worker 的现有私有 HTTP 接口保持不变：

```text
GET    /health
POST   /v1/preflight
POST   /v1/recoveries
GET    /v1/recoveries/{job_id}
DELETE /v1/recoveries/{job_id}
```

恢复请求继续携带邮箱、邮箱密码、Microsoft client ID、Outlook refresh token 和可选代理。Worker 不连接 Aether 数据库，不落盘请求或结果。

预检接口也执行完整 Session/Sentinel 链路，但不提交邮箱、不发送 OTP。正式恢复任务会重新创建自己的完整 Session，并在发送 OTP 前再次预检，以避免“管理员之前预检成功但当前出口已经变化”。任务内的预检与后续 OAuth 共享 Session。

Gateway 的任务、CAS 写回原 `key_id`、错误映射、邮箱凭据加密存储和前端入口不改变。

## 依赖与镜像

Worker Python 依赖版本以源项目兼容范围为基础，并在 Aether 中固定可复现版本。至少包含源协议运行所需的 `curl_cffi`、Flask/Gunicorn 以及 Runner 需要的 Python 支持库。

镜像新增 Node.js，仅用于 Sentinel Runner，不安装 Selenium、Playwright 或图形浏览器。镜像继续：

- 使用非 root 用户；
- 不发布 8090 到宿主机；
- 根文件系统只读；
- 只给 `/tmp` 提供小型 tmpfs；
- 不包含源项目 `.env`、账号数据或日志；
- 通过现有共享密钥保护私有 API。

## 错误与安全

上游异常进入 Aether 前必须转换为稳定错误码。不得把完整上游响应、邮箱密码、Outlook refresh token、OpenAI token、认证代理 URI、Cookie、Sentinel token 或共享密钥返回前端或写入普通日志。

HTTP 403 继续按节点和阶段分类：

- ChatGPT 预检：`network_chatgpt_403`；
- Auth 预检：`network_auth_403`；
- Sentinel 预检：`network_sentinel_403`；
- 已建立账号身份后上游明确返回 banned/deactivated/deleted：对应账号错误；
- 其余授权阶段 403：`risk_controlled`，不得猜测账号封禁。

## 测试与验收

### 上游完整性

- `UPSTREAM_MANIFEST.json` 列出的每个文件存在；
- `verbatim` 文件与源文件 SHA-256 相同；
- 每个 `patched` 文件都有补丁账本记录；
- 清单没有遗漏本设计列出的文件；
- Docker build context 不包含 `.env`、账号文件、日志和数据库。

### Session 与代理

- 测试证明预检和正式授权使用同一个 Session/Cookie Jar/device ID；
- Auth、ChatGPT、Sentinel 请求使用源 Session 生成的完整请求头；
- 配置代理时所有 OpenAI 请求只走该代理且失败不直连；
- Graph Session 显式直连并忽略环境代理；
- Geo 检测失败不会改变出口。

### Sentinel

- Node Runner 能加载迁入的真实 `sdk.js`；
- requirements、PoW、Turnstile 和 SO fixture 均可生成预期结构；
- `openai-sentinel-token` 与 `openai-sentinel-so-token` 的 flow、device ID 和 Cookie 上下文一致；
- Runner 失败时不泄漏 challenge 或 Cookie。

### OAuth

- authorize bootstrap、邮箱提交、OTP 发送/验证、授权链接解析、workspace/consent、callback 和 token exchange 均有模拟上游契约测试；
- callback 缺少 state、state 不匹配、缺 code 均被拒绝；
- 预检任一节点 403 时发送 OTP 的调用次数为零；
- OTP 截止线在发送请求前记录；
- banned/deactivated/deleted、手机验证、风控和 token 错误分类准确；
- 成功结果只含 Aether 需要的 OAuth 凭据字段。

### 源实现对照

建立行为矩阵，将源 `run_codex_oauth(..., auth_source_override="local", driver_override="protocol")` 的关键步骤逐项映射到 Worker 调用。每个步骤必须指向迁入函数或有明确的适配说明，不能写“等价实现”而没有来源。

最终验收必须同时通过 Worker 单元测试、Node Runner fixture、Gateway Codex recovery/OAuth 测试、Compose 解析和镜像构建。真实账号外部 OAuth 只在管理员明确授权的服务器环境执行，不纳入自动测试。

## 成功标准

- 当前精简版 Session、Sentinel 和 authorize 实现不再处于生产调用链；
- 源项目纯协议 Codex OAuth 依赖闭包全部在上游清单中，缺失文件会使测试失败；
- 完整 BrowserSession 和真实 Sentinel SDK Runner 实际参与预检与正式 OAuth；
- 任务内预检与正式 OAuth 共用 Session、代理、设备 ID、Cookie 和浏览器画像；
- Graph 保持直连；
- 403、邮箱 401、账号封禁、手机验证和其他错误能够区分；
- OAuth 成功后仍通过 Gateway CAS 更新原 `key_id`；
- Worker 镜像中不存在源项目敏感运行数据和无关注册系统。
