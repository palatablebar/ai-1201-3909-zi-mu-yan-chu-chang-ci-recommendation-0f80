# 字幕演出场次推荐接口契约

## 请求与状态

`at`、`starts`、`ends` 使用同一时钟的整数秒，区间包含开始、不包含结束。`region` 与 `roles` 由运营入口提供。`actor` 表示业务主体，`request_id` 是一次决定的幂等键，在同一个激活代际内必须绑定相同请求体。

`records[]` 是登记的完整修订，含 `key`、`revision`、`title`、`body`、有效区间、敏感角色、展示分组、标签、分面和业务属性。删除写入 `remove[]`，元素只需业务键和新修订号。发版、回滚和实时冻结均比较 `expected_epoch`。固定 `version` 标识内容版本，`epoch` 则在激活内容版本或实时冻结变化时前进。

## 决策

- 匹配现场或公开发放许可的版本与角色，并计算最迟可领时间。
- 最长词典匹配保留字符跨度，候选按二元片段覆盖和近似短语排序。
- 兼容百分比与带置信度的新格式，使用过去的核验数据保守兜底。在线得分是候选相关性与信号权重之积。`signals.origins` 声明各信号来源及退化原因计数，`signals.trust_grades` 给出 `trusted/weak/untrusted` 余票分级；回退、置信区间过宽或不兼容格式不得标记为可信。
- 核验步行通道和字幕视角并投影遮挡平面。隔板完全挡住视线的场次移出队列；只压住字幕屏边缘的场次保留并按 `divider_edge_penalty` 实际降权，证据写入 `operator_check.caption_edge_obstructed`。通过的条目在 `operator_check` 证据中附带该场景的计算结果、余票分级和 `sightline_weak` 判定。
- 不可靠余票（`weak`/`untrusted`）的最终分分别受 `weak_ticket_cap`、`untrusted_ticket_cap` 封顶，零偏角不得反超可信余票场次；余票与视线同时处于劣势的场次以 `WEAK_TICKET_AND_SIGHTLINE` 移出队列，而非仅靠地板分压低。
- 按分数和修订号稳定排序，翻页游标绑定代际与请求身份。候选分数必须有限，`selection_metrics` 来自当前可见集合及最终展示条目。

## 返回状态

- `ready` 返回可执行的条目，`no_match` 返回空列表和解释字段。
- 发布回执中的 `rejected` 标识未进入状态的坏行，歧义变更与陈旧输入分别返回 422 与 409。
- 不可见的条目由后台在召回前排除。实时冻结在回滚时继续生效。已提交的决定可以通过原来相同条件重试，当前登记代际变化后使用新状态重新求值。

## 本地样本

`register.json` 初始化在班记录以及策略，`request.json` 重放带听障字幕偏好和替代剧名的订座搜索，`late_changes.json` 同时携带修订、撤回和期限上下界颠倒的坏行。`hold.json` 适合交接时临时冻结备用项。
