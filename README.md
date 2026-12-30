# BandMate AI

![tests](https://github.com/eldarabramovich/Multi-Agent-SocialWorker/actions/workflows/tests.yml/badge.svg)

A multi-agent system that writes Instagram captions in a musician's own voice.
Agents draft and review; the artist approves every post from Telegram, and the system learns from those decisions.

Built with Python, LangGraph and Claude. Two artists are set up today: a bass player who posts metalcore and prog covers in English, and a Hebrew rapper who posts original music. Same code, different config.

## How it works

```mermaid
flowchart LR
    T[Message in Telegram] --> I[intake<br/>post type + details]
    I -- required detail missing --> T
    I --> M[memory<br/>artist's past decisions]
    P0[Practice mode<br/>cover topic] -. optional .-> S[song researcher<br/>facts with sources,<br/>artist picks one]
    S --> M
    M --> R[trend researcher]
    R --> C[copywriter<br/>3 versions, 3 angles]
    C --> K{rules checked<br/>in code}
    K -- broken, one fix round --> C
    K --> Q[critic<br/>rubric 1-5]
    Q --> H[artist in Telegram<br/>approve / edit / reject]
    H -- reject + reason --> C
    H -- approve --> P[publish or schedule<br/>from the dashboard]
```

- **Human in the loop.** Nothing is published without the artist's approval. The graph stops with a LangGraph `interrupt`, saves its state in a SQLite checkpoint, and resumes when the artist answers, even days later.
- **It asks only for what is missing.** The intake agent reads a free-text message and extracts the post type (cover, release, live, jam, behind the scenes, other) and its details. Code, not the model, decides which required detail is missing.
- **Code decides, not the model.** Hard rules (post language, required details such as the venue and date, at most 5 hashtags, no cover hashtags on a post that isn't a cover, each artist's banned phrases) are checked in code after the copywriter, with one fix round. A rule in a prompt is a request, not enforcement.
- **Memory instead of fine-tuning.** Approvals, edits and rejection reasons go into the copywriter's prompt. Cheap, transparent, and it updates immediately.
- **Facts the artist picks.** In practice mode, one tap sends the song researcher to search the web for facts about the song and the artist's own part in it. A fact is kept only if its source actually came back from the search, and the artist picks one before it reaches a post. It is not connected to regular cover posts yet.

## A new artist is config, not code

- **Onboarding in Telegram or on the web.** Up to 10 questions build the artist's profile. Both channels are thin adapters over the same core, and a contract test checks that the same answers produce the same artist.
- **One-time invite links.** The artist taps a link and their chat is connected: single use, valid for 7 days, and only a hash of the code is stored.
- **Everything per artist.** Role, instrument, language, styles, rules and questions live in `artist.json`. A bass player gets "bass cover", a singer gets "vocal cover".
- **Post language is a hierarchy.** An explicit request beats the post type's language, which beats the artist's default. One tap on a draft switches between Hebrew and English.
- **Artists are kept apart.** In the bot, each artist sees and changes only their own posts. Only the operator sees everything.

## Results

| What | Before | After |
|---|---|---|
| Artist approves the first version | 53% (30 runs) | 81-90% (21 runs) |
| Covers test set: versions that pass every check | 29 of 36 (12 topics) | 45 of 45 (15 topics, latest run) |
| Other post types: versions that pass every check | 24 of 30 | 30 of 30 (latest run) |
| Other post types: first drafts that need a rule fix | 6 of 10 | 0 of 10 (latest run) |

| Check | Result |
|---|---|
| Intake agent, 14 holdout messages it was not tuned on | post type 14/14 |
| Catalog coverage, 137 real posts classified by hand | 88% for small artists, 77% overall |
| Prompt injection red team, 6 attacks | 0 reached a post |

These are small samples. The approval rate comes from one artist, and test set scores move between runs: two runs of the same code on the other post types gave 27 and 30 of 30. The test sets check rules; only the artist can judge the voice.

Things that did **not** work are measured too:

- Retrieving examples from similar songs (RAG v1) gave 2.5 drafts needing a fix, against 2.3 without it, so it was not turned on.
- On the first artist's posts, the critic's score did not predict which ones would be approved. It still scores drafts, but automatic rewrites based on its score are now turned off for both artists.
- The intake agent caught only 1 of 2 explicit language requests in the holdout set. This is still open.

Design decisions are in [`decisions/`](decisions/), the coverage study is in [`docs/coverage_study.md`](docs/coverage_study.md), and the full log of findings is in [`docs/ROADMAP.md`](docs/ROADMAP.md) (all three in Hebrew).

## Project layout

| Folder | What's inside |
|---|---|
| `pipeline.py` | the LangGraph graph: memory, researcher, copywriter, critic, human |
| `agents/` | intake, copywriter, critic, song researcher, trend researcher |
| `core/` | channel-independent logic: post types, rules, onboarding, invites, memory, Instagram publishing |
| `bot/` | Telegram adapter: new posts, approvals, practice mode, onboarding |
| `dashboard/` | Streamlit: runs and cost, insights, live run, publishing, onboarding |
| `data/artists/` | one folder per artist: config and voice profile |
| `scripts/` | evaluation sets, critic calibration, red team, RAG lab |
| `tests/` | unit, contract and integration tests (pytest) |
| `decisions/` | ADRs: one file per design decision and why |
| `docs/` | roadmap, findings log and coverage study |

## Running it

Create a `.env` file (never committed) with `ANTHROPIC_API_KEY`, `TELEGRAM_BOT_TOKEN` and `TELEGRAM_ALLOWED_CHAT_IDS`.
Instagram publishing also needs `CLOUDINARY_URL` and the account's token and user ID, in the variables named in `artist.json`.

**With Docker** (the bot and the dashboard):

```bash
docker compose up -d --build     # or: make up
docker compose logs -f bot       # or: make logs
```

The dashboard is at http://localhost:8501.

**Without Docker:**

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows. On macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

python -m bot.main                       # the Telegram bot
streamlit run dashboard/app.py           # the dashboard
```

Use one way at a time: Telegram allows only one running bot per token.

## Testing and evaluation

```bash
pip install -r requirements-dev.txt
python -m pytest                 # or: make test
python -m ruff check .           # or: make lint
```

**411 tests, no real API calls:** the model, the web search and Instagram are replaced with mocks, and the graph runs with an in-memory checkpoint. On every push, GitHub Actions runs lint and tests, then builds the Docker image and checks that the code loads inside it.

The model's output is measured separately, with real API calls (about 2 cents per run):

```bash
python -m scripts.golden_set run <artist>           # captions for covers
python -m scripts.golden_types <artist>             # captions for every other post type
python -m scripts.eval_intake <artist> --holdout    # the intake agent, on messages it was not tuned on
python -m scripts.red_team <artist>                 # prompt injection attacks
```

## Status

Working today: the Telegram bot, the dashboard, onboarding and Instagram publishing, running locally in Docker.
Next: a cloud server, so the bot runs without my computer, and then a web app (PWA) for artists who don't use Telegram.

## License

[MIT](LICENSE)
