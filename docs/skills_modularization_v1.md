# MOOS skills 模組拆分 v1

## 分工與執行

| Skill | 責任 | 既有執行元件 |
|---|---|---|
| moos-assistant | 對話協調、按需載入、授權與證據整理 | moos_chat_context / moos_chat_tool / Gateway question API |
| moos-mission-planner | 單船與多船計畫、預覽、建立版本、選擇 | mission_service / fleet_catalog / fleet_builder |
| moos-runtime-control | 啟停、進度、Viewer、程序保護與復原 | experiment_service / fleet_service / viewer_service / moos_guard |
| moos-optimization | 候選搜尋、Autopilot、最佳紀錄 | action_router / moos-lab / moos_optimize / moos_autopilot |
| moos-log-analysis | 資料集查詢、日期查詢、品質與結果解釋 | log_query_service / dataset_manager / 外部usvctl |

共用 Action Router 與現有驗證。skill 是給同一個 agent 按需讀取的工作指引，
不是新增五個 agent，也不是具有隔離權限的五個伺服器。
沒有將所有 Python 服務複製到各 skill；本次主要拆分 agent 工作流程與工具使用契約。
跨模組組合仍由同一 agent 讀取後執行，尚無獨立程序式工作流引擎保證每個步驟一定被調用。

## 檔案

版本控制來源：/home/arg-4090/openclaw-moos-lab/openclaw-skill/<名稱>/SKILL.md及references。
OpenClaw部署副本：指定workspace/skills/<名稱>。驗證器檢查來源與部署副本一致，避免副本漂移。
聊天室：moos_chat_tool.guide載入assistant與模組目錄；skill_read讀取白名單文件與references。
其他既有op仍經原本run與回執；不替換Action Router、生命週期服務或提問傳輸。
模組讀取紀錄：dashboard/logs/skill_usage/；包含skill、雜湊、request_id與時間，不含使用者聊天內容。
模組讀取紀錄代表指引載入，不等於相應實驗已執行或已完成。

## 安裝與復原

stage只在tools/skill_split_v1/staged準備文件，不改現有載入位置或後端。
activate檢查上傳版本指紋，備份後部署五個模組，封存舊runner、usv-analysis及舊專案runner來源。
只封存已知舊skill目錄，不清空整個skills目錄、不改openclaw.json與exec權限。
若新名稱在其他已知載入位置存在，停止並回報衝突；不覆蓋不明同名skill。
每個變更保留原始內容與權限；rollback先確認沒有後續變更，再逐一復原。
復原時仍需重新啟動Dashboard及開新對話，才能使用復原後的載入內容。

## 測試順序

1. verify檢查5個skill、參考文件、來源/部署一致、Python語法、後端指紋、OpenClaw實際可見性。
2. restart_dashboard.py重新啟動Dashboard；等待目前聊天回覆完成再重啟。
3. 查/api/chat health的skills_revision=moos_skills_v1，原有question_bridge_revision應保留。
4. 新對話：「先規劃四艘船…不要啟動」。應讀planner、fleet_preview成功；fleet狀態不應新啟動。
5. 新對話：「目前有任務在跑嗎？不要啟動」。應讀runtime並查實際狀態。
6. 新對話：「列出可查詢的日誌資料集，不要重新分析」。應讀log-analysis並只查現有資料。
7. 新對話：「先解釋只測一個候選為什麼會跑多次，不要啟動」。應讀optimization並說明確認運行。
8. 完成上述測試後，明確授權啟動同一個已預覽四船計畫，確認逐船結果與清理。

## 研究紀錄

既有元件：OpenClaw、MOOS-IvP、Ollama與外部工具；本次新增五模組指引、可追蹤按需讀取、
介面契約文件與具備版本檢查/備份/復原的部署工具。不要宣稱本次新增多船避碰、協同或多船最佳化。
論文分別報告靜態驗證、隔離測試、真實agent對話測試及MOOS執行測試；前兩者不能替代後兩者。
整體任務成功率、誤啟動率、澄清次數、延遲、工具錯誤率與模組選擇可作後續評估指標。
