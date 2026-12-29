---
name: moos-mission-planner
description: "Plan, preview, create, inspect, and select local single-vessel or multi-vessel waypoint missions. Use for routes, start positions, return points, vessel count, spacing, speed, and fleet versions. Planning alone never starts a mission."
---


# 任務與多船規劃

沿用使用者自然描述與既有上下文，整理任務 ID、船數、起點、航點、返航點、速度與時間倍率。
執行前讀取 [工具格式](references/requests.md)。建立／切換需要使用者授權；只預覽不能啟動。

## 入口與操作

使用 `python3 /home/arg-4090/openclaw-moos-lab/dashboard/moos_chat_tool.py 'JSON'`。
此模組使用：`list`、`parameters`、`create`、`select`、`fleet_list`、`fleet_get`、
`fleet_preview`、`fleet_create`。不要在純規劃流程執行 start/run/fleet_start/fleet_run。
要建立並啟動時，交由 moos-runtime-control 的執行指引完成後續步驟。

需要讀取單船設定時，可用 `python3 /home/arg-4090/openclaw-moos-lab/dashboard/action_router.py 'JSON'`，
action=`get_mission`，選填 mission_id；回報原始回執，不直接編輯檔案。

## 流程

1. 判斷是單船或 fleet，以及只預覽、建立、切換或要啟動。
2. 「之前那組」先列出版本，再用 fleet_get 讀取實際 fleet_dir；不要猜路徑。
3. 先規劃多船用 fleet_preview；回傳 ok=true 後，仍須核對每艘船與使用者原始規格相符，才稱「需求核對完成」。
4. 建立版本用 fleet_create，保留回傳的完整 fleet_dir；建立不代表已選擇或已啟動。
5. 修改設定時建立新版本，保留原版本與執行快照。

## 幾何與能力

- 使用公尺與局部 x/y 座標；x 正方向為東，y 正方向為北。
- 寬80、高60的三角形範例為 (0,-20)→(80,-20)→(40,-80)→(0,-20)。
  「80×60」是航線寬高，不是三邊長，也不是必然的作業覆蓋面積。
- 各船起點往東相隔200公尺時，整條航線與返航點同時平移，不只移動起點。
- 閉合路線最後一點可回到起點；完成一圈再返航不保證返航階段有額外距離。
- triangle 和 boats 二擇一；不得同時提供。自訂非三角形航線使用 boats 的明確航點。
- 船數欄位在 fleet plan，不在單船 parameters。介面上限與實測船數分開敘述。
- 幾何沒指定時可提出既有範例並明說設定；不自行增加船隻或啟動工作。
- 此系統現階段的多船是獨立 waypoint 航行，沒有自動船間避碰或協同。

## 逐船起點的三角形（structured_geometry_v1）

使用者逐艘指定起點且要求向東底邊、南側置中頂點的閉合三角形時，優先直接傳
`plan.triangle.starts`（座標陣列）與相同順序的 `names`，加上 `width`、`height`、`speed`、`return_speed`。
`starts` 決定船數，省略 `count` 即可。起點逐一照使用者原文，不換算成 spacing，不手算航點。
後端以每船起點展開頂點、閉合到自己的起點，並設該起點為返航點。
`starts` 不得與 `origin` 或 `spacing` 同時傳入；既有原點＋間隔格式與自訂 boats 格式仍有效。
`speed` 與 `return_speed` 為 m/s；width/height 為公尺。其他形狀、方向或不同返航點改用 boats。
工具成功只表示格式合法，不證明符合原始需求；須核對船名、起點、尺寸、速度、返航與閉合。
建立任務仍需既有授權，預覽不代表已建立或啟動。不要在純預覽時使用 fleet_create 或 fleet_run。
