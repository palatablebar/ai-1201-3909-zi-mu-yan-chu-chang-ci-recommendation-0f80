# 字幕演出场次推荐的模块与故障回归

- 领域：AI/ML - 搜索与推荐
- 无障碍购票顾问根据带听障字幕偏好和替代剧名的订座搜索生成注明观演视线来源和开演截止的场次队列。

## 功能模块

| 模块 | 操作 | 入口 | 核心文件 | 测试 |
| --- | --- | --- | --- | --- |
| M1 seat_editions | 增量登记、发布、回滚并记录当前激活代际 | `POST /releases` | `src/captionspot/seat_editions/contracts.py`  `src/captionspot/seat_editions/service.py` | `tests/test_seat_editions.py` |
| M2 show_aliases | 最长词典匹配保留字符跨度，候选按二元片段覆盖和近似短语排序 | `POST /recommend-seat` | `src/captionspot/show_aliases/contracts.py` `src/captionspot/show_aliases/rewrite.py` `src/captionspot/show_aliases/service.py` | `tests/test_show_aliases.py` |
| M3 sightline_forecast | 兼容百分比与带置信度的新格式，使用过去的核验数据保守兜底 | `POST /recommend-seat` | `src/captionspot/sightline_forecast/contracts.py` `src/captionspot/sightline_forecast/versioned_codec.py` `src/captionspot/sightline_forecast/service.py` | `tests/test_sightline_forecast.py` |
| M4 matinee_cutoff | 匹配现场或公开发放许可的版本与角色，并计算最迟可领时间 | `POST /recommend-seat` | `src/captionspot/matinee_cutoff/contracts.py` `src/captionspot/matinee_cutoff/clearance.py` `src/captionspot/matinee_cutoff/service.py` | `tests/test_matinee_cutoff.py` |
| M5 session_order | 按分数和修订号稳定排序，翻页游标绑定代际与请求身份 | `POST /recommend-seat` | `src/captionspot/session_order/contracts.py` `src/captionspot/session_order/cursor.py` `src/captionspot/session_order/service.py` | `tests/test_session_order.py` |
| M6 booking_receipts | 记录决定与后续结果，按窗口查阅去重后的观测 | `GET /activity` | `src/captionspot/booking_receipts/contracts.py` `src/captionspot/booking_receipts/handover.py` `src/captionspot/booking_receipts/service.py` | `tests/test_booking_receipts.py` |
| M7 subtitle_sightlines | 核验步行通道和字幕视角并投影遮挡平面 | `POST /recommend-seat` | `src/captionspot/subtitle_sightlines/contracts.py` `src/captionspot/subtitle_sightlines/subtitle_sightlines_rules.py` | `tests/test_subtitle_sightlines.py` |

## 边界回归

| 编号 | 故障 | 处理位置 | 测试 |
| --- | --- | --- | --- |
| TRAP-23 | 闭区间会重复纳入已经到期的记录 | `src/captionspot/matinee_cutoff/service.py` | `tests/test_matinee_cutoff.py::TestVisibility::test_explicit_end_is_exclusive` |
| TRAP-26 | 陈旧激活代际覆盖新变动 | `src/captionspot/seat_editions/service.py` | `tests/test_seat_editions.py::TestCatalog::test_adjacent_versions_compare_epoch` |
| TRAP-41 | 进程重启不能丢失已发布代际 | `src/captionspot/seat_editions/service.py` | `tests/test_seat_editions.py::TestCatalog::test_commit_and_restart` |
| TRAP-42 | 未来新格式特征降级到最近可信快照 | `src/captionspot/sightline_forecast/service.py` | `tests/test_sightline_forecast.py::TestSignal::test_future_forecast_falls_back` |
| TRAP-43 | 空查询无候选也有确定结果 | `src/captionspot/show_aliases/service.py` | `tests/test_show_aliases.py::TestRetrieval::test_empty_request_distinct_from_dirty_row` |
| TRAP-45 | 混合全角与表情的别名仍能回切原文 | `src/captionspot/show_aliases/service.py` | `tests/test_show_aliases.py::TestRetrieval::test_rewrite_offsets` |
| TRAP-53 | 加入其他候选不改变已存在候选的信号 | `src/captionspot/sightline_forecast/service.py` | `tests/test_sightline_forecast.py::TestSignal::test_candidate_invariance_in_mixed_batch` |
| TRAP-54 | 修改字典后下游不复用上一份索引 | `src/captionspot/show_aliases/service.py` | `tests/test_show_aliases.py::TestRetrieval::test_upstream_dictionary_replacement` |
| TRAP-61 | 回退或宽区间余票靠零偏角反超高置信余票 | `src/captionspot/subtitle_sightlines/service.py` | `tests/test_queue_guards.py::TestAntiInversion` |
| TRAP-62 | 隔板只挡字幕边缘却被当成完全遮挡或只改说明 | `src/captionspot/subtitle_sightlines/subtitle_sightlines_rules.py` | `tests/test_queue_guards.py::TestDividerObstruction` |
| TRAP-63 | 余票与视线双劣势场次仍留在队列 | `src/captionspot/subtitle_sightlines/service.py` | `tests/test_queue_guards.py::TestDoubleWeakRemoval` |

发布安装同一个版本的索引、信号、限制与排序策略。服务以一次读取获得内容和实时限制，每张回执记录使用的版本与激活代际。
