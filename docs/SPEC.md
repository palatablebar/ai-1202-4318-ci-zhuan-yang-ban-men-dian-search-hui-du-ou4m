# 瓷砖样板门店搜索灰度接口与数据说明

建材商品目录维护员查询建材门店瓷砖样板查找日志时，使用 `POST /api/find-swatch`。可以在调用之前查看 `GET /healthz` 和 `GET /routes`。

## 查询契约

```json
{
  "at": 1796176800,
  "request": "replay-normal",
  "query": "查 素面板",
  "facts": {
    "branch": "north",
    "finish": "matte",
    "mode": "floor",
    "gray_enabled": true
  },
  "limit": 6
}
```

`request` 是同一身份下的幂等键。`at` 使用 UTC Unix 秒，省略时取当前时间。`limit` 范围为 1 至 20。已验证身份可通过 `follows` 指向自己的上一条请求，查询词「还有呢」会沿用原问题，并读取当前词典、目录与授权。相同请求键不能用于不同的输入。批量查询发送到 `POST /api/find-swatch/batch`，请求体为 `{"queries":[...]}`，最多 24 条，整批使用同一个发布版号。

### 追问翻页

`follows` 沿回执形成一条追问链，服务从父回执开始向上遍历链上的每一条回执，汇总其中已经出具过的试铺版本（以记录 `key` 与对象 `revision` 共同标识），并在本次结果中跳过这些版本：

- 已展示过的同一试铺版本不再占用 `limit` 名额，被跳过的数量计入 `metrics.already_shown`；同一条记录换版后产生新的 `revision`，视为新的试铺版本，仍可进入后续追问。
- 换版版本不被强制置顶，也不被一律压制，而是与未见过的样板一起按检索/裁决名次排序，避免挤占未曝光样板。
- 召回按每路预算截断候选，追问会把预算按已展示版本数加宽，使排在后面但合格的样板仍能补进追问结果。
- 目录撤回（含跨回滚保留的撤回标记）或授权收紧后的记录在当前目录中已不可见，追问里同样不会再出现。
- 回执的 `conversation` 给出本次 `follows`、链上累计 `shown_versions` 与本次新出具的 `returned_new` 数量；没有新的可试铺版本时状态为 `insufficient_evidence`。

| 请求字段 | JSON 类型 | 示例 |
|---|---|---|
| `branch` | 字符串 | `"north"` |
| `finish` | 字符串 | `"matte"` |
| `mode` | 字符串 | `"floor"` |
| `gray_enabled` | 布尔 | `true` |

查询也接受 ` 饰面=值`，可直接提供 `finish`。同一字段在两处给值时必须一致。

## 写入和发布

| 路由 | 关键字段 | 处理 |
|---|---|---|
| `POST /api/import` | `batch`, `rows` | 暂存待发布记录，返回通过数与隔离行。 |
| `POST /api/publish` | `expected`, `batch` 或 `aliases` | 对发布头做版本比较，生成新快照。 |
| `POST /api/rollback` | `expected`, `target` | 保留持续撤回标记与缩小后的授权范围。 |
| `POST /api/signals` | `event`, `target`, `kind`, `revision`, `at`, `data` | 按目标修订号写入实时事件，重试使用原事件键。 |
| `GET /api/state` | 操作员身份 | 查看版本历史和近期响应汇总。 |

发布响应的 `impact` 下用 `showroom_release_plan` 展示本版业务目录。运行状态的 `traffic.branch_release` 汇总近期查询中实际出具的结果和拒绝原因。

来源行具有 `key`、`revision`、`label`、`body`、`market`、`group`、`opens`、`closes`、`audience`、`tags` 和领域专用的 `fields`。词典条目包括 `term`、`target`、`locale`、`from`、`until` 与 `priority`。增量撤单只提交 `key`、`revision` 和 `withdraw: true`。时间窗口采用左闭右开。

## 检索与响应

本服务使用 `带 Dirichlet 平滑的词项似然比` 文本检索和 `facet` 辅助路径。每路先确定名次，再加总 `1 / (28 + rank)`。无权限和已停用记录不进入倒排集合。授权变动以当前时间和请求时间中较晚的时间核验，特征观测仍读取请求时点。每个返回结果附业务判定理由、来源和对象修订号。`metrics.considered` 等于 `eligible + withheld`，`rendered` 受结果数量上限约束。

`status=insufficient_evidence` 表示没有可返回的业务结果。常见请求错误包括 `OBJECT_REQUIRED`、`REQUEST_ID_CONFLICT`、`EDITION_ADVANCED`。写请求和读取发布状态要求配置的操作员令牌，匿名查询只能使用读者权限，不能承接其他查询的会话上下文。
