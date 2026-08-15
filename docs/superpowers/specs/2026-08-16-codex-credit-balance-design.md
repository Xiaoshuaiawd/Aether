# Codex 积分余额判定与展示设计

## 目标

修正 Codex 账号的总额度耗尽判定，并在账号池管理列表展示可用积分折算后的美元余额。

当前 `/backend-api/wham/usage` 响应中的 `credits.balance` 已被解析为 Codex 上游元数据和标准 quota snapshot，但总额度耗尽仍仅由周期窗口决定，账号池列表也未展示该余额。

## 业务规则

Codex 账号只有同时满足以下条件时，才判定为总额度耗尽：

1. 现有周期窗口判定为耗尽；
2. `credits.balance` 不可用。

`credits.balance` 在以下任一情况下视为不可用：

- 字段缺失；
- 值为 `null`；
- 值不是有效数字；
- 值小于或等于 `0`。

只要周期窗口尚未耗尽，余额为空也不影响账号使用。只要余额为正，即使周期窗口已耗尽，账号仍然可用。

美元换算规则固定为：

```text
美元余额 = credits.balance × 20 / 500
         = credits.balance × 0.04
```

## 后端设计

标准 Codex quota snapshot 继续作为额度状态的权威数据源。

构建 snapshot 时：

- 保留现有周期窗口耗尽检测；
- 从已经解析的 `credits_balance` 取得积分余额；
- 使用“周期窗口耗尽且余额不可用”计算最终 `exhausted`；
- 最终同步设置 `quota.code`、`quota.label` 和 `quota.reason`；
- `credits.balance` 继续保存在 `status_snapshot.quota.credits.balance` 中。

Provider pool 的调度判定优先读取标准 snapshot，因此不额外创建平行状态或前端专用字段。旧元数据回退路径应遵守相同的组合规则，避免历史记录或尚未生成标准 snapshot 的数据出现不同结果。

## 前端设计

展示范围仅限账号池管理列表，包括该页面的桌面和移动布局；Provider 详情抽屉不新增展示。

账号池页面从 `status_snapshot.quota.credits.balance` 读取积分余额，在标准 snapshot 不可用时可回退到现有 `upstream_metadata.codex.credits_balance`。仅 Codex 账号展示该信息。

余额展示在每个账号现有额度区域内，使用一条紧凑文本行：

```text
积分余额    $20.00
```

规则如下：

- 显示换算后的美元金额，不额外显示原始积分；
- 使用美元符号和两位小数，例如 `500 → $20.00`、`125 → $5.00`；
- 缺失、`null`、无效或非正余额显示 `$0.00`，与后端不可用语义保持一致；
- 沿用账号池额度区域的现有颜色、字号、间距与暗色主题 token，不引入新组件库或视觉模式。

## 数据流

```text
Codex WHAM usage response
  → parse credits.balance
  → upstream_metadata.codex.credits_balance
  → status_snapshot.quota.credits.balance
  → 后端总额度耗尽判定
  → 账号池调度状态
  → 账号池列表美元余额展示
```

## 错误与兼容处理

- 不修改 Codex 上游请求接口和认证头。
- 不修改数据库 schema。
- 不把缺失余额解释为无限余额。
- `credits.unlimited = true` 仍表示余额可用，不应因余额缺失而判定耗尽。
- 保留已有响应解析、元数据合并和旧数据兼容机制，只调整最终组合判定和列表展示。

## 测试设计

后端测试覆盖：

- 周期未耗尽、余额缺失：总额度可用；
- 周期耗尽、余额为正：总额度可用；
- 周期耗尽、余额为 `0`：总额度耗尽；
- 周期耗尽、余额为负数：总额度耗尽；
- 周期耗尽、余额为 `null`：总额度耗尽；
- 周期耗尽、余额字段缺失：总额度耗尽；
- `credits.unlimited = true`：总额度可用。

前端测试覆盖：

- Codex 余额 `500` 显示 `$20.00`；
- Codex 余额 `125` 显示 `$5.00`；
- 缺失、`null`、无效或非正余额显示 `$0.00`；
- 非 Codex 账号不展示积分余额；
- 桌面和移动账号池布局均能看到余额。

## 成功标准

- 后端不会仅因周期窗口达到 100% 就错误移除仍有正积分余额的 Codex 账号；
- 周期窗口耗尽且积分余额不可用时，账号仍被正确标记为耗尽；
- 账号池管理列表正确显示积分折算的美元余额；
- 相关 Rust 和前端单元测试、类型检查通过。
