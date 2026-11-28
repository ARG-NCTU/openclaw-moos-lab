# 任務工具格式

以下 __TURN_ID__ 需換成本輪聊天室提供的32位識別碼。request_id 修改操作長度8～56，使用短後綴。

## 單船

```json
{"op":"list","request_id":"__TURN_ID__-list"}
```

```json
{"op":"create","request_id":"__TURN_ID__-create","mission_id":"triangle_demo","waypoints":"0,-20:80,-20:40,-80:0,-20","return_point":"0,-20"}
```

```json
{"op":"select","request_id":"__TURN_ID__-select","mission_id":"triangle_demo"}
```

mission_id 使用小寫字母開頭、小寫字母／數字／底線，長度3～48；此為聊天入口的限制。
waypoints 與 return_point 使用座標字串，不能傳陣列。為保留完整閉合航線，示例包含4個點。
參數值交由後端政策驗證；單船巡航速度欄位為 survey_speed_alt。

## 多船預覽與建立

```json
{"op":"fleet_preview","request_id":"__TURN_ID__-preview","plan":{"fleet_id":"triangle_four","warp":3,"triangle":{"count":4,"origin":[0,-20],"spacing":[200,0],"width":80,"height":60,"speed":1.2,"return_speed":2}}}
```

只建立時，保留完整 plan，將 op 改為 fleet_create，並使用不同 request_id。
plan 中不可放 timeout 或 viewer；它們是啟動操作的頂層欄位。
triangle 支援 count、origin、spacing、width、height、speed、return_speed、names。
對話入口設計上限為64艘，這是資源檢查上限，不代表已實測64艘。

每艘船獨立設定時：

```json
{"op":"fleet_preview","request_id":"__TURN_ID__-preview","plan":{"fleet_id":"custom_pair","warp":3,"boats":[{"name":"alpha","start":[0,-20],"waypoints":[[0,-20],[80,-20],[40,-80],[0,-20]],"return_point":[0,-20],"speed":1.2,"return_speed":2},{"name":"bravo","start":[200,-20],"waypoints":[[200,-20],[280,-20],[240,-80],[200,-20]],"return_point":[200,-20],"speed":1.2,"return_speed":2}]}}
```

boats 可使用 name、start、waypoints、return_point、speed、return_speed、heading、color。
省略返航點時由既有工具使用起點；不要用範例覆蓋使用者明確指定的數值。

## 查詢版本

```json
{"op":"fleet_list","request_id":"__TURN_ID__-fleets"}
```

```json
{"op":"fleet_get","request_id":"__TURN_ID__-get","fleet_dir":"請填 fleet_list 或 fleet_create 實際回傳的完整路徑"}
```
