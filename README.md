# BandMate AI

![tests](https://github.com/eldarabramovich/Multi-Agent-SocialWorker/actions/workflows/tests.yml/badge.svg)

A multi-agent system that writes Instagram captions in a musician's own voice.
Agents draft and review; the artist approves every post from Telegram, and the system learns from those decisions.

Built with Python, LangGraph and Claude. The first real user is a bass player who posts covers (metalcore and prog).

## How it works

```mermaid
flowchart LR
    T[Topic from Telegram] --> M[memory<br/>artist's past decisions]
    M --> R[song researcher<br/>facts with sources]
    R --> C[copywriter<br/>3 versions, 3 angles]
    C --> K{rules checked<br/>in code}
    K -- broken --> C
    K --> Q[critic<br/>rubric 1-5]
    Q --> H[artist in Telegram<br/>approve / edit / reject]
    H -- reject + reason --> C
    H -- approve --> P[publish to Instagram]
```

- **Human in the loop.** Nothing is published without the artist's approval. The graph stops with a LangGraph `interrupt`, saves its state in a checkpoint, and resumes when the artist answers, even days later.
- **Memory instead of fine-tuning.** Approvals, edits and rejection reasons go into the copywriter's prompt. Cheap, transparent, and it updates immediately.
- **Code decides, not the model.** Hard rules (no calls to action, no invented details, at most 5 hashtags) are checked in code after the copywriter, with one fix round. A rule in a prompt is a request, not enforcement.
- **Facts the artist picks.** The song researcher searches the web for what happens in the song itself. A fact is kept only if its source actually came back from the search, and the artist picks one in Telegram before it reaches a post.

## Results

| What | Before | After |
|---|---|---|
| Artist approves the first version | 53% (30 runs) | 81-90% (21 runs) |
| Fixed test set (12 topics, 36 versions) | 29/36 | 36/36 |
| First drafts that need a rule fix | 9 of 12 | 1-4 of 12 |
| Posts written around a researched fact | | 5 of 5 approved |

Things that did **not** work are measured too. Retrieving examples from similar songs (RAG v1) gave 2.5 vs 2.3 drafts needing a fix, so it was not turned on. The full log of findings and decisions is in [`decisions/`](decisions/).

## Project layout

| Folder | What's inside |
|---|---|
| `agents/` | copywriter, critic, song researcher, trend researcher |
| `core/` | rules enforced in code, memory, logging, Instagram publishing |
| `bot/` | Telegram bot: approve, edit, reject, practice mode |
| `dashboard/` | Streamlit: runs, cost, critic scores, publishing |
| `scripts/` | golden set, critic calibration, researcher batch check |
| `tests/` | unit, mocked and integration tests (pytest) |
| `decisions/` | ADRs: one file per design decision and why |

## Running it

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows. On macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

Create a `.env` file (never committed) with `ANTHROPIC_API_KEY`, `TELEGRAM_BOT_TOKEN` and `TELEGRAM_ALLOWED_CHAT_IDS`.
Instagram publishing also needs the account token, user ID and `CLOUDINARY_URL`.

```bash
python -m bot.main                       # the Telegram bot
streamlit run dashboard/app.py           # the dashboard
python -m scripts.golden_set run <artist>   # the fixed test set (costs about 2 cents)
```

## Tests

```bash
python -m pytest
```

34 tests, no API calls and no network: the model, the web search and Instagram are replaced with mocks, and the graph runs with an in-memory checkpoint. GitHub Actions runs them on every push.