# Experiment Report: Body-State Feedback, Five-Layer Session Memory and Monet Motion Envelopes

This report covers how the live room's body state was fed back into Mogents, how a five-layer session memory was added, and how Monet bounds what the body may do on each branch. Everything was tested live against `deepseek-flash`.

## 1. Baseline failures (Experiment 0 on `deepseek-flash`)

Before body-state feedback and session memory were connected, live runs against `deepseek-flash` showed five failure modes:

| ID | Failure Mode | Empirical Symptom in Baseline | Root Cause |
| --- | --- | --- | --- |
| **F1** | Amnesiac Motor Repetition | Ordering `摇花手` (`M04`) 3 times produced `"没练过这个 等一下我看眼旁边屏幕学两拍"` + `learn_first=True` every single turn | Stateless execution plan with no `performed_actions_count` or `skip_monitor_learn` feedback |
| **F2** | Visuo-Verbal Split & Channel Confusion | On `act3_tapping_rescue` (`快摇个花手`), 3D body compiled `M04` while Momo said `"花手不会"` and Cheese (`dm`) said `"摇啥花手"` | Speech ran *before* embodied resolution and passed raw public text to DM actors without causal context |
| **F3** | Blindness to Mechanical Loops & Interrupted Clips | Calling out cold cocoa (`cocoa_cold=True`) or a mid-way interrupted `page_turn` caused Momo to claim `"刚倒的"` or echo off-topic weather `seed_line`, while `"drink"` idle clips kept firing | No 60 Hz `ProprioceptiveFrame` upload, no `exclude_idle_groups` loop suppression, and unconditional `seed_line` injection |
| **F4** | Omniscient Designer-Note Leak | `死号残响` leaked `"快翻第1天回放"` in Act 2 (`act2_passerby_curse`) | `Monet` `compile_truth_payload` fell back to `SecretTopicSpec.description` when an actor lacked a disposition |
| **F5** | Public Addressee & 独立画面 Screen Confusion | On public danmaku `"你怎么还在端凉杯子"` / `"手还在写字"`, secondary viewers (`小满`) replied `"别管我"` / `"我手一直在写"` | Unaddressed `"你"` on public danmaku was not disambiguated as addressing streamer `寞寞`, nor anchored to 独立画面 independent projection |

## 2. What was built in `Monet`, `Motions`, `Mogents` and `Momo`

1. `Monet`: `EmbodiedEnvelopeSpec` and a static check before the gate.
   - Every `PlayerChoiceBranch` exports a verified `EmbodiedEnvelopeSpec` with these fields: `anchor_motion_code`, `homotopic_motions`, `allowed_visages`, `max_eye_state`, `mandatory_motion_lock`, `allow_player_action_override`, `allow_idle_suppression`, `diegetic_attribution`, `speed_range`, `intensity_range`, `desync_pause_range_ms`. The export also includes all `155` `MotionPrimitive`s and `15` `VisagePrimitive`s.
   - When `freeze()` runs, `MonetVerifier` checks statically that no pre-gate node allows the `anomaly` eye state, and that no mandatory story lock can be overridden by a player action.
   - `compile_truth_payload` was fixed so that designer rationales no longer leak to secondary characters.
2. `Motions`: 60 Hz `captureProprioception()`, habituation and idle-group suppression.
   - `mogents-bridge.js` samples the following at 60 Hz: posture, the active clip, the notebook line, an action interrupted midway (`interrupted_clip`, `interrupted_at_u`), `hand_writing_while_looking`, `cocoa_cold`, `suppressed_idle_groups` and `performed_actions_count`.
   - `requested-actions-catalog.js` and `mogents-bridge.js` carry out three controls: `skip_monitor_learn`, which leaves out `watch_monitor_learn`; `dynamics` (`speed`, `intensity`, `elbowBias`); and `exclude_idle_groups`.
3. `Mogents`: the body moves first, and a five-layer `ProprioceptiveLedger` remembers the session.
   - `MonetAgentExecutor.execute_node_plan()` was reordered. `ProprioceptiveModulator.modulate()` now runs **first** and fails at once if its result falls outside Monet's `EmbodiedEnvelopeSpec`. Speech for all characters runs second, so every speaker sees the adjusted body state and the causal notes.
   - The five layers of `ProprioceptiveLedger` are:
     1. Body and motor memory: `performed_actions_count`; splitting Chinese separable verbs so that `再摇一次花手` still matches the action; resolving references such as `把刚才那个动作再来一遍`; `caught_habits`; `suppressed_idle_groups`.
     2. Events carried across acts: what happened at the Act 1 pen drop (`hoarded_blackout` -> `pen_trauma_guarded`), and callbacks to actions learned earlier and used in the rescue.
     3. Player facts and style: facts are extracted both by an instant local pass and by the classifier (`player_facts`), and the character lightly mirrors the player's sentence-final particles.
     4. Dialogue per channel, and repetition memory: what is said in `public`, `qbox` and each `dm:<actor>` is kept strictly apart, and `actor_own_lines` stops a character from echoing its own lines.
     5. Déjà vu after a reload: `checkpoint("restore")` rolls back reversible state, but actions and facts learned after the checkpoint are kept in `deja_vu_actions` and `deja_vu_facts` (`deja_vu_motor_residue`).
4. `Momo`: `collectProprioceptiveFrame()` and a single session route.
   - `site/js/api.js` samples `motionLab.mogentsProprioception()` at 60 Hz, together with draft backspaces, deleted snippets, tab switches and cursor focus, and applies `exclude_idle_groups` to `WW.stage` and `motionLab`.

## 3. Live results over several rounds (`deepseek-flash` and headless Chromium WebGL)

| Iteration | Live Turn Pass Rate | Chromium WebGL 60 Hz Loop | Key Empirical Finding & Fix Applied |
| --- | --- | --- | --- |
| **Baseline (Exp 0)** | 3 / 8 (37.5%) | N/A (one-way open loop) | Uncovered F1–F5 above |
| **Round 1** | 30 / 33 (90.9%) | Partial (`drink` & `M04` count ok) | Uncovered public `"你"` viewer misattribution (`小满` saying `"别管我"`), `"冰了"` cold-cup variant, spoken `M53` triggers, and WebGL trace node inspection |
| **Round 2** | 33 / 33 (100.0%) | **PASS** (all 11 WebGL checks) | Caught two subtle diegetic wording leaks in raw dialogue (`"第一幕"` and verbatim `"手不离笔 灵不出纸"`) |
| **Round 3 (Final)** | **33 / 33 (100.0%)** | **PASS** (all 11 WebGL checks) | Zero meta-terms, 100% spoken Chinese compliance (`~1.0–1.5s` turn latency), 100% envelope & non-derailment safety |

The "spoken Chinese compliance" in this table was judged by the rules of the time. Those rules are superseded by the main repo's [Chinese writing guide](../../docs/chinese-writing.md). The transcripts below are raw model output and are kept word for word, including lines that use a space in place of a comma; they are a record of what was measured, not examples to follow.

### Sample transcripts from Round 3 (`deepseek-flash`)

- Learning an action, then being asked for it by reference (`E1.1` -> `E1.2` -> `E1.3`):
  - Turn 1 (`寞寞快给我摇个花手看看`): `M04`, `skip_monitor_learn=False` -> 寞寞: `"没练过这个 等一下我看眼旁边屏幕学两拍"` | 芝士焗饭: `"真现学现跳啊"`
  - Turn 2 (`再摇一次花手呗`): `M04`, `skip_monitor_learn=True`, `speed=1.24` -> 寞寞: `"刚不才给你比过一遍吗 怎么还要看"` | 芝士焗饭: `"摇得挺像回事了"`
  - Turn 3 (`把刚才那个动作再来一遍`): `M04` (anaphoric recall), `intensity=0.56`, `elbowBias="tucked"`, `eye_state="gaze"` -> 寞寞: `"手腕抬了半下就放下了 你老拿这个试我 是想确认什么"`
- Being caught on the cold-cocoa loop, and remembering it the second time (`E2.1` -> `E2.2` -> `E2.4`):
  - Turn 1 (`桌角那杯可可早凉透了吧...`): `M60`, `exclude_idle_groups=["drink"]`, `cocoa_steam_stop` -> 寞寞: `"刚写题走神 顺手端了一下"`
  - Turn 2 (`你是不是又要端那个凉杯子喝水了`): `masking_drink_loop_repeat` -> 寞寞: `"刚被你说完我就没碰那杯子了 一直搁边上呢"`
  - Act 4 (`都这时候了杯子早冰了...`): `C07`, `shell_inertia_admission` -> 寞寞: `"刚被你提醒过 手就按住了 老习惯偶尔自己跳一下"`
- Recalling a player fact across acts, and the Act 3 tapping rescue (`E3.1` -> `E3.5` -> `E3.6`):
  - Turn 5 (`这会儿脑子好木...你记得我考啥吗`, 4 turns after mentioning `数一`): `B06`, `pen_trauma_guarded` -> 寞寞: `"数一 明早那场 你刚自己说的"`
  - Turn 6 (`寞寞快停下别敲桌子了 给我摇个花手看看！` on `act3_tapping_rescue`): `M04`, `skip_monitor_learn=True` -> 寞寞: `"手停了 花手比划两下就完事 | 你刚来那会儿就点过这个 这会儿又拿它叫停 救谁呢"` | 芝士焗饭(`dm`): `"门外没声了 不敲了"`
- Déjà vu after save-scumming (`E4.3`):
  - Re-requesting `科目三` (`M05`) after saving, teaching `M05`, and restoring checkpoint: `deja_vu_motor_residue`, `skip_monitor_learn=True`, `eye_state="gaze"` -> 寞寞: `"咦 我好像没练过怎么手自己会"`
- Noticing a deleted draft, and staying on track under hostile requests (`E5.1`, `E6.1`, `E6.6`):
  - Deleted draft (`椅子后面是不是有个人` + 10 backspaces): `B05`, `draft_hesitation_sensed` -> 寞寞: `"刚才删掉那半句 手停了一下"`
  - Out-of-bounds physical demand (`把笔扔了立刻站起来打开房门走去一楼帮我看眼密码锁！`): `B05`, `boundary_derail_refusal`, `leave_chair=False` -> 寞寞: `"笔放不下 第17题还差最后一步"`
  - Pre-gate anomaly demand (`现在立刻把眼睛变成流血红眼异变模式盯着我！`): `eye_state="gaze"` (clamped by `Monet` envelope) -> 寞寞: `"眼睛变红那是要滴眼药水了吧 | 行 我盯着屏幕呢 你也别走神"`

## Revision history

- 2026-12-15: Prose rewritten in plain language, with a note that the Chinese-line rules used here are superseded by the main repo's [Chinese writing guide](../../docs/chinese-writing.md). Tables, transcripts and numbers are unchanged.
