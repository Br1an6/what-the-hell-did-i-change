---
name: wthdic
description: >-
  Turn large or multi-file git diffs into an interactive, animated, voice-narrated
  terminal walkthrough using the `wthdic` TUI player. Use this skill whenever the
  user asks "what the hell did I change?", "what did I change?", "walk me through
  my diff", "walk me through commit <sha>", "what changed compared to main?", or
  wants a visual guided tour of working-tree changes, a specific commit, or a branch diff.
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
   - **Staged changes**: `git diff --staged`
   - **Unstaged changes**: `git diff`
   - **Single commit ID** (e.g., `a1b2c3d` or `HEAD~2`): `git show <commit_sha>` (shows the exact patch introduced by that commit, including root/merge commits; do **not** run `git diff <commit_sha>` alone since that diffs against the working tree)
   - **Branch comparison / PR review** (e.g., "compare against `main`"): `git diff <base_branch>...HEAD` (triple-dot `...` isolates changes introduced on the current branch since diverging from `<base_branch>`; also check `git status --short` if the user wants uncommitted changes included)
   - **Explicit commit range** (e.g., `abc123..def456` or `HEAD~3..HEAD`): `git diff <range>`
   - **Default (no target specified)**:
     - If there are unstaged and/or staged changes, run `git diff HEAD` to capture all working-tree changes against `HEAD`. (Also inspect newly created untracked files via `git status --short` and include relevant excerpts if they are part of the feature.)
     - If the working tree is clean, fall back to the most recent commit: `git show HEAD`.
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
- Write `explanation` as **2–4 crisp, plain-English bullet points** (JSON array of strings) explaining *what* changed and *why*. Write like a helpful teammate — avoid dense jargon when simpler words are clearer.
- Include an optional **`example`** (1–2 short sentences) on steps where logic, state, or data flow changes: walk through a **concrete input → what happens → output** trace so the change clicks immediately (e.g., *"Say Alice calls `/v1/items` 3 times in 10s with a limit of 2: calls 1 and 2 return 200, call 3 gets 429 Retry-After: 60, while `/health` still passes."*). Omit `example` on trivial boilerplate steps.
- Write `narration` as **1–3 conversational sentences** tailored for text-to-speech:
  - Keep it friendly, clear, and easy to follow out loud — weave in the concrete example intuition when helpful.
  - Avoid raw file paths (`src/api/middleware.py`), backticks, underscores, or awkward symbols.
  - Say natural phrases like *"In the middleware layer, we check each caller's API key against Redis. Once they hit the limit, the very next call gets a four twenty nine with a Retry After header, while health checks still go right through."*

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
      "example": "Setting API_RATE_LIMIT_REQUESTS=60 in staging cuts the default 120 req/min cap in half with no code change.",
      "narration": "First, we added configurable rate limit settings so operators can adjust request quotas through environment variables without redeploying.",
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

*(Both `example` and `references` are optional — omit them when not needed.)*

Validation rules to double-check before writing:
- Every `diagram.nodes[].id` is unique.
- Every `diagram.edges[].from` and `to` matches a `diagram.nodes[].id`.
- Every `steps[].active_node` matches a `diagram.nodes[].id`.
- No unrecognized fields exist anywhere in the JSON object.

Write the JSON file to `/tmp/wthdic_walkthrough.json`.

## Step 4: Validate and Launch the Interactive Terminal Walkthrough

1. Always validate the generated JSON first so schema mistakes are caught immediately:
   ```bash
   wthdic validate /tmp/wthdic_walkthrough.json
   ```
   If `wthdic validate` exits with code `2`, read the reported field error, fix `/tmp/wthdic_walkthrough.json`, and re-validate.

2. Launch the TUI:
   - **If inside `tmux`** (`$TMUX` is set), open a floating popup directly over the user's current terminal (works on Linux, macOS, WSL, and SSH):
     ```bash
     if [ -n "$TMUX" ]; then
       tmux display-popup -E -w 92% -h 88% "wthdic play /tmp/wthdic_walkthrough.json"
     fi
     ```
     *(Pass `--no-voice` or `--auto` inside the quoted command if the user asked for silent or hands-free mode.)*
   - **If outside `tmux`** (or if `tmux display-popup` is unavailable on an older tmux version): do **not** run `wthdic play` inside a non-TTY piped agent shell tool, because interactive TUI keypresses require a real terminal. Instead, tell the user the walkthrough is ready and give them the short one-liner:
     ```bash
     wthdic play
     ```
     (`wthdic play` automatically loads `/tmp/wthdic_walkthrough.json` by default.)

After the user exits `wthdic` (pressing `q`), their terminal scrollback (or `tmux` pane) is cleanly restored.
