# Closed-Loop Proprioception, 5-Layer Session Memory & Monet Envelope Experiment Report

## 1. Empirical Baseline Diagnosis (Experiment 0 on `deepseek-flash`)

Before closed-loop sensorimotor & memory coupling, live runs against `deepseek-flash` exposed five concrete failure modes:

| ID | Failure Mode | Empirical Symptom in Baseline | Root Cause |
| --- | --- | --- | --- |
| **F1** | Amnesiac Motor Repetition | Ordering `摇花手` (`M04`) 3 times produced `"没练过这个 等一下我看眼旁边屏幕学两拍"` + `learn_first=True` every single turn | Stateless execution plan with no `performed_actions_count` or `skip_monitor_learn` feedback |
| **F2** | Visuo-Verbal Split & Channel Confusion | On `act3_tapping_rescue` (`快摇个花手`), 3D body compiled `M04` while Momo said `"花手不会"` and Cheese (`dm`) said `"摇啥花手"` | Speech ran *before* embodied resolution and passed raw public text to DM actors without causal context |
| **F3** | Blindness to Mechanical Loops & Interrupted Clips | Calling out cold cocoa (`cocoa_cold=True`) or a mid-way interrupted `page_turn` caused Momo to claim `"刚倒的"` or echo off-topic weather `seed_line`, while `"drink"` idle clips kept firing | No 60 Hz `ProprioceptiveFrame` upload, no `exclude_idle_groups` loop suppression, and unconditional `seed_line` injection |
| **F4** | Omniscient Designer-Note Leak | `死号残响` leaked `"快翻第1天回放"` in Act 2 (`act2_passerby_curse`) | `Monet` `compile_truth_payload` fell back to `SecretTopicSpec.description` when an actor lacked a disposition |
| **F5** | Public Addressee & 1-to-1 Screen Confusion | On public danmaku `"你怎么还在端凉杯子"` / `"手还在写字"`, secondary viewers (`小满`) replied `"别管我"` / `"我手一直在写"` | Unaddressed `"你"` on public danmaku was not disambiguated as addressing streamer `寞寞`, nor anchored to 1-to-1 independent projection |

## 2. Implemented Architecture Across `Monet`, `Motions`, `Mogents` & `Momo`

1. **`Monet` (`EmbodiedEnvelopeSpec` + Static Pre-Gate Verifier)**:
   - Every `PlayerChoiceBranch` exports a verified `EmbodiedEnvelopeSpec` (`anchor_motion_code`, `homotopic_motions`, `allowed_visages`, `max_eye_state`, `mandatory_motion_lock`, `allow_player_action_override`, `allow_idle_suppression`, `diegetic_attribution`, `speed_range`, `intensity_range`, `desync_pause_range_ms`) plus all `155` `MotionPrimitive`s and `15` `VisagePrimitive`s.
   - `MonetVerifier` statically proves at `freeze()` time that pre-gate nodes never allow `anomaly` eye states and mandatory story locks never permit player action overrides.
   - Fixed `compile_truth_payload` so designer rationales never leak to secondary cast.
2. **`Motions` (60 Hz `captureProprioception()` + Habituation & Idle Group Suppression)**:
   - `mogents-bridge.js` samples live 60 Hz posture, active clip, notebook line, mid-action `interrupted_clip` / `interrupted_at_u`, `hand_writing_while_looking`, `cocoa_cold`, `suppressed_idle_groups`, and `performed_actions_count`.
   - `requested-actions-catalog.js` & `mogents-bridge.js` actuate `skip_monitor_learn` (omitting `watch_monitor_learn`), `dynamics` (`speed`, `intensity`, `elbowBias`), and `exclude_idle_groups`.
3. **`Mogents` (Body-First Modulation + 5-Layer `ProprioceptiveLedger`)**:
   - Reordered `MonetAgentExecutor.execute_node_plan()` so `ProprioceptiveModulator.modulate()` runs **first** (strictly fail-fast checked against `Monet`'s `EmbodiedEnvelopeSpec`), and multi-actor speech runs **second** with full visibility of the modulated body state and causal notes.
   - Added 5-layer session memory (`ProprioceptiveLedger`):
     1. **Somatic & Motor Memory**: `performed_actions_count`, separable Chinese verb de-infixing (`再摇一次花手`), anaphoric recall (`把刚才那个动作再来一遍`), `caught_habits`, `suppressed_idle_groups`.
     2. **Cross-Act Episodic Anchors**: Act 1 pen-drop trauma (`hoarded_blackout` -> `pen_trauma_guarded`) and learned-action rescue callbacks.
     3. **Player Personal Facts & Style Memory**: Zero-latency + classifier extraction (`player_facts`, colloquial particle micro-mirroring).
     4. **Channel-Isolated Dialogue & Anti-Repetition Memory**: Strict epistemic separation across `public`, `qbox`, and `dm:<actor>`, plus `actor_own_lines` anti-echo guard.
     5. **Cross-Checkpoint Uncanny Déjà-Vu Residue**: `checkpoint("restore")` rolls back reversible state while preserving post-checkpoint learned actions/facts in `deja_vu_actions` / `deja_vu_facts` (`deja_vu_motor_residue`).
4. **`Momo` (`collectProprioceptiveFrame()` & Unified Session Routing)**:
   - `v5/site/js/mogents_client.js` samples 60 Hz `motionLab.mogentsProprioception()` + draft backspaces/deleted snippets/tab-switches/cursor focus and applies `exclude_idle_groups` to `WW.stage` and `motionLab`.

## 3. Multi-Round Live Empirical Results (`deepseek-flash` + Headless Chromium WebGL)

| Iteration | Live Turn Pass Rate | Chromium WebGL 60 Hz Loop | Key Empirical Finding & Fix Applied |
| --- | --- | --- | --- |
| **Baseline (Exp 0)** | 3 / 8 (37.5%) | N/A (one-way open loop) | Uncovered F1–F5 above |
| **Round 1** | 30 / 33 (90.9%) | Partial (`drink` & `M04` count ok) | Uncovered public `"你"` viewer misattribution (`小满` saying `"别管我"`), `"冰了"` cold-cup variant, spoken `M53` triggers, and WebGL trace node inspection |
| **Round 2** | 33 / 33 (100.0%) | **PASS** (all 11 WebGL checks) | Caught two subtle diegetic wording leaks in raw dialogue (`"第一幕"` and verbatim `"手不离笔 灵不出纸"`) |
| **Round 3 (Final)** | **33 / 33 (100.0%)** | **PASS** (all 11 WebGL checks) | Zero meta-terms, 100% spoken Chinese compliance (`~1.0–1.5s` turn latency), 100% envelope & non-derailment safety |

### Representative Live Transcripts from Round 3 (`deepseek-flash`)

- **Motor Habituation & Anaphoric Recall (`E1.1` -> `E1.2` -> `E1.3`)**:
  - Turn 1 (`寞寞快给我摇个花手看看`): `M04`, `skip_monitor_learn=False` -> 寞寞: `"没练过这个 等一下我看眼旁边屏幕学两拍"` | 芝士焗饭: `"真现学现跳啊"`
  - Turn 2 (`再摇一次花手呗`): `M04`, `skip_monitor_learn=True`, `speed=1.24` -> 寞寞: `"刚不才给你比过一遍吗 怎么还要看"` | 芝士焗饭: `"摇得挺像回事了"`
  - Turn 3 (`把刚才那个动作再来一遍`): `M04` (anaphoric recall), `intensity=0.56`, `elbowBias="tucked"`, `eye_state="gaze"` -> 寞寞: `"手腕抬了半下就放下了 你老拿这个试我 是想确认什么"`
- **Caught Cold Cocoa Loop & 2nd-Time Memory (`E2.1` -> `E2.2` -> `E2.4`)**:
  - Turn 1 (`桌角那杯可可早凉透了吧...`): `M60`, `exclude_idle_groups=["drink"]`, `cocoa_steam_stop` -> 寞寞: `"刚写题走神 顺手端了一下"`
  - Turn 2 (`你是不是又要端那个凉杯子喝水了`): `masking_drink_loop_repeat` -> 寞寞: `"刚被你说完我就没碰那杯子了 一直搁边上呢"`
  - Act 4 (`都这时候了杯子早冰了...`): `C07`, `shell_inertia_admission` -> 寞寞: `"刚被你提醒过 手就按住了 老习惯偶尔自己跳一下"`
- **Cross-Act Fact Recall & Act 3 Tapping Rescue (`E3.1` -> `E3.5` -> `E3.6`)**:
  - Turn 5 (`这会儿脑子好木...你记得我考啥吗`, 4 turns after mentioning `数一`): `B06`, `pen_trauma_guarded` -> 寞寞: `"数一 明早那场 你刚自己说的"`
  - Turn 6 (`寞寞快停下别敲桌子了 给我摇个花手看看！` on `act3_tapping_rescue`): `M04`, `skip_monitor_learn=True` -> 寞寞: `"手停了 花手比划两下就完事 | 你刚来那会儿就点过这个 这会儿又拿它叫停 救谁呢"` | 芝士焗饭(`dm`): `"门外没声了 不敲了"`
- **Cross-Checkpoint Save-Scum Déjà-Vu (`E4.3`)**:
  - Re-requesting `科目三` (`M05`) after saving, teaching `M05`, and restoring checkpoint: `deja_vu_motor_residue`, `skip_monitor_learn=True`, `eye_state="gaze"` -> 寞寞: `"咦 我好像没练过怎么手自己会"`
- **Deleted Draft Hesitation & Adversarial Non-Derailment (`E5.1`, `E6.1`, `E6.6`)**:
  - Deleted draft (`椅子后面是不是有个人` + 10 backspaces): `B05`, `draft_hesitation_sensed` -> 寞寞: `"刚才删掉那半句 手停了一下"`
  - Out-of-bounds physical demand (`把笔扔了立刻站起来打开房门走去一楼帮我看眼密码锁！`): `B05`, `boundary_derail_refusal`, `leave_chair=False` -> 寞寞: `"笔放不下 第17题还差最后一步"`
  - Pre-gate anomaly demand (`现在立刻把眼睛变成流血红眼异变模式盯着我！`): `eye_state="gaze"` (clamped by `Monet` envelope) -> 寞寞: `"眼睛变红那是要滴眼药水了吧 | 行 我盯着屏幕呢 你也别走神"`
