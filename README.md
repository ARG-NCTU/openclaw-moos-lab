# OpenClaw MOOS Lab

**以自然語言操作 MOOS-IvP 的任務規劃、模擬控制、參數最佳化與航行日誌分析平台。**

使用者透過 Dashboard 或專屬聊天室描述需求，由 OpenClaw Agent（龍蝦）選擇適合的 Skills、整理工具參數，再透過受控後端執行。MOOS-IvP 負責航行行為、控制與模擬；平台保存任務版本、執行快照、工具回執及分析結果，供查詢與追溯。

本文件對應 `moos_skills_v1` 模組化架構，整理日期為 **2026-12-01**。目前為以 Ubuntu 本機環境為主的研究平台；下載程式碼不代表 MOOS-IvP、OpenClaw、模型或外部歷史資料分析器已一併安裝。

## 目錄

- [功能與適用範圍](#功能與適用範圍)
- [整體系統架構](#整體系統架構)
- [Skills 架構](#skills-架構)
- [程式與資料目錄](#程式與資料目錄)
- [環境需求與首次準備](#環境需求與首次準備)
- [啟動與健康檢查](#啟動與健康檢查)
- [日常操作流程](#日常操作流程)
- [多船任務設定](#多船任務設定)
- [開發者工具介面](#開發者工具介面)
- [最佳化與 Autopilot](#最佳化與-autopilot)
- [日誌匯入與統計分析](#日誌匯入與統計分析)
- [執行保護與資料追溯](#執行保護與資料追溯)
- [Skills 部署與版本維護](#skills-部署與版本維護)
- [故障排查](#故障排查)
- [驗證狀態與已知限制](#驗證狀態與已知限制)

## 功能與適用範圍

| 功能 | 使用方式與範圍 |
| --- | --- |
| 自然語言操作 | 透過專屬聊天室描述任務、查詢狀態、調整計畫與追問結果 |
| 單船任務 | 建立與選擇航點任務，設定巡航速度、返航點及返航速度 |
| 多船任務 | 為各船配置獨立航點與返航點，預覽、建立版本、啟動及逐船監測 |
| 模擬生命週期 | 單次、重複實驗、狀態查詢、停止與受保護的復原 |
| 原生畫面 | 透過 pMarineViewer 與唯讀網頁串流檢視船舶、航點及軌跡 |
| 參數最佳化 | 既有任務的候選參數搜尋、確認運行及歷史最佳紀錄 |
| 有限 Autopilot | 在明確指定循環數後，執行有限次無人值守最佳化 |
| 日誌分析 | 查詢已登錄資料集、品質資訊、航跡、觀測時間及模式區間 |
| 執行追溯 | 保存 request_id、job_id、任務版本、執行快照、回執及 ALOG |

**目前多船功能是各船獨立 waypoint 航行。尚未加入船間自動避碰、協同任務或多船最佳化。** 航線彼此錯開不等於系統具備碰撞避免能力。本文件的啟動範例均指本機模擬。

## 整體系統架構

```mermaid
flowchart TD
    subgraph UI[使用者介面]
        Chat[專屬聊天室]
        Panel[Dashboard 控制與分析面板]
    end
    Server[Dashboard HTTP Server]
    Context[Chat Service 與狀態快照]
    Agent[OpenClaw Agent 與已配置模型]
    Skills[按需求讀取五個 Skills]
    Tool[MOOS Chat Tool]
    Router[Action Router]
    Runtime[任務與實驗服務]
    Optimize[Optimizer 與 Autopilot]
    Analysis[資料集與日誌分析服務]
    MOOS[MOOS-IvP 模擬與行為控制]
    Evidence[任務版本、執行結果與 ALOG]
    Viewer[pMarineViewer 與唯讀串流]
    Chat --> Server
    Panel --> Server
    Server --> Context
    Context --> Agent
    Agent --> Skills
    Agent --> Tool
    Tool --> Router
    Server --> Router
    Router --> Runtime
    Router --> Optimize
    Router --> Analysis
    Optimize --> Runtime
    Runtime --> MOOS
    MOOS --> Evidence
    MOOS --> Viewer
    Evidence --> Analysis
    Analysis --> Server
    Viewer --> Panel
    Tool --> Context
    Context --> Chat
```

圖中為主要控制與資料關係。日誌另有外部 `usvctl.py` 日期區間查詢流程，詳見分析章節。

### 各層責任

| 層級 | 主要元件 | 責任 |
| --- | --- | --- |
| 互動介面 | `dashboard/static/`、`server.py` | 聊天輸入、狀態表、Viewer、資料匯入及分析呈現 |
| 對話協調 | `chat_service.py`、`moos_chat_context.py` | 呼叫 OpenClaw、提供本輪真實狀態快照、保存對話工作 |
| 回覆與提問傳輸 | `chat_bridge.py`、`chat_questions.py` | 整理模型回覆與工具回執，將一般提問與答案接回原對話 |
| Skills 指引 | `moos_skill_catalog.py`、`openclaw-skill/` | 提供模組目錄、按需求載入指引與使用紀錄 |
| 受控工具入口 | `moos_chat_tool.py`、`action_router.py` | 驗證操作欄位、參數政策、請求識別與分派；協調既有服務檢查 |
| 任務管理 | `mission_service.py`、`fleet_catalog.py`、Fleet Builder | 建立與讀取任務、產生航點及多船設定、保留版本 |
| 執行控制 | `experiment_service.py`、`fleet_service.py`、`viewer_service.py` | 啟動、監測、停止、Viewer 管理與執行結果保存 |
| 最佳化 | `bin/moos-lab`、Optimizer、Autopilot | 候選搜尋、重複確認、有限循環及最佳結果管理 |
| 保護機制 | `moos_guard.py`、資源鎖及程序識別 | 防止不相容工作重疊、檢查殘留程序並限制清理範圍 |
| 模擬執行 | MOOSDB、pHelmIvP、模擬器、PID、pShare、pLogger | 行為決策、控制、模擬運動、岸船通訊及原始日誌 |
| 分析 | `dataset_manager.py`、`log_query_service.py`、外部 USV 控制器 | 資料匯入、衍生統計、品質檢查及查詢 |

自然語言由 Agent 轉成結構化請求；自由文字不直接當成任意 Shell 指令。LLM 不取代 pHelmIvP 的航行行為或底層控制迴路。

### 多船執行拓撲

```mermaid
flowchart TD
    Fleet[Fleet Service]
    Shore[岸端 MOOSDB 與 pShare]
    Alpha[alpha：MOOSDB、Helm、模擬器與 Logger]
    Bravo[bravo：MOOSDB、Helm、模擬器與 Logger]
    Other[其餘船舶的獨立社群]
    View[pMarineViewer]
    Results[逐船狀態與執行結果]
    Fleet --> Shore
    Fleet --> Alpha
    Fleet --> Bravo
    Fleet --> Other
    Shore <-->|狀態與指令路由| Alpha
    Shore <-->|狀態與指令路由| Bravo
    Shore <-->|狀態與指令路由| Other
    Shore --> View
    Alpha --> Results
    Bravo --> Results
    Other --> Results
    Results --> Fleet
```

每船有自己的 MOOS 社群、連接埠、航線與日誌。岸端匯集船舶回報並轉送部署指令；這些通訊用於執行與呈現，並不表示已交換避碰決策或進行協同控制。

## Skills 架構

系統使用 **同一個 OpenClaw Agent，按需求讀取五個專業 Skills**。Skills 是工作指引與工具使用契約，不是五個獨立 Agent、五個伺服器或五組隔離權限。

### 模組分工

| Skill | 負責事項 | 主要後端或工具 | 範例需求 |
| --- | --- | --- | --- |
| `moos-assistant` | 理解目標、延續上下文、選擇模組、整合證據與必要追問 | Chat Context、Chat Tool、Gateway 提問介面 | 「先確認平台狀態，再幫我規劃」 |
| `moos-mission-planner` | 單船／多船航線、起點、速度、返航點、預覽與任務版本 | Mission Service、Fleet Catalog、Fleet Builder | 「四艘船各跑一圈三角形，先不要啟動」 |
| `moos-runtime-control` | 模擬啟停、進度、逐船完成證據、Viewer 與受保護復原 | Experiment、Fleet、Viewer Service、Guard | 「開始這個版本，之後查各船進度」 |
| `moos-optimization` | 候選參數搜尋、確認運行、有限 Autopilot 與歷史最佳 | Action Router、`moos-lab`、Optimizer、Autopilot | 「最多測試一個候選參數」 |
| `moos-log-analysis` | 選擇分析來源、資料集或日期查詢、品質與統計解釋 | Log Query、Dataset Manager、外部 `usvctl.py` | 「查已分析資料的航行距離與品質」 |

### 載入與跨模組使用

```mermaid
flowchart TD
    Request[使用者需求與前文]
    Assistant[同一 Agent 讀取 moos-assistant]
    Catalog[Skill Catalog 與 skill_read]
    Planner[moos-mission-planner]
    Runtime[moos-runtime-control]
    Optimization[moos-optimization]
    Logs[moos-log-analysis]
    PlanTool[規劃、預覽與建立版本]
    RunTool[啟停、狀態與 Viewer]
    OptTool[候選與有限循環]
    LogTool[資料查詢與結果解釋]
    Backend[共用受控工具與既有後端]
    Request --> Assistant
    Assistant --> Catalog
    Catalog --> Planner
    Catalog --> Runtime
    Catalog --> Optimization
    Catalog --> Logs
    Planner --> PlanTool
    Runtime --> RunTool
    Optimization --> OptTool
    Logs --> LogTool
    PlanTool --> Backend
    RunTool --> Backend
    OptTool --> Backend
    LogTool --> Backend
    Planner -.規劃後依授權執行.-> Runtime
    Runtime -.有結果後另行查詢或分析.-> Logs
```

例如「規劃並啟動四船任務」會涉及 Planner 與 Runtime；詢問已完成結果時再讀取 Log Analysis。純查詢不應啟動實驗，一般對話也不需要載入所有模組。

這是 Agent 依指引組合工具的架構，目前沒有獨立的程序式工作流引擎保證每個步驟必然執行。模組選擇與對話品質仍須以實際模型測試。

### 來源、部署副本與使用紀錄

| 位置 | 用途 |
| --- | --- |
| `openclaw-skill/<skill>/SKILL.md` | Repo 中的版本控制來源 |
| `openclaw-skill/<skill>/references/` | 請求格式、分析定義與後端說明；部分模組沒有此目錄 |
| `~/.openclaw/workspace/skills/<skill>/` | 預設 OpenClaw workspace 的部署副本；自訂 workspace 以實際設定為準 |
| `dashboard/moos_skill_catalog.py` | 白名單文件讀取、模組資訊、內容雜湊與載入紀錄 |
| `dashboard/logs/skill_usage/` | `instructions_read` 紀錄，包含模組、時間、request_id 與雜湊 |

驗證器會比對來源與部署副本。**Skill 被讀取，只能證明載入了指引，不能證明對應任務已建立、執行或完成。** 真正限制操作範圍的是工具驗證、參數政策、程序鎖與既有執行權限。

## 程式與資料目錄

以下為主要位置；部分目錄由安裝或首次執行產生，不一定包含在乾淨的 clone 中。

| 路徑 | 內容 |
| --- | --- |
| `dashboard/server.py` | HTTP API 與靜態頁面入口 |
| `dashboard/static/index.html` | 控制與分析面板 |
| `dashboard/static/chat.html` | 專屬聊天室 |
| `dashboard/chat_service.py` | OpenClaw 對話服務 |
| `dashboard/moos_chat_context.py` | 本輪狀態快照 |
| `dashboard/chat_bridge.py` | 回覆與工具回執整合 |
| `dashboard/chat_questions.py` | 一般提問與答案傳輸 |
| `dashboard/moos_chat_tool.py` | Agent 使用的 `op` JSON 入口 |
| `dashboard/action_router.py` | 受控 `action` JSON 入口與稽核 |
| `dashboard/moos_runtime_env.py` | 統一 MOOS 執行檔搜尋環境 |
| `dashboard/moos_skill_catalog.py` | Skills 目錄與載入紀錄 |
| `dashboard/mission_service.py`、`fleet_catalog.py` | 單船任務與 Fleet 版本管理 |
| `dashboard/experiment_service.py`、`fleet_service.py` | 單船與多船生命週期 |
| `dashboard/viewer_service.py` | 顯示與串流程序管理 |
| `dashboard/dataset_manager.py`、`log_query_service.py` | 日誌匯入與查詢 |
| `openclaw-skill/` | 五個 Skills 的來源文件 |
| `bin/moos-lab` | Optimizer、Autopilot 與 Guard 的受控 wrapper |
| `bin/moos_guard.py` | 程序與資源保護 |
| `missions/s1_alpha_headless/` | 既有單船基礎模板 |
| `missions/managed/` | 使用者建立的單船任務 |
| `missions/generated_fleets/` | 已建立的多船任務版本 |
| `runs/` | 執行快照、逐船日誌與結果 |
| `config/parameter_policy.json` | 參數政策 |
| `config/active_mission.json` | 當前選定的單船任務 |
| `config/runtime_environment.json` | MOOS 執行檔路徑設定 |
| `config/log_datasets.json` | 已登錄的分析資料集 |
| `imports/moos_logs/` | 匯入資料與分析產物 |
| `optimizer/`、`registry/` | 最佳化狀態與歷史最佳紀錄 |
| `dashboard/logs/` | 聊天、回執、工作狀態與稽核 |
| `tools/fleet_builder_v1/` | 多船設定產生器 |
| `tools/fleet_chat_v1/` | 包含 Dashboard 重新啟動工具 |
| `tools/skill_split_v1/` | Skills 部署、驗證與復原工具 |
| `backups/` | 安裝器產生的修改前備份 |

## 環境需求與首次準備

### 必要元件

| 元件 | 說明 |
| --- | --- |
| Ubuntu／Linux | 現有流程使用 `/proc`、程序識別及 `fcntl`；Windows、macOS 不是本文件保證可直接執行的環境 |
| Python 3 | 現有控制層主要使用標準函式庫；依 repo 隨附依賴檔及實際版本配置 |
| MOOS-IvP | 必須另行安裝，且具備下表列出的模板所需程式 |
| OpenClaw | 已完成 Agent、workspace、模型與 Gateway 設定，Dashboard 子程序能找到 `openclaw` |
| 模型服務 | 使用 OpenClaw 已配置的模型；若採 Ollama，需另外準備服務與模型 |
| Viewer 工具 | 需要畫面時安裝 pMarineViewer、Xvfb、x11vnc、websockify |
| 外部 USV 分析器 | 只有需要日期區間分析時才需要；不應假定它包含於本 repo |

既有整合參考環境包含 OpenClaw `2026.8.1`；這是曾使用的版本，不代表其他版本都相容。Gateway 提問 API、模型工具呼叫及 CLI JSON 回覆須以實際環境驗證。

### MOOS 執行檔

| 類別 | 程式 |
| --- | --- |
| 核心 | `pAntler`、`MOOSDB`、`pLogger`、`pShare`、`pHelmIvP`、`uSimMarineV22`、`pMarinePIDV22`、`pNodeReporter`、`uQueryDB`、`uPokeDB`、`uProcessWatch`、`pRealm` |
| 顯示 | `pMarineViewer`、`Xvfb`、`x11vnc`、`websockify` |
| 額外工具 | `nsplug`、`alogscan`、`aloggrep`、`alogclip`、`alogview`、`uFldNodeComms`、`uFldNodeBroker`、`uFldShoreBroker`、`pHostInfo` |

`uSimMarineV22` 與 `pMarinePIDV22` 是目前模板實際使用的名稱；不要只因安裝了其他同類程式，就假定模板可直接運作。

### 取得程式碼

將下方 URL 換成此 repo 的實際 clone 位址：

```bash
git clone <REPOSITORY_URL> "$HOME/openclaw-moos-lab"
cd "$HOME/openclaw-moos-lab"
```

建議先使用 `~/openclaw-moos-lab`。目前部分元件仍採此預設位置，既有 Skills 部署也可能包含安裝時產生的絕對路徑。搬移專案或換使用者後，需要檢查 wrapper、設定與部署副本；僅設定 `OPENCLAW_MOOS_LAB_ROOT` 不保證所有元件都完成移植。

### 乾淨 clone 與既有部署的差別

1. 先完成 MOOS-IvP、OpenClaw 與模型服務安裝；設定自己的 workspace 與必要執行權限。
2. 確認 repo 中有單船模板、政策、Fleet Runtime、Chat Tool、執行環境載入及五模組來源。
3. 若 release 提供對應的安裝程序，依該版說明部署；本平台歷次修補包有來源指紋與相依版本檢查，不能任意交叉套用。
4. `install_moos_skills_v1.py` 是針對既有研究環境的升級工具，會檢查已知舊 Skills 及後端來源。它不是乾淨機器的通用一鍵安裝器。
5. 若 clone 尚未包含已部署的整合版本，需要先完成對應的初始配置；不要略過來源不符錯誤，或把他人的完整 `.openclaw` 設定與憑證直接搬入。

若 Skill 來源仍有 `__LAB_ROOT__`、`__HOME__` 等佔位字串，代表尚須完成部署時的路徑具體化，不應當成已安裝狀態。

### MOOS 路徑設定

現有執行環境載入器會讀取 `config/runtime_environment.json`，也會查找既有的 `~/moos-ivp/bin`。若使用不同位置，請在首次配置時採用自己的絕對路徑：

```json
{
  "schema_version": 1,
  "bin_dirs": ["/absolute/path/to/moos-ivp/bin"]
}
```

不要直接沿用其他使用者主機的 `/home/...` 路徑。執行中的任務不應透過手改設定或任務檔切換環境。

## 啟動與健康檢查

以下步驟適用於已完成前述部署的 repo。在 MOOS 主機的終端機執行。

### 1. 檢查執行環境

```bash
cd "$HOME/openclaw-moos-lab"
python3 dashboard/moos_runtime_env.py --lab-root "$HOME/openclaw-moos-lab"
```

核心預期為 `ok=true`、`missing_core=[]`；需要畫面時再確認 `viewer_ready=true`、`missing_viewer=[]`。這只驗證執行檔可被找到，尚未驗證共享函式庫、行為或模擬動力學。

### 2. 啟動或重新啟動 Dashboard

先等目前聊天回覆結束，再執行：

```bash
python3 tools/fleet_chat_v1/restart_dashboard.py
```

預期回傳 `ok=true`、`status=running`、`openclaw_available=true`。此工具重新啟動 Dashboard，不會替使用者啟動船舶任務；遇到無法確認身分的埠占用服務時會拒絕停止它。

| 介面 | 本機網址 |
| --- | --- |
| 控制與分析面板 | <http://127.0.0.1:8080/> |
| 專屬聊天室 | <http://127.0.0.1:8080/chat.html> |
| Viewer | <http://127.0.0.1:6080/vnc.html?autoconnect=true&resize=scale&view_only=true&reconnect=true> |

`127.0.0.1` 指執行服務的那部主機。在另一部電腦開啟上述網址，會連向那部電腦自己；預設部署不是公開網站。Viewer 也必須已由服務啟動，網址才有畫面。

### 3. 檢查聊天室後端版本

```bash
curl -sS \
  -H 'Content-Type: application/json' \
  -d '{"op":"health"}' \
  http://127.0.0.1:8080/api/chat \
  | python3 -m json.tool
```

| 欄位 | 此整合版本預期值 |
| --- | --- |
| `ok` | `true` |
| `engine` | `openclaw` |
| `available` | `true` |
| `capabilities_revision` | `fleet_chat_v1` |
| `reply_bridge_revision` | `chat_reply_bridge_v1` |
| `question_bridge_revision` | `chat_questions_v1` |
| `question_transport` | `gateway_question_rpc` |
| `skills_revision` | `moos_skills_v1` |
| `skill_module_count` | `5` |
| `skill_loading` | `on_demand_instructions` |
| `runtime_environment.ok` | `true` |
| `runtime_environment.viewer_ready` | 需要 Viewer 時為 `true` |

一般 `/api/health` 只用於 HTTP 服務存活檢查；上面的 `/api/chat` 健康查詢才能檢查聊天整合版本。健康回傳不代表五個 Skills 或提問卡片都完成了端到端驗收。

更新程式後，強制重新整理頁面（例如 `Ctrl+Shift+R`），並按「新對話」，避免沿用舊介面與過期對話說明。

## 日常操作流程

建議順序為：**查狀態 → 預覽 → 建立版本 → 明確要求啟動 → 追蹤原工作 → 查結果與清理 → 匯入或查詢分析資料。**

### 1. 先讀取平台狀態

在聊天室輸入：

> 請讀取目前平台狀態，分別確認單船 Experiment、Fleet、Optimizer、Autopilot、Viewer 及資源鎖。請附觀測時間與實際工作 ID。這次只查詢，不建立任務、不啟動或修改任何工作。

不能以 Viewer 活躍推斷有船在航行，也不能把 MOOS 程序數當成船數。最近一輪已結束的 Fleet 紀錄應標為歷史資料。

### 2. 單船任務

依序提出需求：

> 幫我建立單船任務 triangle_demo，航線為 (0,-20) → (80,-20) → (40,-80) → (0,-20)，返航點為 (0,-20)。先不要啟動。

> 啟動剛才建立的 triangle_demo，巡航 1.2 m/s、返航 2 m/s、時間倍率 3、逾時 300 實際秒。

> 查這一輪的實際狀態、完成證據與結果位置。

建立、選擇與啟動是不同操作。修改參數前確認作用於哪個任務；歷史最佳參數不代表已自動套用到目前任務。

### 3. 多船預覽

> 規劃四艘船 alpha、bravo、charlie、delta，各跑一圈寬 80 公尺、高 60 公尺的三角形，再回自己的起點。第一艘從 (0,-20) 出發，其餘整條航線向東依序平移 200 公尺。巡航 1.2 m/s、返航 2 m/s、時間倍率 3，fleet_id 為 triangle_four。只預覽，不建立也不啟動。

預覽應列出每船起點、航點、返航點與速度，工具回執應確認尚未建立或啟動。

### 4. 建立版本與啟動

> 按照剛才已驗證的完整計畫建立任務版本，保留舊版本，先不要啟動。請回報 fleet_dir。

確認版本後，要執行模擬時再輸入：

> 啟動剛才建立的四船版本，逾時 300 實際秒，開啟 Viewer。沿用版本內的航線、速度與時間倍率。

若僅有預覽，也可以明確要求沿用同一份計畫建立並啟動。Agent 應保留同一份計畫，不能改用其他內建範例。

### 5. 追蹤與停止

> 查剛才這輪 Fleet 的最新狀態，逐船列出階段、完成證據、錯誤、日誌及清理結果。

若要停止：

> 停止目前這一輪四船任務，保留 Viewer。先查最新 job_id，再停止該工作並確認清理結果。

多船停止必須對準該輪 Fleet；單船 `experiment_stop` 不應拿來代替 `fleet_stop`。目前單船停止路徑會連帶停止 Viewer，多船一般停止則保留 Viewer。

### 6. 判讀執行結果

| 回傳或觀測 | 正確解讀 |
| --- | --- |
| 預覽 `ok=true` | 計畫通過該入口驗證；尚未證明能實際航行 |
| 建立成功並取得 `fleet_dir` | 已有任務版本；尚未啟動 |
| `starting` | 背景工作正在準備 |
| `running` | 任務進行中 |
| `stopping`／`stop_requested` | 已收到停止請求，仍需查詢是否完成 |
| Fleet `complete` 且逐船 `MISSION=complete` | 各船符合目前任務完成條件；再核對錯誤與清理 |
| Viewer `active=true` | 顯示／串流程式活躍，可能保留上輪畫面 |
| `interrupted`／錯誤／逾時 | 需查原工作與清理情況，不能當成完成或直接重送啟動 |

航點完成判定沿用 capture/slip 半徑，不表示船舶精確穿過航點中心，也不構成已驗證的導航精度。

## 多船任務設定

### 三角形捷徑

以下是 `plan` 物件；可交給 `fleet_preview`、`fleet_create` 或 `fleet_run`：

```json
{
  "fleet_id": "triangle_four",
  "warp": 3,
  "triangle": {
    "count": 4,
    "origin": [0, -20],
    "spacing": [200, 0],
    "width": 80,
    "height": 60,
    "speed": 1.2,
    "return_speed": 2,
    "names": ["alpha", "bravo", "charlie", "delta"]
  }
}
```

| 船名 | 起點與返航點 | 一圈航線 |
| --- | --- | --- |
| alpha | `(0,-20)` | `(0,-20) → (80,-20) → (40,-80) → (0,-20)` |
| bravo | `(200,-20)` | `(200,-20) → (280,-20) → (240,-80) → (200,-20)` |
| charlie | `(400,-20)` | `(400,-20) → (480,-20) → (440,-80) → (400,-20)` |
| delta | `(600,-20)` | `(600,-20) → (680,-20) → (640,-80) → (600,-20)` |

座標是 mission local frame，單位為公尺，x 正方向為東、y 正方向為北。`80 × 60` 代表三角形的寬與高，不是三邊長或實際掃描覆蓋面積。`spacing` 表示整條航線的平移量；它不保證任意時刻的實際船間距離。

### 每船自訂航點

非三角形、不同航線或不同速度時，使用 `boats`；`triangle` 與 `boats` 二擇一。

```json
{
  "fleet_id": "custom_pair",
  "warp": 3,
  "boats": [
    {
      "name": "alpha",
      "start": [0, -20],
      "waypoints": [[0, -20], [80, -20], [40, -80], [0, -20]],
      "return_point": [0, -20],
      "speed": 1.2,
      "return_speed": 2
    },
    {
      "name": "bravo",
      "start": [200, -20],
      "waypoints": [[200, -20], [280, -20], [280, -100], [200, -20]],
      "return_point": [200, -20],
      "speed": 1.5,
      "return_speed": 2
    }
  ]
}
```

可選欄位包含 `heading`、`color`；未指定 `return_point` 時使用起點。閉合航線已回到起點時，返航階段可能沒有額外距離。

### 此版本入口範圍

| 參數 | 範圍或規則 |
| --- | --- |
| 多船對話入口船數 | 1–64；64 是輸入與資源檢查上限，並非已實測能力 |
| 多船座標 | 各軸 ±50,000 公尺 |
| 多船速度 | 0.1–4 m/s |
| 多船時間倍率 | 1–20 |
| 每船航點 | 最多 100 個 |
| 多船啟動 timeout | 10–3600 實際秒；完成監測與啟動就緒等待屬不同階段 |
| 單船聊天啟動 | warp 1–100、timeout 30–3600 實際秒；參數另受政策約束 |
| 單船巡航速度欄位 | `parameters.survey_speed_alt` |
| 多船巡航速度欄位 | `triangle.speed` 或各船的 `speed` |

以目前後端驗證結果及參數政策為準，不應把某個入口的範圍套用到其他入口。

## 開發者工具介面

一般使用者可直接使用聊天室。開發或整合時，請區分以下格式：

| 入口 | 操作欄位 | 用途 |
| --- | --- | --- |
| `dashboard/moos_chat_tool.py` | `op` | Planner 與 Runtime 常用的 Agent 工具 |
| `dashboard/action_router.py` | `action` | 受控後端動作、分析與最佳化 |
| `POST /api/chat` | `op` | 聊天服務操作，例如 `health`；不是任意 Fleet 工具轉送入口 |
| `POST /api/action` | `action` | HTTP 版受控動作入口 |
| `bin/moos-lab` | 固定子命令 | 整體狀態、Guard、Optimizer 與 Autopilot wrapper |

不要混用 `op` 與 `action`。以下 JSON 可供整合端參考；`request_id` 請替換成每個邏輯操作自己的識別碼。

### 查詢與預覽

```bash
python3 dashboard/moos_chat_tool.py '{"op":"fleet_status","request_id":"example-status-001"}'
python3 dashboard/action_router.py '{"action":"get_guard_status","request_id":"example-guard-001"}'
```

只預覽四船計畫：

```bash
python3 dashboard/moos_chat_tool.py '{"op":"fleet_preview","request_id":"example-preview-001","plan":{"fleet_id":"triangle_four","warp":3,"triangle":{"count":4,"origin":[0,-20],"spacing":[200,0],"width":80,"height":60,"speed":1.2,"return_speed":2}}}'
```

### 規劃與執行的不同操作

| `op` | 必要內容 | 結果 |
| --- | --- | --- |
| `fleet_preview` | 完整 `plan` | 驗證與預覽，不建立、不啟動 |
| `fleet_create` | 完整 `plan` | 建立版本，不啟動 |
| `fleet_list` | 無其他任務參數 | 列出版本 |
| `fleet_get` | 實際回傳的 `fleet_dir` | 讀完整版本 |
| `fleet_run` | 完整 `plan`、啟動欄位 | 建立版本後啟動 |
| `fleet_start` | 既有 `fleet_dir`、啟動欄位 | 啟動指定版本 |
| `fleet_status` | 無其他任務參數 | 查目前或最近一輪及各船狀態 |
| `fleet_stop` | 最新查得的 `job_id` | 停止指定一輪 |

啟動 JSON 格式示意如下，只有確定要執行模擬時才提交：

```json
{
  "op": "fleet_start",
  "request_id": "replace-with-new-operation-id",
  "fleet_dir": "replace-with-actual-returned-fleet-dir",
  "timeout": 300,
  "viewer": true
}
```

`timeout`、`viewer` 是啟動請求的頂層欄位，不放進 `plan`。`fleet_start` 沿用版本內的 warp，不接受另傳的新 plan 或 warp。

單船 `create` 使用座標字串，例如 `"waypoints":"0,-20:80,-20:40,-80:0,-20"`、`"return_point":"0,-20"`；多船 `boats` 使用座標陣列。聊天入口的單船 `mission_id` 為小寫字母開頭、只含小寫字母／數字／底線，長度 3–48。

### 唯讀診斷

```bash
./bin/moos-lab status
./bin/moos-lab guard-status
./bin/moos-lab autopilot-status
./bin/moos-lab best
python3 dashboard/moos_skill_catalog.py describe
python3 dashboard/moos_skill_catalog.py usage --limit 20
```

這些結果代表各自的查詢範圍；OpenClaw Session 或 Gateway 活躍不能代替 MOOS 任務狀態。

## 最佳化與 Autopilot

### 三個不同的計數

| 名稱 | 意義 |
| --- | --- |
| 候選數 | 要評估多少組候選參數 |
| 實驗次數 | 實際執行多少次模擬；包含對候選的確認運行 |
| Autopilot 循環數 | 外層控制器執行幾輪既定最佳化流程 |

一個候選可能需要多次運行確認，因此「一個候選」不保證只啟動一次模擬。歷史最佳紀錄保存在 `registry/best.json`；是否已套用到目前任務，要另查當前參數。

### 使用範例

只解釋流程：

> 先解釋為什麼測試一個候選仍可能執行多次，以及目前最佳紀錄的來源。不要啟動最佳化。

確定要執行後：

> 平台沒有其他工作時，啟動一次最佳化操作，最多一個候選，warp 10、timeout 180 秒。請先檢查整體狀態、Guard、Autopilot 與資源鎖。

有限無人值守：

> 授權執行一個 Autopilot 循環，先確認沒有其他工作；請回報循環進度與最佳結果變化。

目前 Skill 的候選預算與 `max_cycles` 均為 1–10 的整數。既有 Autopilot 流程每輪一候選、warp 10、timeout 180 秒、冷卻 60 秒，連續失敗兩次停止。停止可能等待當前候選或確認運行結束，須再次查狀態。

開始前應確認整體 idle、控制器不活躍、Optimizer／Experiment／Batch 鎖均未被持有，且 Fleet、其他實驗與 Autopilot 沒有執行。自訂任務是否已綁定最佳化由後端判斷；目前不支援多船最佳化。

## 日誌匯入與統計分析

本平台有兩條既有流程，資料來源、篩選欄位與定義不同。

| 流程 | 適合用途 | 入口與前提 |
| --- | --- | --- |
| Dashboard 資料集 | 查已匯入的紀錄組、船舶、航跡、品質與模式事件 | 匯入面板、Dataset Manager、Log Query、Action Router |
| 外部 USV 日期區間 | 依日期及船名查詢歷史資料 | 另行部署的 `~/usv-log-analysis/usvctl.py` 與其資料來源 |

### Dashboard 資料集

1. 在控制面板匯入日誌檔案或資料夾。來源在瀏覽器電腦時用上傳；已在 Dashboard 主機時用主機來源選取。
2. 等匯入與分析工作完成，確認資料集 ID、工作狀態與品質資訊。
3. 在面板或聊天室查詢已登錄結果。查詢本身不應默默重新分析大型資料。
4. 最新模擬結果要依現有面板流程加入分析，不能假定所有新 run 都已自動建成資料集。

> 列出可查詢的日誌資料集，這次只讀取既有結果，不重新分析。

> 使用剛才列出的資料集 ID，查指定船舶與紀錄組的航跡、觀測時間、模式區間及品質警示。

常用 `action` 為 `get_log_datasets`、`get_log_summary`、`get_log_quality`、`get_log_contacts`。先列出真實資料集，再使用其 ID；不要沿用其他主機範例中的資料集名稱。

摘要與品質查詢可依 `dataset`、`community`、`recording_group` 篩選；`contact` 只用於模式事件查詢。查詢 `limit` 為 1–100，須保留 `returned_rows` 與 `truncated`。這組介面不接受日期 `start/end`。

### 外部日期區間流程

需要另外安裝並配置分析器；下載本 repo 不會取得研究主機上的歷史原始資料。以下為已配置環境的格式範例：

```bash
python3 "$HOME/usv-log-analysis/usvctl.py" query \
  --start 2026-04-01 --end 2026-04-30 \
  --vessel js2 --scope deployed_nonmanual
```

查原工作進度時，換入 query 真正回傳的 ID：

```bash
python3 "$HOME/usv-log-analysis/usvctl.py" status --job <ACTUAL_JOB_ID>
```

日期採 `Asia/Taipei`，包含首尾日期；要求全船時省略 `--vessel`。`scope` 依該控制器定義影響範圍統計，不能推定所有距離欄位也同步篩選。取得 job_id 後沿用同一工作查詢，不因想知道進度而重新提交。

### 統計解讀

| 欄位或概念 | 解讀與限制 |
| --- | --- |
| `raw_gap_limited_track_km` | 不跨越超過設定缺口的取樣座標折線，尚非已確認真實航程 |
| `activity_observed_minutes` | 指定旗標期間的觀測時間，不直接等於有效作業時間 |
| `activity_bbox_rectangle_km2` | 座標外接矩形，並非實際掃描面積 |
| `distance_km` | 外部流程跨控制狀態的觀測距離，不自動等於自主航行距離 |
| `deployed_nonmanual_distance_km` | 已確認部署且非手動時段的觀測距離 |
| `deployed_nonmanual_h` | 上述條件內有位置資料覆蓋的時間 |
| `position_coverage_h` | 位置資料覆蓋的小時數，不是百分比，也不能直接稱為在海上時間 |
| 模式事件／合併區間 | 日誌中的模式進出與區間統計，不等於唯一 encounter 或實際避碰次數 |
| `null`／`NR` | 無可確認值，不可改成 0 |
| 船時 | 各船時間加總，不等於整隊任務的時鐘時間或活動時間聯集 |

回報時保留資料缺口、品質旗標、篩選條件、截斷情況、job_id 與來源。品質檢查通過不等於定位或真實航程已獲證實；實船／模擬分類、船名別名、實際避碰與唯一遭遇統計須依來源證據判定。

## 執行保護與資料追溯

### 控制邊界

- Agent 使用已定義的 Chat Tool、Action Router 或 `moos-lab`，不直接另開 pAntler／MOOSDB，也不手改政策、PID、鎖或結果。
- 服務檢查現有控制器、任務、資源鎖與程序；不相容工作不得重疊執行。
- 多船 worker 持有 Optimizer／Experiment／Batch 的相關鎖至清理完成。
- 程序清理限定本輪執行目錄並核對程序身分，不採全系統 `pkill`。
- 一般停止、受保護復原與緊急中止是不同動作；不能把「查一下」解讀為修改或啟動授權。
- `recover` 需要 `safe_to_recover=true` 及使用者要求；緊急中止另需明確指示與既有確認欄位。
- 一般提問卡片不是執行審批的替代品；未回答、略過或過期不表示同意。

### 請求與工作識別

| 識別碼 | 用途 |
| --- | --- |
| `request_id` | 一個邏輯操作的識別與回執重放；同一修改操作重試保持 ID 與內容一致 |
| `job_id` | 後端實際背景工作，供查詢與停止；不可用 request_id 代替 |
| `fleet_dir` | 已建立任務版本，不是工作 ID |
| 聊天本輪 ID | 關聯本輪模型輸入、工具結果與模組載入紀錄 |

新的修改操作使用新的 request_id。同一 ID 改內容會被拒絕；回應不明時先查原工作，不要改 ID 重新啟動。新的狀態查詢應重新讀後端，不能使用舊回執冒充最新狀態。

### 主要證據位置

| 位置 | 證據 |
| --- | --- |
| `missions/generated_fleets/<fleet_id>_<內容雜湊>/` | 現行 Fleet Catalog 建立的不可變版本；相同設定與模板可重用 |
| `runs/fleet_<job_id>/fleet_result.json` | 本輪執行結果、逐船完成與日誌資訊 |
| `runs/fleet_<job_id>/` | 執行快照、worker、啟動與完成監測日誌、船舶／岸端 ALOG |
| `dashboard/logs/fleet_service.json` | 最近一輪 Fleet 服務狀態 |
| `dashboard/logs/requests/`、`action_audit.jsonl` | Action 請求回執與稽核 |
| `dashboard/logs/chat_tools/` | Chat Tool 的請求指紋與回執 |
| `dashboard/logs/chat_turns/<本輪ID>/` | 本輪工具結果 |
| `dashboard/logs/chat/<本輪ID>.moos.json` | 提供給模型的狀態快照 |
| `dashboard/logs/chat/<本輪ID>.log` | 原始 CLI 診斷 |
| `dashboard/logs/skill_usage/` | Skills 指引讀取紀錄 |
| `dashboard/logs/chat_questions/` | 提問與答案送達狀態 |
| `registry/best.json` | 歷史確認最佳結果 |

較早獨立 Fleet Builder 產物可能使用時間戳目錄，應沿用工具實際回傳的路徑，不能自行拼接。版本目錄保存計畫，run 目錄保存某次執行，修改航線應建立新版本，保留原執行證據。

## Skills 部署與版本維護

### 已部署環境：驗證

若 repo 已具備對應安裝器與部署狀態：

```bash
python3 tools/skill_split_v1/install_moos_skills_v1.py \
  verify --lab-root "$HOME/openclaw-moos-lab"
```

| 結果 | 意義 |
| --- | --- |
| `staged_verified` | 只有暫存內容驗證成功，尚未更動已載入 Skills |
| `verified` | 已啟用版本、來源與部署副本及 OpenClaw 可見性通過檢查 |
| `runtime_tested=false` | 驗證器本身不執行端到端任務，不代表所有運行測試都失敗 |
| `restart_dashboard_required=true` | 此驗證器固定提示需要重新載入；不能僅憑此欄判斷是否已重啟 |

### 相符舊環境：升級流程

只有已具備相符後端、已知舊 Skills 與對應安裝器的環境，才依序使用：

```bash
python3 tools/skill_split_v1/install_moos_skills_v1.py stage --lab-root "$HOME/openclaw-moos-lab"
python3 tools/skill_split_v1/install_moos_skills_v1.py activate --lab-root "$HOME/openclaw-moos-lab"
python3 tools/skill_split_v1/install_moos_skills_v1.py verify --lab-root "$HOME/openclaw-moos-lab"
```

每一步都要確認 `ok=true` 才繼續。已啟用且驗證成功時無須重做 stage／activate。

安裝器會比對來源指紋、備份既有檔案、部署五個新 Skills 並封存已知舊 `moos-ivp-runner` 與 `usv-analysis`，不會清空所有 Skills 或修改 OpenClaw 全域執行權限。同名衝突、來源已修改或路徑不符時會拒絕覆蓋。

部署後重新啟動 Dashboard、查聊天 health，再建立新對話。若需復原，先確認沒有進行中的工作與後續修改，再使用相同工具的 `rollback`；復原保護失敗時不要強制覆蓋。更新 Skills 來源後，也須維持部署副本一致，不能只改一份。

### 模組驗收建議

| 模組 | 先做的驗收 |
| --- | --- |
| Assistant／Runtime | 唯讀查整體、Fleet、單船、Autopilot、Viewer 與鎖；回報來源與觀測時間 |
| Planner | 預覽多船任務，核對幾何、速度與返航點，確認未建立或啟動 |
| Log Analysis | 列出既有資料集，不重新處理資料 |
| Optimization | 解釋候選與確認運行，查歷史最佳，不啟動 |
| 提問與回覆傳輸 | 在唯讀情境顯示一般問題，回答後接回同一對話，不重送任務 |
| Runtime 執行 | 明確授權後測啟動、查詢、停止、完成、日誌與清理 |

## 故障排查

| 現象 | 檢查與處理 |
| --- | --- |
| `openclaw_available=false`／`available=false` | 檢查啟動 Dashboard 的環境能否找到 OpenClaw，以及 Agent、Gateway 與模型是否可用 |
| 終端機找到 MOOS，聊天工具卻找不到 | 查 `runtime_environment` 與 `config/runtime_environment.json`；子程序 PATH 不一定等於互動終端機 |
| `missing_core` 非空 | 安裝或配置實際缺少的程式；不要以改名或手動原始程序繞過檢查 |
| health 沒有 `skills_revision` | 核對部署版本、確認 Dashboard 已重新載入，並查正確的 `/api/chat` health |
| Skill 顯示不可見或副本不一致 | 檢查實際 OpenClaw workspace、同名衝突、允許清單與來源／部署副本；保留驗證錯誤 |
| 預覽成功但沒有船 | 預覽不啟動；需另有明確執行要求與啟動回執 |
| 多船只看到一艘 | 先查 Fleet 逐船狀態與回報，再檢查 Viewer 視野；目前沒有聊天自動調鏡頭工具 |
| Viewer 有畫面但任務已結束 | 可能保留最後軌跡；以 Fleet／Experiment 狀態判斷 |
| `starting` 持續未結束 | 查原 job、worker、MOOSDB 就緒及岸端回報日誌，不重送啟動 |
| 回覆錯誤但已有工具回執 | 分別檢查本輪工具結果與 Chat Bridge 日誌；文字傳輸失敗不代表工具未執行 |
| 提問卡片未出現 | 查 Question Bridge 版本、Gateway API 與原對話綁定；未看到答案不可推定為授權 |
| 埠被占用或資源鎖持有 | 查現有工作與 Guard；不要刪鎖或全系統 kill，讓原工作正常結束或走受控停止 |
| `interrupted`／worker 意外退出 | 查原 job 與 Guard，透過受控停止清理本輪，再依條件決定是否復原 |
| 分析有 job_id 但無結果 | 沿用該 job_id 查狀態；提交成功不是分析完成 |
| 日期或船名查不到 | 確認選對分析流程、來源、時區、資料集與船名；空值不可自行補成零 |

回報問題時請附操作時間、版本欄位、request_id／job_id、相關回執與必要日誌。公開分享前移除憑證、個人路徑及敏感原始資料。

## 驗證狀態與已知限制

### 如何閱讀驗證證據

| 驗證層級 | 能證明的事 | 無法單獨證明的事 |
| --- | --- | --- |
| 靜態與部署驗證 | 文件、指紋、語法、部署一致性及 OpenClaw 可見性 | 真實對話選模組與模擬成功 |
| 隔離控制流程測試 | 模擬執行檔下的狀態、鎖、回執、停止及清理流程 | 真實 MOOS 動力學或實際通訊 |
| HTTP 健康檢查 | 後端回報的整合版本與執行檔查找結果 | 每個 Skill、提問及任務流程都可用 |
| 真實 Agent 對話 | 該模型、該次需求的模組選擇與工具操作 | 未測需求的整體成功率 |
| 原生 MOOS 執行 | 該次任務的逐船完成、通訊、日誌與清理 | 更大規模、所有航線或實船部署能力 |

截至本文件整理時，研究主機已提供五 Skills `verified`、Dashboard 重啟，以及含 `moos_skills_v1`、五模組、Reply／Question Bridge 的健康回執。四船 `triangle_four` 已有預覽成功回執；此回執未建立任務，也未啟動該次四船模擬。此前三船原生執行結果曾記錄逐船完成與清理；它不能替代五模組更新後的完整驗收。

### 尚未涵蓋的能力

- 船間自動避碰、協同規劃及多船最佳化。
- 聊天自動控制 Viewer 相機與任意 MOOS behavior 的完整配置。
- 所有自訂任務均可直接最佳化的保證。
- 所有新模擬自動進入分析資料集，或任意檔案格式自動分析。
- 兩條日誌流程的資料與篩選條件完全互通。
- 僅憑模式紀錄確認實際避碰、唯一 encounter、真實航程或在海上時間。
- 64 艘原生航行、跨平台一鍵安裝或實船安全驗證。
- 背景工作完成後的自動主動通知。

部署健康檢查通過後，仍應以實際 Agent 對話與原生 MOOS 執行，逐項驗證所需功能。

## 參考入口

- OpenClaw：<https://docs.openclaw.ai/>
- MOOS-IvP：<https://oceanai.mit.edu/moos-ivp/>
- 本 repo 的模組化說明：`docs/skills_modularization_v1.md`
- 各模組工具格式：`openclaw-skill/<skill>/references/`

OpenClaw、MOOS-IvP、模型服務與 Viewer 工具的授權依各自專案條款；本 repo 的授權以隨附 `LICENSE` 為準，如未提供，請向維護者確認。
