"""Fail-Fast Contract Loader for `Monet` (`monet.agent_protocol.v1`).

Eliminates duplicated story/persona/motion orchestration in `Mogents`:
- Compiles the installed Monet registry once per process.
- Enforces strict fail-fast lookup on every `actor_id`, `node_id`, `choice_id`, `secret_id`,
  `motion_code`, and `visage_id` with zero silent fallback defaults.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Any

from monet import export_agent_executor_bundle
from monet.catalog.momo import build_momo_registry

# Explicit mapping for individual dead-account speaker aliases onto Monet's registered `死号残响` persona
DEAD_ACCOUNT_PERSONAS: dict[str, str] = {
    "小林": "死号残响",
    "阿柚": "死号残响",
    "橘子汽水": "死号残响",
}


class UnregisteredMonetContractError(KeyError):
    """Raised immediately when Mogents is asked to execute an unregistered Monet node, choice, motion, visage, or persona."""


@lru_cache(maxsize=1)
def load_monet_bundle() -> dict[str, Any]:
    return export_agent_executor_bundle(build_momo_registry(freeze=True))


def resolve_monet_actor_id(actor_id: str) -> str:
    return DEAD_ACCOUNT_PERSONAS.get(actor_id, actor_id)


def get_monet_persona(actor_id: str) -> dict[str, Any]:
    bundle = load_monet_bundle()
    canonical = resolve_monet_actor_id(actor_id)
    personas = bundle["personas"]
    if canonical not in personas:
        raise UnregisteredMonetContractError(
            f"Actor '{actor_id}' (canonical='{canonical}') is not registered in Monet personas {list(personas)}."
        )
    return personas[canonical]


def get_monet_secret_disposition(actor_id: str, secret_id: str) -> dict[str, Any]:
    bundle = load_monet_bundle()
    if secret_id not in bundle["secrets"]:
        raise UnregisteredMonetContractError(f"Secret '{secret_id}' is not registered in Monet secrets.")
    persona = get_monet_persona(actor_id)
    disps = persona["secret_dispositions"]
    if secret_id not in disps:
        raise UnregisteredMonetContractError(
            f"Persona '{persona['actor_id']}' registers no disposition for secret '{secret_id}'."
        )
    return disps[secret_id]


def get_monet_node(node_id: str) -> dict[str, Any]:
    bundle = load_monet_bundle()
    nodes = bundle["nodes"]
    if node_id not in nodes:
        raise UnregisteredMonetContractError(f"Supernode '{node_id}' is not registered in Monet.")
    return nodes[node_id]


def get_monet_choice_plan(choice_id: str) -> dict[str, Any]:
    bundle = load_monet_bundle()
    plans = bundle["choice_execution_templates"]
    if choice_id not in plans:
        raise UnregisteredMonetContractError(f"Choice '{choice_id}' is not registered in Monet.")
    return plans[choice_id]


def get_monet_motion(motion_code: str) -> dict[str, Any]:
    bundle = load_monet_bundle()
    motions = bundle["motions"]
    if motion_code not in motions:
        raise UnregisteredMonetContractError(f"Motion '{motion_code}' is not registered in Monet motions.")
    return motions[motion_code]


def get_monet_visage(visage_id: str) -> dict[str, Any]:
    bundle = load_monet_bundle()
    visages = bundle["visages"]
    if visage_id not in visages:
        raise UnregisteredMonetContractError(f"Visage '{visage_id}' is not registered in Monet visages.")
    return visages[visage_id]


def actor_card(actor_id: str, act: int) -> str:
    card = load_monet_bundle()["actor_cards"][resolve_monet_actor_id(actor_id)][str(act)]
    return (card
        .replace("单句连贯直出，句内停顿正常打逗号，句末不打句号，绝不用空格代替逗号，也不粘着具体题号或道具不放", "也不粘着具体题号或道具不放")
        .replace("短促冰冷", "冰冷")
        .replace("，绝不打哈哈哈", "")
        .replace("连贯自然短句，句内停顿正常用逗号，绝不用空格代替标点，句末不打句号，", "")
        .replace("字数极少，句内偶用逗号或单省略号，句末不打标点；", "")
        .replace("半句长辈式冷提醒", "冷淡地提醒")
        .replace("提醒半句", "提醒")
        .replace("私聊半句提醒", "私聊提醒")
        .replace("极短冷硬像警告，句内停顿打逗号、正常台词句末不打句号，零语气词零笑意", "冷硬像警告")
    )
