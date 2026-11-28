# 執行請求格式

## 既有聊天入口

使用 `python3 /home/arg-4090/openclaw-moos-lab/dashboard/moos_chat_tool.py 'JSON'`。

```json
{"op":"fleet_status","request_id":"__TURN_ID__-status1"}
```

```json
{"op":"fleet_start","request_id":"__TURN_ID__-start","fleet_dir":"請填實際回傳的 fleet_dir","timeout":300,"viewer":true}
```

fleet_run：頂層使用 op、request_id、plan、timeout、viewer；plan 格式請讀 planner 指引。
fleet_start 不接受新的 plan 或 warp；時間倍率已在版本的 plan 中。

```json
{"op":"fleet_stop","request_id":"__TURN_ID__-stop","job_id":"請填最新 fleet_status 實際回傳的 fleet_日期_時間_雜湊"}
```

```json
{"op":"start","request_id":"__TURN_ID__-start","mission_id":"triangle_demo","parameters":{"survey_speed_alt":1.2,"return_speed":2},"warp":3,"timeout":300}
```

單船 run 使用相同欄位，再加上 waypoints 與 return_point；讀 planner 後才組合建立並啟動。
status、viewer_status、viewer_start 僅帶 op 和 request_id。
單船 warp 為1～100整數，timeout為30～3600實際秒；fleet啟動timeout為10～3600實際秒。
parameters 仍受 parameter_policy 與目前任務的後端政策限制。

## 其他既有 Action Router 操作

使用 `python3 /home/arg-4090/openclaw-moos-lab/dashboard/action_router.py 'JSON'`。
此處用 action，不能誤傳 op；這是不同的既有入口。

```json
{"action":"get_status","request_id":"__TURN_ID__-lab"}
```

```json
{"action":"get_guard_status","request_id":"__TURN_ID__-guard"}
```

```json
{"action":"experiment_stop","request_id":"__TURN_ID__-stop"}
```

experiment_stop 目前會連帶停止 Viewer；如需維持畫面，先明說這項現有行為。
viewer_start/viewer_stop/viewer_restart/viewer_status 使用相同 action 命名。
recover 使用 action="recover"；emergency_stop 額外需要 confirmation="EMERGENCY_STOP"。

單船重複實驗：

```json
{"action":"repeat_start","request_id":"__TURN_ID__-repeat","parameters":{"survey_speed_alt":1.2,"return_speed":2},"warp":3,"timeout":300,"repeats":3,"max_failures":2,"min_repeats":3}
```

先確認當前選定任務。repeats為1～20；max_failures為1～10；min_repeats不能超過repeats。
repeat_start 不是多船或最佳化；不要用它代替 fleet_run 或 optimizer_start。
