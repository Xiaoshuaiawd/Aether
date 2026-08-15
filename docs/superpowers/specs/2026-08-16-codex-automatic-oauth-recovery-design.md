# Codex 失效账号自动 OAuth 恢复设计

## 目标与范围

将 `/Users/zhang/Downloads/turb-gpt-free-register-main` 中已有的 Codex 纯协议 OAuth 能力融合进 Aether，使管理员能够为现有 Codex 账号批量导入 Outlook 收信凭据，并自动恢复 OAuth 已失效的原账号。

本功能必须更新原 `key_id`，不得创建重复账号。第一阶段提供管理员手动触发的“自动恢复”能力；后台检测并自动恢复的能力同时预留，但默认关闭，待手动模式稳定后再由管理员开启。

本次仅复刻恢复已有账号需要的能力：

- Codex PKCE 和 OAuth 状态机；
- Sentinel token 与 Proof of Work；
- Outlook Microsoft Graph 收取邮箱 OTP；
- OAuth 前网络预检；
- OAuth token 交换和结构化错误识别。

明确不包含自动注册、浏览器驱动、浏览器指纹服务、手机接码和账号池注册逻辑。遇到纯协议无法通过的手机验证或风控时，转为“需要人工 OAuth”，并保留现有手动重新授权入口。

## 总体架构

新增独立的 `aether-oauth-worker` Python 服务。它从源项目复用和裁剪纯协议实现，以避免将 Python、Node 或浏览器运行时塞入当前最小化 Rust Gateway 镜像。

Aether Gateway 是唯一控制入口，负责：

- 管理员鉴权；
- 邮箱凭据和 Worker 代理的加密存储；
- 批量导入、校验和账号关联；
- 恢复任务创建、并发去重、重试与冷却；
- 调用 Worker；
- 对 Worker 结果进行错误分类；
- 将新 OAuth 凭据原子更新回原 key；
- 向前端提供任务状态和脱敏日志。

Worker 只负责一次恢复任务的协议执行。它不连接 Aether 数据库，不持久化邮箱凭据、代理或 OAuth token。Gateway 在调用时临时传入解密后的凭据；Worker 完成后只返回结构化成功结果或结构化错误。

Worker 只监听 Docker 内网端口，不映射公网端口。Gateway 与 Worker 使用内部共享密钥鉴权。共享密钥通过运行环境注入，不进入数据库、源码或前端响应。

## 邮箱凭据导入与关联

管理后台支持粘贴批量导入以下两种格式：

```text
邮箱----密码----client_id----refresh_token
邮箱----密码----refresh_token----client_id
```

解析由服务端完成。服务端先校验邮箱及四段结构，再根据 Microsoft client ID 的 UUID 形态识别 `client_id`，将另一项识别为 `refresh_token`。若第三、第四段都像 client ID、都不像 client ID，或无法唯一判断，则拒绝该行并返回行号及原因，不猜测导入。

邮箱经去空格和大小写规范化后作为唯一键。同邮箱重复导入时覆盖更新已有凭据。导入成功后按邮箱关联 Aether 中所有匹配的 Codex key；同一邮箱对应多个 key 时，共用一份邮箱凭据。

邮箱凭据保存：

- 规范化邮箱；
- 加密后的邮箱密码；
- Microsoft client ID；
- 加密后的 Outlook refresh token；
- 创建时间和更新时间；
- 最近验证状态和最近错误分类。

密码和 refresh token 使用 Aether 现有的密钥加密设施保存。前端永不回显其原文，只显示邮箱、是否已配置及最近验证状态。管理员可以删除邮箱凭据；删除后关联账号仍能使用手动 OAuth，但不能自动恢复。

## Worker 代理与网络预检

Aether 设置中新增独立的 `OAuth Worker 代理`。支持 HTTP、HTTPS 和 SOCKS5 代理。代理 URI 可能包含认证信息，因此由 Gateway 加密保存，前端只展示脱敏结果。

执行恢复时，Gateway 将代理临时传给 Worker。OpenAI OAuth、ChatGPT、Auth 和 Sentinel 全程使用同一个代理和同一套会话参数。若没有配置代理，则使用服务器直连；一旦配置代理，代理失败或收到 403 时不回退直连，避免出口漂移。

Outlook Microsoft Graph 收信默认直连，不经过 Worker 代理，避免 OpenAI 出口策略影响邮箱接口。

在发送邮箱 OTP 前，Worker 必须进行完整网络预检：

1. `https://chatgpt.com/login`；
2. `https://auth.openai.com/log-in`；
3. Sentinel frame/requirements 链路。

预检只建立边缘会话、cookie 和基础连通性，不携带邮箱，也不触发 OTP。每个节点记录名称、HTTP 状态和脱敏错误。任一节点出现代理连接失败、DNS/TLS 错误、超时或 HTTP 403，任务立即停止且不发送 OTP。

预检必须与后续 OAuth 共用相同出口和会话环境。不能用一个出口预检、另一个出口执行正式授权。

## 恢复任务流程

每个 Codex key 同时最多存在一个未终止恢复任务。手动按钮和后台检测都通过同一个任务服务创建任务，从而共享防重、重试、错误分类和写回逻辑。

任务阶段如下：

1. `queued`：等待执行；
2. `network_preflight`：检查 ChatGPT、Auth、Sentinel；
3. `sending_otp`：提交邮箱并发送 OTP；
4. `waiting_mail`：通过 Microsoft Graph 轮询邮件；
5. `validating_otp`：验证邮箱 OTP；
6. `exchanging_token`：解析 callback 并交换 token；
7. `updating_key`：校验原 key 版本并写回；
8. `succeeded`：恢复成功；
9. `manual_required`：需要人工 OAuth；
10. `failed`：恢复失败。

任务启动时记录 key 的版本标识或等价的更新时间快照。成功写回前执行 compare-and-swap 校验；若管理员在任务运行期间完成手动 OAuth 或其他操作更新了 key，任务以 `key_conflict` 结束，不覆盖较新的凭据。

自动恢复成功时复用现有 key-level OAuth complete 的安全更新语义：更新原 key 的 access token、refresh token、ID token 和相关 auth config，清除与旧 OAuth 失效相关的状态，并触发必要的状态刷新。不得创建新 key。

第一阶段只启用手动按钮。后台自动恢复配置默认关闭；开启后，仅对明确判定为 `invalid` 或 `reauth_required`、已关联邮箱凭据、未处于冷却期且没有运行中任务的 Codex key 创建任务。

## 错误分类

Worker 返回稳定的机器错误码、阶段、上游 HTTP 状态和脱敏摘要；Gateway 负责持久化和展示。至少支持：

- `account_banned`：OpenAI 明确返回账号封禁；
- `account_deactivated`：账号停用；
- `account_deleted`：账号删除；
- `mail_auth_401`：Outlook refresh token、client ID 或邮箱授权失效；
- `mail_forbidden_403`：Microsoft Graph 权限被拒绝；
- `network_proxy_unreachable`：代理连接、DNS、TLS 或超时；
- `network_chatgpt_403`：ChatGPT 预检出口被拒绝；
- `network_auth_403`：Auth 预检出口被拒绝；
- `network_sentinel_403`：Sentinel 预检出口被拒绝；
- `phone_verification_required`：要求手机验证；
- `risk_controlled`：纯协议触发风控，需要人工处理；
- `otp_timeout`：等待验证码超时；
- `otp_invalid`：验证码错误或过期；
- `oauth_state_invalid`：OAuth state 不匹配；
- `callback_failed`：无法取得或解析 callback；
- `token_exchange_failed`：token 交换失败；
- `key_conflict`：原 key 在恢复期间已被更新；
- `worker_unavailable`：Worker 不可达或健康检查失败；
- `internal_error`：未归类的内部错误。

HTTP 403 必须按发生阶段解释：预检 403 表示出口受限，Graph 403 表示邮箱权限被拒，只有 OpenAI 在账号身份已建立后返回明确的封禁/停用错误码时，才能判定账号封禁或停用。不能仅凭任意 403 将账号标为封禁。

手机验证、风控、缺少邮箱凭据等可人工处理的结果进入 `manual_required`。前端明确展示原因，并保留现有手动 OAuth 操作。

## 前端设计

Codex 账号管理页面新增“邮箱凭据批量导入”入口。导入界面包含：

- 两种受支持格式的示例；
- 多行文本输入；
- 提交期间的 loading 和禁用状态；
- 有效、覆盖更新、无法识别的行数汇总；
- 带行号和原因的逐行失败结果。

账号列表或详情中的 Codex key 在关联邮箱凭据后显示“自动恢复”操作。任务运行期间按钮禁用，并显示当前阶段；完成后刷新账号状态。失败时显示错误分类的中文说明、最近执行时间和耗时，并继续显示“手动 OAuth”。

设置页面新增 `OAuth Worker` 区域：

- Worker 健康状态；
- 脱敏代理地址；
- 编辑或清除代理；
- 主动执行网络预检；
- 后台自动恢复开关，默认关闭。

界面沿用 Aether 现有组件、间距、颜色和暗色主题。复杂输入具有可见标签和辅助文本；错误靠近对应行展示；所有异步操作都有明确的加载、成功和失败反馈；按钮保持键盘可用及可见焦点状态。

## 安全与日志

以下内容不得写入普通日志、任务记录或前端响应：

- 邮箱密码；
- Outlook refresh token；
- 新旧 OpenAI access/refresh/ID token；
- 带认证信息的完整代理 URI；
- Worker 内部共享密钥；
- 可能包含上述数据的完整上游响应体。

日志只保存任务 ID、key ID、脱敏邮箱、阶段、稳定错误码、HTTP 状态和截断后的安全摘要。Worker 对请求和异常执行统一脱敏。Gateway 到 Worker 的请求设定超时和大小上限。

Worker API 仅接受 Gateway 内部调用，必须校验共享密钥。前端不能直接访问 Worker。健康检查和网络预检响应不得泄漏 Worker 环境变量或代理认证信息。

源项目中的 `.env`、`mail.txt`、账号数据、成功/失败结果和运行日志不复制到 Aether。只移植实现所需的源码、配置模板和许可证声明。

## 部署设计

Docker Compose 新增 `aether-oauth-worker` 服务：

- 单独构建 Python 运行镜像；
- 安装纯协议所需的最小依赖；
- 不安装 Selenium、Playwright 或浏览器；
- 不映射宿主机端口；
- 配置内部健康检查；
- 使用只读根文件系统和最小可写临时目录（依赖允许时）；
- 与 Gateway 位于同一内部网络。

Gateway 新增 Worker 内部地址、共享密钥、请求超时、任务重试/冷却和后台自动恢复开关等配置。部署示例提供安全的随机共享密钥生成方式，但不提交真实密钥。

服务器上传和部署是实现完成后的独立操作。上传前先列出变更文件；构建或重启容器需在服务器具备可用 Docker Buildx/构建环境后执行，不将本功能设计视为对生产环境自动重启的授权。

## 测试设计

Gateway 测试覆盖：

- 两种四段式格式均正确解析；
- 模糊字段、缺段、无效邮箱按行拒绝；
- 同邮箱重复导入覆盖更新；
- 同邮箱全部 Codex key 自动关联；
- 密码、refresh token 和代理均加密保存且 API 不回显；
- 同一 key 的并发任务被去重；
- CAS 冲突不会覆盖较新的手动 OAuth；
- Worker 各类错误码正确映射；
- 后台自动恢复默认关闭且仅选择符合条件的 key。

Worker 单元与协议模拟测试覆盖：

- ChatGPT/Auth/Sentinel 预检成功；
- 任一预检节点 403 时停止且不调用发送 OTP；
- 已配置代理失败时不回退直连；
- OAuth 和预检使用同一代理/会话环境；
- Microsoft Graph 401、403、OTP 超时和 OTP 无效分类；
- `account_banned`、`account_deactivated`、`account_deleted` 分类；
- 手机验证和风控转 `manual_required`；
- callback、state 和 token 交换错误分类；
- 成功结果包含完整且仅包含所需的 OAuth 凭据字段。

前端测试覆盖：

- 批量导入双格式说明和逐行反馈；
- Worker 代理脱敏展示与清除；
- 网络预检的 loading、成功和分节点失败状态；
- 自动恢复阶段展示、重复点击防护和完成后刷新；
- 每类主要错误均显示可理解的中文说明；
- `manual_required` 状态仍提供手动 OAuth。

集成测试使用模拟 OpenAI、Sentinel 和 Graph 服务，不使用真实账号执行自动 OAuth。真实外部连通性只通过管理员主动点击的网络预检验证。

## 成功标准

- 管理员可以通过任一受支持的四段式格式批量导入邮箱凭据，并自动关联所有同邮箱 Codex key；
- Worker 在发送 OTP 前完成三段网络预检，403 能准确指出节点且不误判账号封禁；
- 配置 Worker 代理后全程固定使用该出口，失败不回退直连；
- 管理员可点击“自动恢复”完成纯协议 OAuth，并更新原 key；
- 手机验证、邮箱 401、账号封禁及其他主要错误能被明确区分；
- 任务运行过程中不会泄漏敏感凭据，也不会覆盖管理员后来更新的 key；
- 第一阶段后台自动恢复保持默认关闭，启用后复用同一受控任务流程；
- 相关 Rust、Python 和前端定向测试及类型检查通过。
