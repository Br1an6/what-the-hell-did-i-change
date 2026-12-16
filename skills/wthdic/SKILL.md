---
name: wthdic
description: >-
  Turn large or multi-file git diffs into an interactive, animated, voice-narrated
  terminal walkthrough using the `wthdic` TUI player. Use this skill whenever the
  user asks "what the hell did I change?", "what did I change?", "walk me through
  my diff", "explain my changes", or wants a visual guided tour of recent git changes.
---

# wthdic — Interactive Git Diff Walkthrough

Use this procedure to inspect the repository's git changes, organize them into a
logical architectural story, write a validated `walkthrough.json` payload, and
launch the `wthdic` terminal player directly inside the user's terminal.

## Prerequisites Check

1. Verify `wthdic` is installed in the current environment:
   ```bash
   command -v wthdic
   ```
   If `wthdic` is not on `PATH`, check for a local `.venv/bin/wthdic` or instruct
   the user to install it (`uv tool install wthdic` or `pip install wthdic`).
2. Confirm you are inside a git repository (`git rev-parse --is-inside-work-tree`).

## Step 1: Collect the Right Git Diff

Choose the diff range based on the user's request and current git state:

1. Check status first:
   ```bash
   git status --short
   ```
2. Select the diff command:
   - If the user asked for **staged** changes: `git diff --staged`
   - If the user asked for **unstaged** changes: `git diff`
   - If the user asked for a **specific commit/range** (e.g., `HEAD~1..HEAD` or `main..HEAD`): `git diff <range>`
   - Otherwise (default):
     - If there are unstaged and/or staged changes, run `git diff HEAD` to capture all working-tree changes against `HEAD`. (Also inspect newly created untracked files via `git status --short` and include relevant excerpts if they are part of the feature.)
     - If the working tree is clean, fall back to the most recent commit: `git diff HEAD~1..HEAD`.
3. If there are no changes to review at all, inform the user and stop.

## Step 2: Build a Logical Architectural Narrative

Do **not** dump files in raw alphabetical order. Group related changes into a clear
story that helps a human understand the system end-to-end, typically:

1. **Data models / configuration / schemas**
2. **Core domain logic / storage / algorithms**
3. **API / CLI / UI wiring and middleware**
4. **Tests / docs / tooling**

Guidelines for a great walkthrough:
- Keep `diagram.nodes` focused (**3 to 6 nodes**) so the flow fits cleanly in a terminal.
- Connect nodes with directed `diagram.edges` (`from`, `to`, optional short `label`).
- Keep each step's `diff_hunk` **concise and readable** (roughly 8–35 lines showing the key changed hunk with `@@`, `+`, and `-` lines; omit noisy lockfile or generated boilerplate).
- Write `explanation` as **2–4 crisp bullet points** (JSON array of strings) explaining *what* changed and *why*.
- Write `narration` as **1–3 conversational sentences** tailored for text-to-speech:
  - Avoid raw file paths (`src/api/middleware.py`), backticks, underscores, or awkward symbols.
  - Say natural phrases like *"In the middleware layer, we now check the caller's API key against Redis and return a four twenty nine when they exceed the limit."*

### Optional: Enrich with Custom / Private MCP & RAG Context

If the host agent has custom or private MCP servers connected (for example, a private codebase RAG, Google Docs, Confluence, Notion, or Jira/Linear):
- Query them only when helpful to explain **cross-repo callers / blast radius**, **architecture RFCs**, or **ticket rationale** behind the diff.
- Weave the key insight naturally into `explanation` and `narration`.
- Attach grounded citations in the optional `references` array on the relevant step (`{ "label", "source", "url?" }`).
- If no external MCP/RAG tools are connected, skip this silently and omit `references`.

## Step 3: Write `/tmp/wthdic_walkthrough.json`

You can inspect the live JSON Schema at any time by running `wthdic schema`.

The JSON payload MUST conform strictly to this schema (no extra keys):

```json
{
  "title": "Short summary of the overall change set",
  "diagram": {
    "nodes": [
      {
        "id": "config",
        "label": "Rate Limit Config",
        "file_hint": "src/config/settings.py"
      }
    ],
    "edges": [
      {
        "from": "config",
        "to": "store",
        "label": "limits"
      }
    ]
  },
  "steps": [
    {
      "id": 1,
      "title": "Concise headline for this step",
      "active_node": "config",
      "file_path": "src/config/settings.py",
      "diff_hunk": "--- a/src/config/settings.py\n+++ b/src/config/settings.py\n@@ -10,3 +10,6 @@\n+    rate_limit_requests: int = 120",
      "explanation": [
        "Adds configurable request quota per rolling window.",
        "Allows tuning limits via environment variables without redeploys."
      ],
      "narration": "First, we added configurable rate limit settings so operators can adjust request quotas without redeploying.",
      "references": [
        {
          "label": "API Rate Limiting RFC (Section 3)",
          "source": "Google Docs",
          "url": "https://docs.google.com/document/d/example"
        }
      ]
    }
  ]
}
```

*(The `references` field is optional — omit it or use `[]` when no external docs/RAG context is used.)*

Validation rules to double-check before writing:
- Every `diagram.nodes[].id` is unique.
- Every `diagram.edges[].from` and `to` matches a `diagram.nodes[].id`.
- Every `steps[].active_node` matches a `diagram.nodes[].id`.
- No unrecognized fields exist anywhere in the JSON object.

Write the JSON file to `/tmp/wthdic_walkthrough.json`.

## Step 4: Launch the Interactive Terminal Walkthrough

Run `wthdic` directly in the user's terminal:

```bash
wthdic play /tmp/wthdic_walkthrough.json
```

- Pass `--no-voice` if the user asked for silent mode or is in a headless/muted session.
- Pass `--auto` if the user wants hands-free auto-advance through the steps.
- If `wthdic play` exits with a validation error (exit code `2`), read the reported field error, fix `/tmp/wthdic_walkthrough.json`, and re-run.

After the user exits `wthdic` (pressing `q`), their terminal scrollback is cleanly restored.
