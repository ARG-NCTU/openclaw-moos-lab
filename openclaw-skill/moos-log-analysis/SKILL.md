---
name: moos-log-analysis
description: "Query and explain MOOS/USV log statistics, quality, trajectories, observed activity, extent, and avoidance modes. Choose Dashboard datasets or the external date-range USV controller; preserve source-specific definitions and asynchronous job IDs."
---


# 日誌統計與分析

先辨識使用者指定的是 Dashboard 資料集，還是外部 USV 日期區間資料。
這是兩條既有分析流程，不宣稱資料已互通或篩選條件可以任意混用。
讀取 [介面與資料來源](references/backends.md) 及 [統計定義](references/definitions.md)。

## Dashboard 資料集流程

- 使用 Action Router 的 get_log_datasets、get_log_summary、get_log_quality、get_log_contacts。
- dataset 使用實際列出的 ID；依需求加入 community、recording_group，contact 僅限模式事件查詢。
- 回報 returned_rows、truncated、篩選條件與資料來源；需要更多資料才調整limit，不能默默當成全資料。
- 日期篩選不是目前這組查詢 API 的欄位；不能把 start/end 塞進 get_log_summary。
- 匯入本機檔案／資料夾與分析最新完成實驗時，沿用 Dashboard 既有匯入面板與分析按鈕。
  dataset_manager.py 沒有一般使用者 JSON CLI；不能猜造其命令列，也不能自行建立任意 Python one-liner。
- UI 成功完成匯入後再列出資料集。不要將「已加入匯入工作」說成「已完成分析」。
- 本次拆分未新增聊天專用檔案選擇器或讓任意新模擬自動加入分析。

## 外部日期區間 USV 流程

- 使用既有 `/home/arg-4090/usv-log-analysis/usvctl.py` 的 query 與 status。
- 保持原始資料唯讀；只透過控制器產生衍生結果，不直接修改資料庫或日誌。
- 日期使用 Asia/Taipei，YYYY-MM-DD，首尾日期含在內。未指定日期範圍時追問。
- 船名使用小寫字母、數字、底線或連字號；使用者要求全船時省略 --vessel。
- query 回傳真正 job_id 後查一次 status；往後進度詢問沿用同一 job_id，不重新提交。
- 無已知 job_id 時 status 不帶 --job，查最新分析。不要直接呼叫內部 _run。
- 背景作業獨立於聊天，未配置自動完成通知；不要承諾主動通知。
- completed 才報結果，包含日期、船舶、指標、品質限制、job_id 與實際結果路徑。

## 正確解釋

模式事件、觀測接近候選、唯一 encounter、已確認實際避碰動作是不同統計。
null/NR 是無可確認值，不能改成0。座標外接矩形不是掃描覆蓋面積，取樣折線也不是已驗證真實航程。
按船加總的船時不能稱團隊任務的時鐘時間。缺資料、品質旗標與未驗證的實船／模擬分類要保留。
先查已存在的報告，不因一般查詢就重新處理大型原始日誌。
