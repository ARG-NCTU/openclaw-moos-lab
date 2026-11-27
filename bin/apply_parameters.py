#!/usr/bin/env python3

import argparse
import json
import re
import sys
from pathlib import Path


LAB_ROOT = Path.home() / "openclaw-moos-lab"

DEFAULT_POLICY = (
    LAB_ROOT / "config" / "parameter_policy.json"
)

PARAMETER_MAPPING = {
    "survey_speed_alt": ("waypt_survey", "speed_alt"),
    "survey_lead": ("waypt_survey", "lead"),
    "survey_lead_damper": ("waypt_survey", "lead_damper"),
    "survey_capture_radius": ("waypt_survey", "capture_radius"),
    "survey_slip_radius": ("waypt_survey", "slip_radius"),
    "return_speed": ("waypt_return", "speed"),
}

BEHAVIOR_BLOCK_PATTERN = re.compile(
    r"(?ms)"
    r"^[ \t]*Behavior\s*=\s*[^\n{]+\s*\{\s*\n"
    r".*?"
    r"^[ \t]*\}[ \t]*(?:\n|$)"
)


def load_json(path):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ValueError(f"找不到檔案：{path}")
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"JSON 格式錯誤：{path}，第 {exc.lineno} 行"
        )

    if not isinstance(value, dict):
        raise ValueError(f"JSON 最上層必須是物件：{path}")

    return value


def validate_parameters(policy, candidate):
    policy_parameters = policy.get("parameters")
    candidate_parameters = candidate.get("parameters")

    if not isinstance(policy_parameters, dict):
        raise ValueError("parameter_policy.json 缺少 parameters")

    if not isinstance(candidate_parameters, dict):
        raise ValueError("candidate JSON 缺少 parameters")

    unknown = sorted(
        set(candidate_parameters) - set(policy_parameters)
    )

    if unknown:
        raise ValueError(
            "包含不允許的參數：" + ", ".join(unknown)
        )

    unmapped = sorted(
        set(policy_parameters) - set(PARAMETER_MAPPING)
    )

    if unmapped:
        raise ValueError(
            "白名單中存在尚未支援的參數："
            + ", ".join(unmapped)
        )

    effective = {}

    for name, specification in policy_parameters.items():
        if name in candidate_parameters:
            value = candidate_parameters[name]
        else:
            value = specification.get("default")

        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
        ):
            raise ValueError(f"{name} 必須是數字")

        value = float(value)

        minimum = float(specification["minimum"])
        maximum = float(specification["maximum"])

        if value < minimum or value > maximum:
            raise ValueError(
                f"{name}={value} 超出允許範圍 "
                f"[{minimum}, {maximum}]"
            )

        effective[name] = value

    if (
        effective["survey_slip_radius"]
        < effective["survey_capture_radius"]
    ):
        raise ValueError(
            "survey_slip_radius 不可小於 "
            "survey_capture_radius"
        )

    return effective


def replace_behavior_parameter(
    text,
    behavior_name,
    parameter_name,
    value,
):
    selected_block = None

    for block_match in BEHAVIOR_BLOCK_PATTERN.finditer(text):
        block = block_match.group(0)

        name_pattern = re.compile(
            rf"(?m)^[ \t]*name[ \t]*=[ \t]*"
            rf"{re.escape(behavior_name)}[ \t]*"
            rf"(?:\/\/.*)?$"
        )

        if name_pattern.search(block):
            if selected_block is not None:
                raise ValueError(
                    f"找到多個 behavior：{behavior_name}"
                )

            selected_block = block_match

    if selected_block is None:
        raise ValueError(
            f"找不到 behavior：{behavior_name}"
        )

    block = selected_block.group(0)

    parameter_pattern = re.compile(
        rf"(?m)^([ \t]*)"
        rf"{re.escape(parameter_name)}"
        rf"[ \t]*=[^\n]*(\n?)"
    )

    replacement_value = str(float(value))

    def replace_line(match):
        indentation = match.group(1)
        newline = match.group(2)

        return (
            f"{indentation}{parameter_name} = "
            f"{replacement_value}{newline}"
        )

    new_block, count = parameter_pattern.subn(
        replace_line,
        block,
    )

    if count != 1:
        raise ValueError(
            f"{behavior_name} 中的 {parameter_name} "
            f"出現 {count} 次，預期應為 1 次"
        )

    start, end = selected_block.span()

    return text[:start] + new_block + text[end:]


def main():
    parser = argparse.ArgumentParser(
        description="Validate and apply safe MOOS-IvP parameters"
    )

    parser.add_argument("--source", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--params", required=True)
    parser.add_argument(
        "--policy",
        default=str(DEFAULT_POLICY),
    )
    parser.add_argument(
        "--force",
        action="store_true",
    )

    args = parser.parse_args()

    source_path = Path(args.source).expanduser()
    output_path = Path(args.output).expanduser()
    params_path = Path(args.params).expanduser()
    policy_path = Path(args.policy).expanduser()

    if source_path.resolve() == output_path.resolve():
        raise ValueError(
            "輸出檔不可與來源檔相同，避免修改原始 mission"
        )

    if output_path.exists() and not args.force:
        raise ValueError(
            f"輸出檔已存在：{output_path}；"
            "確認後可加入 --force"
        )

    policy = load_json(policy_path)
    candidate = load_json(params_path)

    effective_parameters = validate_parameters(
        policy,
        candidate,
    )

    try:
        output_text = source_path.read_text(
            encoding="utf-8"
        )
    except FileNotFoundError:
        raise ValueError(f"找不到來源檔：{source_path}")

    for parameter_name, value in effective_parameters.items():
        behavior_name, bhv_parameter = (
            PARAMETER_MAPPING[parameter_name]
        )

        output_text = replace_behavior_parameter(
            output_text,
            behavior_name,
            bhv_parameter,
            value,
        )

    output_path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    temporary_path = output_path.with_suffix(
        output_path.suffix + ".tmp"
    )

    temporary_path.write_text(
        output_text,
        encoding="utf-8",
    )

    temporary_path.replace(output_path)

    result = {
        "schema_version": 1,
        "status": "prepared",
        "candidate_name": candidate.get("name"),
        "source": str(source_path),
        "output": str(output_path),
        "parameters": effective_parameters,
    }

    print(
        json.dumps(
            result,
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(2)
