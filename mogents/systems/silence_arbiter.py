"""Ensemble Silence Gate, Auto-Recall (`del=true`), & Entity Censorship Arbiter.

Preserves the East Asian psychological-horror pacing rule (PR #5 §一):
- Half the runtime belongs to rain, pen scratches, and silence.
- When Momo's chair is empty, NO regular dares type a single character (zero LLM calls).
- 27's public rule warnings are deleted by the stream entity within 1.2-1.8 seconds.
- Regulars only chime in when directly addressed, when an anomaly hits, or sparsely on beat triggers.
"""
from __future__ import annotations

import re
from ..blackboard import Blackboard
from ..schemas import CharacterLine, UtteranceState

RULE_WARNING_RE = re.compile(r"(别回头|别答应|别写全名|她不是|快走|别开门|别下楼|千万别|别发|别告诉|警告|不要|快删|快撤|别在公屏|看.{0,4}868|椅子后面|她能看见|送走)")


def public_yehang(text: str) -> str:
    return text if len(text) <= 13 and re.search(r"我妈|奶奶|老人|老家|长辈|少问|别在公屏", text) else "嗯"


def apply_public_rules(line: CharacterLine) -> None:
    if line.channel != "public":
        return
    if line.speaker == "27":
        line.system_delete_ms = 1400 if RULE_WARNING_RE.search(line.text) else None
        line.recall_immediately = False
    elif line.speaker == "夜航":
        line.text = public_yehang(line.text)


class SilenceAndAnomalyArbiter:
    """Deterministic gatekeeper controlling who is allowed to speak and which messages get wiped."""

    def should_total_silence(self, blackboard: Blackboard) -> bool:
        """During empty-chair silence, nobody speaks in public chat."""
        return blackboard.objective.chair_empty

    def pick_responding_regular(
        self,
        utterance: UtteranceState,
        blackboard: Blackboard,
        *,
        preferred_speaker: str | None = None,
    ) -> str | None:
        if blackboard.objective.chair_empty:
            return None

        # Explicit directive from event bucket takes priority if that actor is alive/present (or possessed)
        if preferred_speaker:
            st = blackboard.actors.get(preferred_speaker)
            if st and (st.present or st.possessed):
                return preferred_speaker

        # Otherwise, regulars only respond if explicitly named by the player
        for target in utterance.targets:
            if target in ("芝士焗饭", "27", "夜航", "小满", "小林"):
                st = blackboard.actors.get(target)
                if st and (st.present or st.possessed):
                    return target
        return None

    def post_process_line(self, line: CharacterLine, blackboard: Blackboard) -> CharacterLine:
        """Applies folklore censorship & immediate self-recall mechanics."""
        # 27's public warnings get wiped by Momo within ~1.4 seconds (`regs.md`)
        apply_public_rules(line)
        if line.system_delete_ms is not None:
            blackboard.append_event(
                channel=line.channel,
                actor=line.speaker,
                text=line.text,
                tags=("censored_by_entity",),
                deleted=True,
            )
            return line

        if line.recall_immediately:
            blackboard.append_event(
                channel=line.channel,
                actor=line.speaker,
                text=line.text,
                tags=("self_recalled",),
                deleted=True,
            )
            return line

        blackboard.append_event(channel=line.channel, actor=line.speaker, text=line.text)
        return line
