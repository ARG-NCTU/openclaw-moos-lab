# 最佳化控制格式

優先使用既有 Action Router：

```bash
python3 /home/arg-4090/openclaw-moos-lab/dashboard/action_router.py 'JSON'
```

```json
{"action":"optimizer_start","request_id":"__TURN_ID__-opt","max_candidates":1,"warp":10,"timeout":180}
```

暫停／停止 action：optimizer_pause、optimizer_stop。繼續 optimizer_resume 時提供相同候選預算、warp與timeout。
上述範例是格式，不是啟動授權。

```json
{"action":"autopilot_start","request_id":"__TURN_ID__-auto","max_cycles":1}
```

Autopilot action：autopilot_status、autopilot_pause、autopilot_resume、autopilot_stop。
查最佳結果使用 get_best；查整體使用 get_status；程序檢查使用 get_guard_status。

如在已配置的原生 wrapper 流程中，可直接使用 `/home/arg-4090/openclaw-moos-lab/bin/moos-lab`：

- status、best、guard-status、autopilot-status
- optimize-start --max-candidates N --warp 10 --timeout 180
- pause、stop、resume --max-candidates N --warp 10 --timeout 180
- autopilot-start --max-cycles N、autopilot-pause、autopilot-resume、autopilot-stop

每次只能用一個入口提交同一操作；不能在 Action Router 回應不明時再呼叫 wrapper 重試。
不得管線、串接任意 shell、直接刪控制旗標或調用低層程式。
