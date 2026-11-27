#!/usr/bin/env python3

import datetime as dt
import hashlib
import json
import sys
from pathlib import Path


LAB_ROOT = Path.home() / "openclaw-moos-lab"

POLICY_PATH = (
    LAB_ROOT / "config" / "parameter_policy.json"
)

OPTIMIZER_CONFIG_PATH = (
    LAB_ROOT / "config" / "optimizer_config.json"
)

BEST_PATH = (
    LAB_ROOT / "registry" / "best.json"
)

HISTORY_PATH = (
    LAB_ROOT / "registry" / "history.json"
)

AUTO_CANDIDATES_DIR = (
    LAB_ROOT / "config" / "candidates" / "auto"
)

NEXT_CANDIDATE_PATH = (
    LAB_ROOT / "config" / "candidates"
    / "next_candidate.json"
)

GENERATOR_STATE_PATH = (
    LAB_ROOT / "optimizer" / "generator_state.json"
)


def now():
    return dt.datetime.now().astimezone().isoformat(
        timespec="seconds"
    )


def load_json(path, description):
    try:
        value = json.loads(
            path.read_text(encoding="utf-8")
        )
    except FileNotFoundError:
        raise ValueError(
            f"找不到{description}：{path}"
        )
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"{description} JSON 格式錯誤："
            f"第 {exc.lineno} 行"
        )

    if not isinstance(value, dict):
        raise ValueError(
            f"{description}最上層必須是物件"
        )

    return value


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")

    temporary.write_text(
        json.dumps(
            value,
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    temporary.replace(path)


def signature(parameters):
    canonical = json.dumps(
        parameters,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )

    return hashlib.sha256(
        canonical.encode("utf-8")
    ).hexdigest()[:12]


def rounded(value):
    return float(f"{value:.10f}")


def main():
    policy = load_json(
        POLICY_PATH,
        "參數白名單",
    )

    optimizer_config = load_json(
        OPTIMIZER_CONFIG_PATH,
        "最佳化設定",
    )

    best_document = load_json(
        BEST_PATH,
        "最佳參數紀錄",
    )

    history_document = load_json(
        HISTORY_PATH,
        "實驗歷史",
    )

    policy_parameters = policy.get("parameters")

    if not isinstance(policy_parameters, dict):
        raise ValueError(
            "parameter_policy.json 缺少 parameters"
        )

    incumbent = best_document.get("candidate")

    if not isinstance(incumbent, dict):
        raise ValueError(
            "best.json 尚未包含可用的最佳參數"
        )

    incumbent_parameters = incumbent.get(
        "parameters"
    )

    if not isinstance(incumbent_parameters, dict):
        raise ValueError(
            "最佳參數紀錄缺少 parameters"
        )

    active_parameters = optimizer_config.get(
        "active_parameters"
    )

    steps = optimizer_config.get("steps")
    direction_order = optimizer_config.get(
        "direction_order",
        ["increase", "decrease"],
    )

    if not isinstance(active_parameters, list):
        raise ValueError(
            "optimizer_config 缺少 active_parameters"
        )

    if not isinstance(steps, dict):
        raise ValueError(
            "optimizer_config 缺少 steps"
        )

    base_parameters = {}

    for name, specification in policy_parameters.items():
        if not isinstance(specification, dict):
            raise ValueError(
                f"參數規格無效：{name}"
            )

        value = incumbent_parameters.get(
            name,
            specification.get("default"),
        )

        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
        ):
            raise ValueError(
                f"最佳參數中的 {name} 不是數字"
            )

        base_parameters[name] = float(value)

    tested_signatures = set()

    history_runs = history_document.get(
        "runs",
        [],
    )

    if isinstance(history_runs, list):
        for run in history_runs:
            if not isinstance(run, dict):
                continue

            tested_signature = run.get(
                "parameter_signature"
            )

            if isinstance(tested_signature, str):
                tested_signatures.add(
                    tested_signature
                )

    selected = None

    for parameter_name in active_parameters:
        if parameter_name not in policy_parameters:
            raise ValueError(
                f"最佳化參數不在白名單："
                f"{parameter_name}"
            )

        step = steps.get(parameter_name)

        if (
            isinstance(step, bool)
            or not isinstance(step, (int, float))
            or step <= 0
        ):
            raise ValueError(
                f"{parameter_name} 的 step 無效"
            )

        specification = policy_parameters[
            parameter_name
        ]

        minimum = float(
            specification["minimum"]
        )
        maximum = float(
            specification["maximum"]
        )

        for direction_name in direction_order:
            if direction_name == "increase":
                direction = 1
            elif direction_name == "decrease":
                direction = -1
            else:
                raise ValueError(
                    f"未知的搜尋方向："
                    f"{direction_name}"
                )

            candidate_parameters = dict(
                base_parameters
            )

            new_value = rounded(
                candidate_parameters[
                    parameter_name
                ]
                + direction * float(step)
            )

            if new_value < minimum:
                continue

            if new_value > maximum:
                continue

            candidate_parameters[
                parameter_name
            ] = new_value

            if (
                candidate_parameters[
                    "survey_slip_radius"
                ]
                < candidate_parameters[
                    "survey_capture_radius"
                ]
            ):
                continue

            candidate_signature = signature(
                candidate_parameters
            )

            if (
                candidate_signature
                in tested_signatures
            ):
                continue

            selected = {
                "parameter_name": parameter_name,
                "direction": direction_name,
                "step": float(step),
                "signature": candidate_signature,
                "parameters": candidate_parameters,
            }

            break

        if selected is not None:
            break

    generated_at = now()

    if selected is None:
        state = {
            "schema_version": 1,
            "status": "search_space_exhausted",
            "generated_at": generated_at,
            "parent_signature": incumbent.get(
                "parameter_signature"
            ),
            "candidate_file": None,
        }

        write_json(
            GENERATOR_STATE_PATH,
            state,
        )

        print(
            json.dumps(
                state,
                ensure_ascii=False,
                indent=2,
            )
        )

        return 1

    timestamp = dt.datetime.now().strftime(
        "%Y%m%d_%H%M%S_%f"
    )

    short_direction = (
        "inc"
        if selected["direction"] == "increase"
        else "dec"
    )

    candidate_name = (
        f"auto_{timestamp}_"
        f"{selected['parameter_name']}_"
        f"{short_direction}"
    )

    candidate_document = {
        "schema_version": 1,
        "name": candidate_name,
        "generated_at": generated_at,
        "generator": "coordinate_search_v1",
        "parent_signature": incumbent.get(
            "parameter_signature"
        ),
        "changed_parameter": (
            selected["parameter_name"]
        ),
        "direction": selected["direction"],
        "step": selected["step"],
        "parameter_signature": (
            selected["signature"]
        ),
        "parameters": selected["parameters"],
    }

    candidate_path = (
        AUTO_CANDIDATES_DIR
        / f"{candidate_name}.json"
    )

    write_json(
        candidate_path,
        candidate_document,
    )

    write_json(
        NEXT_CANDIDATE_PATH,
        candidate_document,
    )

    state = {
        "schema_version": 1,
        "status": "candidate_generated",
        "generated_at": generated_at,
        "candidate_name": candidate_name,
        "candidate_file": str(candidate_path),
        "next_candidate_file": str(
            NEXT_CANDIDATE_PATH
        ),
        "parent_signature": incumbent.get(
            "parameter_signature"
        ),
        "candidate_signature": (
            selected["signature"]
        ),
        "changed_parameter": (
            selected["parameter_name"]
        ),
        "direction": selected["direction"],
        "old_value": base_parameters[
            selected["parameter_name"]
        ],
        "new_value": selected["parameters"][
            selected["parameter_name"]
        ],
    }

    write_json(
        GENERATOR_STATE_PATH,
        state,
    )

    print(
        json.dumps(
            state,
            ensure_ascii=False,
            indent=2,
        )
    )

    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ValueError as exc:
        print(
            f"ERROR: {exc}",
            file=sys.stderr,
        )
        raise SystemExit(2)

