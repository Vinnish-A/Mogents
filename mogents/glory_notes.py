"""Parse only private edits. A bad edit cannot invalidate the public action."""

import logging

from .monet_contract import GLORY_NAMES

log = logging.getLogger("mogents")


def edits(raw, actor, event_count):
    if not isinstance(raw, dict):
        if raw is not None:
            log.warning("glory invalid note format")
        return {}
    patch = {}
    for key in ("目标", "待核", "下一步", "拟稿"):
        if key in raw:
            value = raw[key]
            if value is None or isinstance(value, str):
                patch[key] = (value.strip() or None) if value else None
            else:
                log.warning("glory invalid note field")
    if "判断" not in raw:
        return patch
    if raw["判断"] is None:
        return {**patch, "判断": None}
    if not isinstance(raw["判断"], dict):
        log.warning("glory invalid belief format")
        return patch
    subjects = {"局面"} | {name for who, name in GLORY_NAMES.items() if who != actor}
    changes = {}
    for subject, value in raw["判断"].items():
        if subject not in subjects:
            log.warning("glory unknown note subject")
            continue
        if value is None:
            changes[subject] = None
            continue
        if not isinstance(value, dict) or not isinstance(value.get("猜测"), str):
            log.warning("glory invalid belief")
            continue
        guess, refs = value["猜测"].strip(), value.get("依据")
        if (
            not guess
            or not isinstance(refs, list)
            or not refs
            or not all(type(i) is int and 1 <= i <= event_count for i in refs)
        ):
            log.warning("glory missing personal reference")
            continue
        changes[subject] = {"猜测": guess, "依据": list(dict.fromkeys(refs))}
    if changes:
        patch["判断"] = changes
    return patch
