# 統計定義與證據界線

## Dashboard

- raw_gap_limited_track_km：不跨越超過設定缺資料間隔的座標取樣折線，尚未確認為真實航程。
- activity_observed_minutes：指定旗標期間觀測時間；不是已確認有效作業時間。
- raw_activity_track_km：該旗標期間的座標折線。
- activity_bbox_rectangle_km2：旗標期間座標外接矩形，不是實際覆蓋面積。
- raw_mode_episode_count／merged_mode_interval_count：各船日誌中的模式事件／合併區間。
- encounter_count／actual_avoidance_maneuver_count：依實際回傳，null必須保留為NR。
- recording_group只是紀錄分組，尚非已確認的獨立實驗邊界。
- screening_passed不保證定位正確；顯示品質警示與資料缺口。

## 外部 USV

- distance_km：目前處理規則下跨控制狀態的觀測距離，不自動等於自主航行距離。
- deployed_nonmanual_distance_km：已確認DEPLOY=true、MOOS_MANUAL_OVERRIDE=false期間的觀測距離。
- deployed_nonmanual_h：上述條件內、位置資料覆蓋的時間。
- condition_not_met_h：未符合條件的紀錄時間，不自動等於停船或無任務時間。
- unknown_h／unknown_seconds：控制狀態無法分類；秒數直接使用unknown_seconds，不從四捨五入小時回推。
- position_coverage_h是小時，不是百分比；unknown_fraction_of_coverage乘100才是百分比。
- distance_by_control_state_km.unclassified是缺少配對控制區間，與unknown控制狀態不同。
- deployed_nonmanual_without_accepted_track_h非零時一併回報。
- 距離狀態分配假設接受的軌跡區段內等速，仍受原品質限制影響。
- mode_starts_after_idle：觀測到idle後進入避碰模式，不是實際避碰動作或已確認encounter。
- mode_intervals_overlapping：與查詢時段重疊的模式區間，不代表船舶同時遭遇。
- observed_proximity_candidates：有方向、逐來源的觀測接近候選，不是跨船去重的唯一encounter。
- quality_flagged_sources：帶品質警示的來源；bbox_km2_estimate仍是估計矩形範圍。
- known_vessel_hours與known_union_hours分別是船時加總及時間聯集，不可互換。
- 保留實船／模擬分類、船名別名與已確認encounter／實際避碰次數的未驗證狀態。
- 不自動把位置覆蓋時間改稱「在海上時間」；需要可驗證的離岸／靠岸或海域判定規則。
