---
name: moos-runtime-control
description: "Inspect, start, stop, and monitor existing single-vessel or fleet simulations; manage the read-only Viewer and guarded recovery. Use for execution, progress, process health, completion evidence, and stopping the correct job."
---


# 模擬執行與狀態控制

讀取 [執行請求格式](references/requests.md)。先辨識單船／多船與使用者授權的具體動作。
保留 moos_chat_tool、Action Router 與各服務的既有驗證、程序鎖、request_id 和回執。

## 狀態判斷

- 單船：moos_chat_tool 的 status；多船：fleet_status。不要用單船狀態代替 fleet 狀態。
- 整體及程序保護：Action Router 的 get_status、get_guard_status、autopilot_status。
- Viewer：viewer_status。viewer active=true 不代表任務運行、瀏覽器已開分頁或船都在視野內。
- 使用本輪觀測時間。active=false 時的 job 是歷史紀錄；程序數不是船數。
- fleet 狀態 complete 且逐船有 MISSION=complete 才可稱各船完成；同時檢查錯誤與清理結果。

## 啟動與停止

1. 啟動前查詢整體、fleet、experiment 與必要的 autopilot 狀態；有工作或狀態不明時不重疊啟動。
2. 使用 planner 已驗證的同一份 plan／版本。只要使用者已明確授權且參數完整，不反覆要求確認。
3. 已建立多船版本用 fleet_start；只有預覽時可用 fleet_run 建立並啟動同一份 plan。
4. 啟動回執為 starting/running 時回報已開始及 job_id，不宣稱完成。
5. 進度詢問只查狀態，不重新提交任務。逾時時查原工作，不自動重跑。
6. 停止多船先查最新 fleet_status，再將實際 job_id 傳給 fleet_stop；不要以 experiment_stop 代替。
7. 停止或暫停結果仍為 requested/stopping 時，說明正在等待停止；不能說已清理完成。

## Viewer 與復原

- 只要求看船時只開 Viewer，不啟動實驗。明說唯讀畫面需另外連接，不宣稱已替使用者開啟瀏覽器。
- 畫面只看到一船時檢查各船狀態及相機範圍；不要直接判斷其餘船不存在。
- 本模組尚未提供自動相機控制工具；不要自行執行原始 uPokeDB 或捏造 zoom 操作。
- recover 前取得 get_guard_status，只有 safe_to_recover=true 且使用者要求復原時才呼叫 recover。
- emergency_stop 只在使用者明確要求緊急中止時使用，附 confirmation="EMERGENCY_STOP"。
  一般「停止」不擴大為緊急中止。
- 禁止手動 kill/pkill、刪 lock、改 PID、另開 pAntler。保留後端的失敗訊息。

此模組負責執行生命週期；參數搜尋與 Autopilot 的控制交由 moos-optimization。
