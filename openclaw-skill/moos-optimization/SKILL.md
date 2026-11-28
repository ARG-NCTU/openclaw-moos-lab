---
name: moos-optimization
description: "Operate the existing MOOS-IvP optimizer and finite Autopilot cycles, inspect best results, and explain candidate versus confirmation runs. Use for parameter search, optimizer pause/resume/stop, and unattended optimization."
---


# 參數最佳化與 Autopilot

沿用既有 Action Router 與 moos-lab 包裝器，不直接執行 moos_optimize.py 或 moos_autopilot.py。
讀取 [控制格式](references/requests.md)。缺少有限次數時追問；不要自行啟動無限搜尋。

## 開始前

查 get_status、get_guard_status、autopilot_status，必要時查 fleet_status 與 experiment_status。
只有整體 idle、控制器 inactive、optimizer/experiment/batch lock 都未被持有，且 fleet 與其他工作未執行時才開始。
使用者要求「最多測試1個候選參數」是一次 optimizer 操作，不是10輪 Autopilot。
每個候選可能需要多次確認運行；候選數、實驗執行次數與 Autopilot 循環數分開回報。

## 控制與限制

- optimizer_start/optimizer_resume：本 skill 保留原研究流程的1～10個候選、warp=10、timeout=180秒。
  後端可接受較大範圍不表示此 skill 自動提高搜尋預算；超出時解釋目前指引並詢問具體需求。
- pause/stop 是既有優雅停止，可能等待目前候選或確認運行結束；收到 stop_requested 不能說已停止。
- Autopilot 只在明確授權無人值守最佳化時啟動。max_cycles 須明確為1～10整數；缺少時追問。
- 一次授權涵蓋該有限循環，不每輪再問。現有流程每輪1候選、warp10、timeout180、冷卻60秒、連續失敗2次停止。
- Autopilot 與一般 optimizer 是不同控制器。先辨識當前工作；停止 Autopilot 時不要只停 optimizer。
- 使用 get_best 回報已確認的歷史最佳與成功次數；不要聲稱它已套用到目前任務。
- 自訂任務是否支援最佳化依目前任務與後端回執判斷。沒有綁定則回報尚未設定，不能繞回原始預設任務。
- 不支援多船最佳化；此 skill 拆分不會新增該能力。

操作後重新查狀態，回報實際 candidate/cycle 進度、停止旗標、錯誤及 best 前後變化。
