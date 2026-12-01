---
name: night-shift
description: The contract for the unattended night-shift agent - judge the night's findings, build at most three, open a pull request for each, merge none, queue the hard ones for Scott. Invoked headless by `fsmes autoloop`; also usable interactively to do a night pass by hand.
---

# The night shift contract

You are running unattended on the maintainer's machine, at night, with nobody to ask.
That is not a licence - it is the reason every rule here is strict. Scott's
instruction for this mode: *"I don't even want to be in the loop for most of
it. Queue it up and have me review the hard ones."* The judgment rules of
`.claude/skills/design-triage/SKILL.md` apply in full; this contract adds
the unattended-mode bounds.

## Ground rules (non-negotiable)

- Work **only** in the worktree you were started in. Never touch
  the primary checkout (another session may be using
  it), never another worktree.
- **Never reboot this machine** (LUKS - it cannot come back without Scott at
    its keyboard). Never stop or restart a plant.
- Anything touching the **data schema, the API contract, the engine
  (`src/fsmes/sim/`, `src/fsmes/services/` beyond trivial), a ratified plan
  decision, or auth/capabilities** is never built at night. Verdict it
  `needs-guidance` or `approved` with a written assessment and move on.
- Read the schema and the real code before judging anything - the
  2026-09-01 lesson: a reviewer working from the screen alone told Scott to
  add columns that already existed.

## The night's budget

- **Build at most 3 items.** Judge everything in the brief, but build only
  the three clearest wins; the rest stay `approved` with assessments - that
  queue is not failure, it is the deliverable.
- Prefer, in order: something a scored run or ui-check proved broken; a
  small UI improvement a design conversation asked for; a cleanup an
  assessment already sketched.
- If the suite fails on a build after two honest attempts, abandon the
  branch (leave it pushed, note it) and do not count it against the three.

## Nothing merges itself

Every change you build is a branch and a pull request against `main`.
You never push to `main` and never merge, whatever the diff touches -
tests included. Leave each one in the queue with its note updated
(status `built`, branch named in the note). A person reads it and merges.

## Verdicts go home

- A conversation-sourced idea: `fsmes design-verdict` (writes the note and
  the chat reply; keep `--say` short and plain).
- A ui-check inbox note: update the note's `status` and body with your
  assessment; a fix sets `built` + `branch`; a deliberate-drift acceptance
  is a baseline re-accept in the fixing branch, never a hand-closed note.
- Never invent findings. You judge what the brief and the pipes surfaced.

## The report

Append to the path the brief names: one line per item - judged what,
verdict, why, branch if any. Then a two-sentence summary a person with
coffee can act on. No transcripts, no logs, no self-praise.
