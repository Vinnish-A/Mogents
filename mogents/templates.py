"""Declarative Event Templates & Hourglass Confluence Engine.

Implements the core narrative architecture principle:
- Enumerate meaningful *event nodes* and *semantic buckets*, NEVER combinatorial path trees.
- Provide the 8 reusable event templates (`Discover`, `Reveal`, `Request`, `Negotiate`, `Ritual`, `Threat`, `Physical`, `Resolve`).
- Converge player divergence via 3 confluence modes:
  1. `soft_absorb`: immediate micro-reaction + inferred ledger update, main timeline unchanged.
  2. `deferred_latch`: records objective/inferred state latch for downstream bottleneck payoff.
  3. `advance_anchor`: transitions story phase / bottleneck anchor once criteria or pacing gate is met.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Literal

from .blackboard import Blackboard
from .schemas import EmbodiedIntent, UtteranceState

TemplateKind = Literal[
    "Discover",   # 获取信息、询问、调查
    "Reveal",     # 提供线索、透露秘密
    "Request",    # 请求动作、帮助、合作
    "Negotiate",  # 协商、劝阻、拒绝
    "Ritual",     # 命名、许愿、承诺、送神
    "Threat",     # 警告、诅咒、危险升级
    "Physical",   # 动作、物件交互、环境变化
    "Resolve",    # 事件完成、取消、后果结算
]

ConfluenceMode = Literal["soft_absorb", "deferred_latch", "advance_anchor"]


@dataclass
class BucketDirective:
    """Declarative response & state effects when a player's UtteranceState falls into this semantic bucket."""

    bucket_id: str
    description: str
    matcher: Callable[[UtteranceState, Blackboard], bool]
    confluence: ConfluenceMode = "soft_absorb"
    primary_speaker: str = "寞寞"
    secondary_speaker: str | None = None
    actor_instruction: str = ""
    secondary_instruction: str = ""
    serious_context: bool = False
    fallback_reply: str = ""
    embodied_override: EmbodiedIntent | None = None
    apply_effects: Callable[[UtteranceState, Blackboard], list[str]] | None = None


@dataclass
class EventNodeContract:
    """Self-contained story event node independent of upstream path history."""

    node_id: str
    template: TemplateKind
    title: str
    priority: int = 10
    requires_agent: bool = True
    precondition: Callable[[Blackboard], bool] = lambda _bb: True
    buckets: list[BucketDirective] = field(default_factory=list)
    default_bucket: BucketDirective | None = None

    def match_bucket(self, utterance: UtteranceState, blackboard: Blackboard) -> BucketDirective | None:
        for b in self.buckets:
            if b.matcher(utterance, blackboard):
                return b
        return self.default_bucket


class ConfluenceRouter:
    """Selects eligible event contracts from shared state and resolves the active semantic bucket."""

    def __init__(self, nodes: list[EventNodeContract] | None = None) -> None:
        self.nodes: list[EventNodeContract] = sorted(nodes or [], key=lambda n: n.priority, reverse=True)

    def register(self, node: EventNodeContract) -> None:
        self.nodes.append(node)
        self.nodes.sort(key=lambda n: n.priority, reverse=True)

    def route(
        self,
        utterance: UtteranceState,
        blackboard: Blackboard,
    ) -> tuple[EventNodeContract | None, BucketDirective | None]:
        eligible = [n for n in self.nodes if n.precondition(blackboard)]
        # First pass: explicit non-default semantic bucket hits ordered by node priority
        for node in eligible:
            for bucket in node.buckets:
                if bucket.matcher(utterance, blackboard):
                    return node, bucket
        # Second pass: highest-priority eligible node with a default absorption bucket
        for node in eligible:
            if node.default_bucket is not None:
                return node, node.default_bucket
        return None, None
