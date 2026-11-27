# MOOS 多船設定產生器 v1

本階段只產生設定檔，不啟動、停止任何程序，不修改 Dashboard 或既有單船模板。

## 在實驗主機執行

將 ZIP 下載到實驗主機的 `~/Downloads/`，執行：

```bash
cd ~/openclaw-moos-lab
unzip -n "$HOME/Downloads/moos_fleet_builder_v1.zip" -d .
python3 -m py_compile tools/fleet_builder_v1/build_fleet.py
python3 tools/fleet_builder_v1/build_fleet.py --lab-root . --config tools/fleet_builder_v1/triangle_3.json
```

成功輸出包含 `status: generated_only`、`boat_count: 3`、`processes_started: false`，及產物路徑。
每次建立獨立時間戳目錄，不覆蓋之前產物。

## 產物

`missions/generated_fleets/<fleet_id>_<timestamp>/` 包含：

- `fleet.json`：本次設定副本。
- `manifest.json`：檔案索引、來源模板雜湊與功能界線。
- `shoreside/shoreside.moos`：岸端 MOOSDB / pShare / logger。內含 Viewer 設定，但 ANTLER 不啟動 Viewer。
- `<boat>/vehicle.moos`、`<boat>/vehicle.bhv`：各船獨立設定及航線。

每船設定沿用使用者現有 `alpha.moos` 的模擬器、PID、Helm domain、NodeReporter 與 logger 設定。
行為檔為兩階段 waypoint：航線一圈 → 指定返航點 → `MISSION=complete`。
`repeat=0` 表示初始一圈、額外重複零次；本版本每次啟動任務只執行一次。

## 範例

三船起點分別為 `(0,-20)`、`(200,-20)`、`(400,-20)`，各自執行平移後的同型三角形。
各船巡航 1.2 m/s、返航 2 m/s，整體 warp=3。
岸端 TCP 9100 / pShare UDP 9200；各船 TCP 9111–9113 / UDP 9211–9213。
這些是規劃中的連接埠；產生成功不代表目前連接埠可用，啟動前另行檢查。

## 通訊定義

- 每船 `NODE_REPORT_LOCAL` 傳到岸端 `NODE_REPORT`，供集中顯示。
- 航點圖形及 APPCAST 傳到岸端。
- 每船 `MISSION` 傳到岸端 `MISSION_<船名大寫>`，避免互相覆蓋。
- 岸端 `DEPLOY_ALL` / `RETURN_ALL` / `MOOS_MANUAL_OVERRIDE_ALL` 各自轉送到所有船。
- 岸端也可用 `<變數>_<船名大寫>` 指定一船。
- 岸端與各船使用相同座標原點及 time warp。

## 擴充船數

另存 JSON，於 `boats` 清單加入船舶；每船必須有唯一名稱與連接埠，並提供起點、航向、航線、返航點與速度。
產生器未將船數限制為 2 或 3。可實際執行的規模仍受主機資源、通訊及 Viewer 效能限制。
本版本驗證條件：名稱為小寫英文字母開頭、英數底線且最多 24 字元；座標在 ±50 km、速度 0.1–4 m/s、warp 1–20。
這些是第一版測試範圍，並非 MOOS-IvP 的所有功能或硬體極限。

## 尚未完成

1. 程序啟停與現有鎖定/復原機制整合。
2. 既有 Viewer 服務切換至岸端設定。
3. Dashboard、聊天室及實驗結果分析的多船接線。
4. 船間接觸目標資訊交換與避碰行為。

因此不要直接用 pAntler 啟動產物；先完成上述啟停整合。
`generated_only` 不代表三船已完成航行、已能避碰或已通過 MOOS 執行驗證。

## 官方設定依據

- MIT 多船課程（pShare 路由）：https://oceanai.mit.edu/2.680/pmwiki/pmwiki.php?n=Lab.ClassMultivAutonomyPreLab
- Waypoint 行為與 repeat / perpetual：https://oceanai.mit.edu/ivpman/pmwiki/pmwiki.php?n=BHV.Waypoint

使用 Python 標準函式庫，不需安裝新套件。其測試只驗證產物與輸入檢查，沒有在實驗主機啟動 MOOS。
