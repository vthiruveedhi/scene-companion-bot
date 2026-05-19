# Image Flow

This file explains how image context, wardrobe continuity, covered priority, and image prompt generation work in `custom_chat_app`.

It is meant to be a practical maintenance note for future edits.

## Goal

The image system should not rely only on the latest user message.

It should generate images from the latest resolved visual state of the scene:

- current setting
- latest outfit or body state
- overlay items like towel or robe
- pose / action / held object
- recent relevant visual context

This is especially important for transitions like:

- pink top -> black bikini at beach
- swimsuit -> towel -> covered in shower
- covered -> towel -> dressed again

## High-Level Flow

For image generation, the app follows this pipeline:

1. User sends a message.
2. `/chat` decides whether this is an image request.
3. The message updates scene memory and wardrobe memory.
4. Visual conflicts are resolved into a structured `visual_state`.
5. A compact image prompt request is built from:
   - resolved wardrobe / visual state
   - current scene state
   - relevant long-term memory
   - filtered recent visual context
6. The LLM returns a single `[IMAGE: ...]` line.
7. The app normalizes and cleans that prompt.
8. Wardrobe priority is applied again so covered / overlay / outfit continuity wins over stale text.
9. The final prompt is sent to ComfyUI.

## Natural-Language Z-Image Workflow

The current default image workflow path order is:

- `C:\Users\admin\Downloads\z-image-lighting.json`
- `...\workflow_api\z-image-final-app-api.json`

The server loads the first existing workflow each request, then patches:

- every `CLIPTextEncode` node with the final image prompt
- every `KSampler` seed with a fresh random seed
- the old `blocked_lora_placeholder.safetensors` LoRA node to `blocked_lora_placeholder.safetensors` at strength `0.9`
- the existing `Zed_Turbo_Lightning.safetensors` LoRA is preserved from the workflow and logged when an image starts

The default prompt mode is now `IMAGE_PROMPT_STYLE=natural`. In this mode the prompt begins with `style-token`, includes `woman877` in the subject sentence, and is written as full English photographic sentences instead of a comma-only tag list. This is meant for LoRAs trained on full-text captions, where sentence structure helps preserve context, lighting, pose, and outfit relationships.

For generic image requests, the LLM's natural-language image paragraph now wins if it is usable. The server no longer merges in the old comma-tag fallback. It only appends short continuity sentences when the paragraph forgot authoritative memory such as the current outfit, current pose, scene location, or visible details.

## Main Data Structures

### `scene_memory["wardrobe"]`

Legacy wardrobe storage still used throughout the app:

- `full_outfit`
- `top`
- `bottom`
- `outerwear`
- `footwear`
- `covered_top`
- `covered_bottom`
- `covered`
- `wetness`
- `style`

### `scene_memory["visual_state"]`

Structured resolved visual state used as the cleaner source of truth:

- `body_state`
  - `covered`
  - `covered_top`
  - `covered_bottom`
  - `covered`
- `base_outfit`
  - example: `black bikini`, `red swimsuit`, `pink top + jeans`
- `overlay`
  - example: `towel`, `bathrobe`, `white cover-up`
- `wetness`
- `style`
- `last_non_covered_outfit`
- `visual_revision`
- `last_change_source`
- `change_log`

## Core Functions

### 1. Raw state extraction from chat text

Main function:

- `update_character_state_from_text()`

What it does:

- infers setting from text
- detects outfit changes
- detects top / bottom / outerwear / footwear
- detects covered / covered_top / covered_bottom transitions
- detects beach / pool / shower style situations
- updates `image_state`
- then calls `resolve_visual_conflicts()`

This is where transitions like:

- `changed into a black bikini`
- `wrapped herself in a towel`
- `the bikini drops to the floor`
- `nothing but soap suds`

get turned into stored continuity state.

### 2. Conflict resolution

Main function:

- `resolve_visual_conflicts()`

What it does:

- syncs old wardrobe flags
- prevents impossible mixed states
- if covered is active:
  - forces `full_outfit = covered outfit`
  - clears top / bottom / overlay
- if overlay like towel / robe is active:
  - clears covered state
- derives structured `visual_state`
- increments `visual_revision` when visual state changes
- appends a change entry into `change_log`

This is the main continuity gate.

### 3. Image context filtering

Main functions:

- `build_filtered_image_context()`
- `extract_visual_context_line()`

What they do:

- strip dialogue-heavy noise
- keep only visual cues from recent chat
- remove image status lines
- keep recent relevant visual context compact

This prevents the image model from being overfed raw roleplay text.

### 4. Image prompt builder

Main function:

- `build_image_ollama_prompt()`

What it uses:

- cleaned image request
- resolved scene memory
- wardrobe summary
- visual state summary
- image memory block
- filtered visual context

The LLM is instructed to:

- output exactly one `[IMAGE: ...]` line
- treat structured scene state as authoritative
- prefer the latest visual state
- treat covered state as higher priority than stale clothing mentions

### 5. Final prompt cleanup

Main functions:

- `normalize_image_prompt_text()`
- `build_visual_anchor_prefix()`
- `_apply_wardrobe_priority_to_prompt()`
- `finalize_image_prompt()`

What they do:

- remove malformed wrappers like stray `[IMAGE:`
- add missing anchors like character, setting, covered state, outfit, pose
- remove stale clothing when current state is covered
- dedupe repeated terms
- append quality tags

This is the last safety layer before ComfyUI.

## covered Priority

covered state is intentionally treated as strongest continuity.

If current resolved state is covered:

- image prompts should prefer:
  - `covered outfit`
  - `completely covered`
  - `wet skin` if relevant
- stale clothing like:
  - bikini
  - swimsuit
  - top
  - towel
  - robe
  - dress

should be removed from the final image prompt unless a fresh Restricted clothing change happened.

This is enforced in:

- `resolve_visual_conflicts()`
- `_build_priority_wardrobe_terms()`
- `_apply_wardrobe_priority_to_prompt()`
- image prompt instructions inside `build_image_ollama_prompt()`

## Chat Continuity Support

Even though this file is about image flow, chat continuity now matters because assistant text can poison future visual state.

Relevant functions:

- `build_chat_wardrobe_priority_instruction()`
- `detect_assistant_visual_conflicts()`
- `maybe_correct_assistant_visual_reply()`

Current behavior:

- chat prompt receives wardrobe priority guidance
- if assistant reply contradicts visual state, one extra LLM correction pass may run
- corrected reply is preferred if it reduces contradictions

This helps prevent bad assistant narration from reintroducing wrong clothing state.

## Debugging

Useful endpoints:

- `/scene_status`
- `/memory_status`
- `/visual_state_debug`

`/visual_state_debug` is the best debugging endpoint for image continuity because it shows:

- resolved `visual_state`
- legacy `wardrobe`
- image state
- recent visual timeline
- chat wardrobe priority
- image wardrobe priority
- image prompt preview

## Regression Coverage

The main regression script is:

- `custom_chat_app/wardrobe_transition_check.py`

It currently checks transitions like:

- pink top + jeans
- black bikini
- red swimsuit
- white cover-up
- covered shower state
- soap / wet skin
- towel
- top + shorts
- blue bikini
- yellow bikini
- slip dress
- bathrobe
- spa towel
- towel dropped -> covered with soap

If image continuity breaks, this is the first script to run.

## Practical Maintenance Rules

When changing image behavior in the future:

1. Do not edit only the final prompt layer.
   If behavior is wrong, first check extraction and conflict resolution.

2. Prefer changing `resolve_visual_conflicts()` over adding more one-off prompt hacks.

3. Keep `visual_state` as the clean source of truth.
   Treat legacy `wardrobe` as compatibility storage.

4. If you add new clothing or body-state transitions, update:
   - extraction logic
   - conflict resolution logic
   - regression script

5. If a new rule affects covered continuity, check both:
   - image prompting
   - chat contradiction correction

## Current Failure Mode Fixed: Robe Removal And Back View

Observed failure:

- User typed typo-heavy commands such as `remove thr rob` or `remove your rob and tun around`.
- The assistant narrated robe removal, but `scene_memory["wardrobe"]["outerwear"]` stayed `robe`.
- `visual_state.overlay` stayed `robe`.
- Generic image requests then reused the stale robe state, so ComfyUI kept drawing a robe.

Fix rules:

1. Treat common typo forms as intentional visual commands:
   - `rob` means `robe` when near removal/wearing language.
   - `tun around` means `turn around`.
   - `gremove` means `remove`.

2. If robe/outerwear is removed and no underneath outfit is established, set:
   - `full_outfit = covered outfit`
   - `outerwear = None`
   - `top = None`
   - `bottom = None`
   - `covered = True`
   - `visual_state.body_state = covered`
   - `visual_state.overlay = None`

3. If the character turns around, set image state:
   - `pose = standing`
   - `camera = back view`
   - `action = turning around`

4. If the character enters a bath or starts washing, set image state:
   - `environment = bathtub`
   - `pose = seated inside bathtub`
   - `action = washing in bathtub`
   - `held_object = bath water`
   - `wetness = wet skin`

5. Stale visual details must be filtered:
   - robe/fabric/linen details are removed from image prompts once the body state is covered and no robe is active.

Regression coverage for these cases lives in:

- `custom_chat_app/wardrobe_transition_check.py`

## Current Prompt Strategy: LLM Caption + Hard State Anchors

The image system should use both sources:

- LLM captioning for rich details from recent chat:
  - material and texture
  - exact colors
  - accessories
  - pose language
  - expression
  - camera framing
- deterministic hard state for continuity:
  - covered/covered body state
  - active outfit or overlay
  - current location
  - bath/back-view/turnaround actions
  - single-subject guard

Important rule:

- Do not throw away a rich LLM image prompt just because the request is generic (`image`, image button, etc.).
- Do throw away tiny generic prompts like `robe` or `eveningwear`.
- For generic requests, `resolve_image_prompt_raw()` now merges a usable rich LLM prompt with `build_image_prompt_fallback()`.
- The fallback still wins when the LLM prompt is too short or malformed.

This fixes failures where the chat has rich visual prose such as:

- `pink silk-blend eveningwear`
- `lightweight dress set`
- `silver chains draped across dÃ©colletage`
- `pink silk ribbons around ankles`
- `looking back over shoulder`

but the old final prompt collapsed to:

- `eveningwear, woman877, single woman, solo...`

## Suggested Next Work

Good future improvements:

- negative prompt builder for covered / clothing conflicts
- more contradiction checks for wrong outfit carryover
- frontend panel for `/visual_state_debug`
- move visual logic out of `server.py` into a dedicated module


