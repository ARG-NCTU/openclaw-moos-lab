# 分析介面與資料來源

## Dashboard 已登錄資料集

入口為 `python3 /home/arg-4090/openclaw-moos-lab/dashboard/action_router.py 'JSON'`。

```json
{"action":"get_log_datasets","request_id":"__TURN_ID__-datasets"}
```

```json
{"action":"get_log_summary","request_id":"__TURN_ID__-summary","dataset":"logs_0416","community":"js1","recording_group":"exp_20260416_0322","limit":20}
```

```json
{"action":"get_log_contacts","request_id":"__TURN_ID__-contacts","dataset":"logs_0416","community":"js1","contact":"js2","recording_group":"exp_20260416_0322","limit":20}
```

get_log_quality 使用相同的資料集／船舶／紀錄組篩選；contact只適用get_log_contacts。
limit為1～100整數。get_log_datasets不接受篩選欄位。
上面的資料集與船名只是既有例子；使用者選擇其他資料時先列出實際資料集。

若匯入來源位於使用者電腦、而 Dashboard 在遠端主機，使用UI的檔案／資料夾上傳；
若來源已在 Dashboard 主機，可使用其主機檔案瀏覽。不要將遠端主機路徑當成瀏覽器電腦的路徑。

## 外部 USV 日期控制器

```bash
python3 /home/arg-4090/usv-log-analysis/usvctl.py query --start 2026-04-01 --end 2026-04-30 --vessel js2 --scope deployed_nonmanual
```

```bash
python3 /home/arg-4090/usv-log-analysis/usvctl.py status --job 實際回傳的job_id
```

```bash
python3 /home/arg-4090/usv-log-analysis/usvctl.py status
```

scope可為deployed_nonmanual或all_observed，只過濾extent計算，不會自動改變distance_km的控制狀態範圍。
背景查詢依賴systemd user服務與已處理的資料庫、date_query_v2、distance_scope、speed_report、
avoidance_details、proximity_report、extent_query與track_plot等模組。此 skill 不取代或重新實作它們。
track_plot失敗可能只令地圖不可用；檢查實際status與error，不把其餘統計一併當成成功或失敗。
查詢不支援任意新資料夾；新來源需先納入該外部系統的既有處理流程。
