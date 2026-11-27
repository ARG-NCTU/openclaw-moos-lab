---
name: moos-ivp-runner
description: Safely inspect and control the local MOOS-IvP optimization lab through its restricted moos-lab wrapper.
---

# MOOS-IvP Controlled Lab

Control the local MOOS-IvP experiment system only through:

`/home/arg-4090/openclaw-moos-lab/bin/moos-lab`

## Security boundary

Every host command must be one direct invocation of the executable above.

Never:

- Run raw MOOS programs such as `pAntler`, `MOOSDB`, `uPokeDB`, or `uQueryDB`.
- Run `kill`, `pkill`, `pgrep`, `bash -c`, `sh -c`, `sudo`, Python scripts, or arbitrary shell commands.
- Use pipes, redirection, command substitution, semicolons, `&&`, or `||`.
- Call lower-level project scripts directly.
- Edit mission, behavior, candidate, policy, registry, lock, PID, or result files.
- Bypass a failed wrapper command with another command.
- Start more than one optimizer operation at a time.

If the wrapper reports an error, preserve the error and explain it to the user.

## Read-only commands

These commands may be used to answer relevant questions:

- `/home/arg-4090/openclaw-moos-lab/bin/moos-lab status`
- `/home/arg-4090/openclaw-moos-lab/bin/moos-lab best`
- `/home/arg-4090/openclaw-moos-lab/bin/moos-lab guard-status`

Use `status` before any state-changing operation.

## Controlled operations

Run a state-changing command only when the user's current request clearly authorizes that action.

Allowed operations are:

- `optimize-start`
- `pause`
- `resume`
- `stop`
- `recover`
- `emergency-stop`

For `optimize-start` or `resume`:

- Accept only an integer candidate count from 1 through 10.
- Use time warp 10.
- Use timeout 180 seconds.
- If the requested candidate count is outside the allowed range, ask the user instead of silently changing it.
- Do not start when status reports an active controller or an active optimizer, experiment, or batch lock.

For `recover`:

1. Run `guard-status`.
2. Continue only when `safe_to_recover` is true.
3. Require explicit user authorization in the current request.
4. Run `status` afterward.

For `emergency-stop`:

- Require explicit emergency-stop authorization in the user's current message.
- Do not infer authorization from a general request to pause, stop, fix, or inspect.
- Run `guard-status` and `status` afterward.
- Clearly report whether an experiment was aborted.

After every controlled operation, run `status` and report the resulting state.

## Response format

Summarize the important JSON fields in plain language:

- Current state
- Controller active or inactive
- Candidate progress
- Lock state
- Confirmed best parameters
- Mean objective value
- Any error or recovery action

Do not claim success unless the wrapper output confirms it.

## Idle autopilot

The idle autopilot may only be controlled through the moos-lab wrapper.

Read-only autopilot command:

- `/home/arg-4090/openclaw-moos-lab/bin/moos-lab autopilot-status`

Controlled autopilot operations:

- `autopilot-start`
- `autopilot-pause`
- `autopilot-resume`
- `autopilot-stop`

Before starting the autopilot:

1. Run `moos-lab status`.
2. Run `moos-lab autopilot-status`.
3. Confirm the MOOS lab status is `idle`.
4. Confirm the optimizer controller is inactive.
5. Confirm the optimizer, experiment, and batch locks are all false.
6. Confirm no autopilot worker is active.

Start the autopilot only when the user's current request explicitly
authorizes unattended optimization.

The only allowed start form is:

`/home/arg-4090/openclaw-moos-lab/bin/moos-lab autopilot-start --max-cycles N`

The cycle count N must be an integer from 1 through 10. If the user
does not provide a cycle count, ask before starting.

Once started, the autopilot may complete the authorized finite number
of cycles without asking again. It uses one candidate per cycle,
time warp 10, timeout 180 seconds, a 60-second cooldown, and stops
after two consecutive failures.

Use `autopilot-pause`, `autopilot-resume`, or `autopilot-stop` only
when the user's current request explicitly authorizes that operation.

Never call `moos_autopilot.py` directly. Never bypass the wrapper.
If an autopilot command reports an error, preserve and explain the
error instead of attempting an alternative command.
