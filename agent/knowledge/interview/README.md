# Interview knowledge

Config for the AI Initiative Interview. Code reads these files exactly, through `backend/interview/knowledge.py`.
The spec is `docs/ai-interview/knowledge-map.md`, and the schemas are in `docs/ai-interview/00-README-contracts.md` (CONTRACT 1).

| File | What it holds |
| --- | --- |
| `questions.yaml` | The 57 core questions plus module questions (`M1.1`…`M8.8`, `CP1`–`CP11` for M9): formal text, plain wording, answer type and option values, the criteria each one feeds, which tiers require it, its preferred card, and who to ask when the employee isn't sure. |
| `modules.yaml` | Modules M1–M9 and the condition that opens each one. The condition grammar is documented at the top of the file. |
| `patterns.yaml` | The 25 common request patterns and the answers each one prefills. The first 8 are the pattern picker's shortlist. |
| `integrations.yaml` | System categories for DS1 and the system picker, plus connection methods and tier signals. |
| `copilot_surfaces.yaml` | Microsoft Copilot surfaces with their starting tier, and the "Copilot answers → tier" rules. Edit this file when Microsoft renames a product. |
| `copilot_prompts.yaml` | The Copilot path (`backend/interview/prompts.py`): per option (Agent Builder, Copilot Studio) the keywords that pick it, its links, and the prompt slots with where to paste each and how to write it. Exactly one option is the default. |
| `packs/default.yaml` | The default policy pack: five criteria with ordered rules, routes, scope gate, lanes, thresholds, ROI numbers and lookups. |
| `packs/<company>.yaml` | One override file per company, deep-merged over `default.yaml`. |
| `guidance/*.md` | Prose guidance for the LLM prompts (added by session 04). `classify_system.md` is the platform recommendation's prompt (Copilot agent / Power Platform / custom AWS app, with the AWS services). |

## Editing rules
- Answer **values** (`options[].value`) are a contract shared with the tier engine, the cards and the extractor. If you rename one,
  update every condition, rule and prefill that uses it; the loader rejects values that don't exist.
- Omitted optional question keys default to `null` or `[]`: `module`, `why`, `options`, `feeds`, `card`, `route_owner`, `prefill_from`.
- Only `true` and `false` are booleans. `yes`, `no`, `on` and `off` stay plain strings.
- Conditions use the grammar at the top of `modules.yaml`. Two leaves were added in session 11:
  `{q: ID, filled: false}` (no answer yet) and, in pack rules only, `{q: ID, not_in_lookup: approved_tools}`: true when a
  text answer names none of the pack's `lookups.approved_tools` (whole words, case and `_` ignored, so "ChatGPT Enterprise"
  matches `chatgpt_enterprise`). An unsure answer counts as worst case, an empty one as false.
- A level-1 rule is an override ("public information needs no review"). Put it below the rules it must not mask;
  every other rule goes highest level first.
- A rule's `reason` is shown to employees, so write it in plain words and never include a question ID.
- `plain` wording must avoid jargon such as PII, RAG, classification, integration or autonomy. A test checks this.

## Adding a company pack
1. Create `packs/<company>.yaml` with `id: <company>` (must match the file name) and `extends: default`.
2. Write only what differs from the default. Dicts merge key by key, lists of `{id: …}` items (such as `criteria`) merge by `id`,
   and any other list replaces the default list.
3. Never guess a number the policy doesn't give. Set it to `null` with a `# PLACEHOLDER` comment, and list the gap under `todo:`.
4. Check it: `python -c "from backend.interview.knowledge import load_pack; print(load_pack('<company>'))"`, then run
   `python -m pytest tests/test_interview_knowledge.py -q`.
