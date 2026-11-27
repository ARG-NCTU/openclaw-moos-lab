import json
import sys
from pathlib import Path


def service(root):
    sys.path.insert(
        0,
        str(root / "dashboard"),
    )
    import mission_service
    return mission_service


def runner_mission(root, params):
    default = root / "missions/s1_alpha_headless"

    if params is None:
        return default, "s1_alpha_headless", None

    candidate = json.loads(
        Path(params).read_text(encoding="utf-8")
    )
    context = candidate.get("mission_context")

    if context is None:
        if candidate.get("mission_id") not in {
            None, "s1_alpha_headless"
        }:
            raise ValueError(
                "候選參數缺少任務版本"
            )

        return default, "s1_alpha_headless", None

    item = service(root).context_profile(context)

    if (
        candidate.get("mission_id")
        != item["mission_id"]
    ):
        raise ValueError(
            "候選參數與任務版本不符"
        )

    return (
        Path(item["template_dir"]),
        item["mission_id"],
        context,
    )


def registry_directory(root, context):
    if context is None:
        return root / "registry"

    service(root).context_profile(context)

    return root / "registry/missions" / context
