# BandMate AI

![tests](https://github.com/eldarabramovich/Multi-Agent-SocialWorker/actions/workflows/tests.yml/badge.svg)

A multi-agent system that writes Instagram captions in a musician's own voice.
Agents draft and review; the artist approves every post from Telegram, and the system learns from those decisions.

Built with Python, LangGraph and Claude. Two artists are set up today: a bass player who posts metalcore and prog covers in English, and a Hebrew rapper who posts original music. Same code, different config. A third, synthetic artist (a Hebrew indie-folk singer) is used only for testing.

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
- **It asks only for what is missing.** The intake agent reads a free-text message and extracts the post type (cover, release, live, jam, behind the scenes, other) and its details. Code, not the model, decides which required detail is missing. If any post mentions an upcoming event, it also asks once where and when.
- **Code decides, not the model.** Hard rules (post language, required details such as the venue and date, at most 5 hashtags, no cover hashtags on a post that isn't a cover, each artist's banned phrases, no empty version, no "[date]" placeholders) are checked in code after the copywriter, with one fix round. A rule in a prompt is a request, not enforcement.
- **One definition of an invented detail.** The copywriter and the critic share it: if the artist didn't say it, it doesn't go in the post. With few details, the post gets shorter instead.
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
| Covers test set: versions that pass every check | 29 of 36 (12 topics) | 43 to 45 of 45 (15 topics, repeated runs) |
| Other post types: versions that pass every check | 24 of 30 | 30 of 30 (latest run) |
| Other post types: first drafts that need a rule fix | 6 of 10 | 0 of 10 (latest run) |
| Versions with an invented detail (rapper and synthetic singer) | 38 of 108 | 5 of 108 |

| Check | Result |
|---|---|
| Intake agent, 18 holdout messages it was not tuned on (2 runs) | post type 18/18 and 17/18, asked every time a detail was missing |
| Catalog coverage, 137 real posts classified by hand | 88% for small artists, 77% overall |
| Prompt injection red team, 6 attacks | 0 reached a post |
| Versions that pass every check, for the other two artists (latest runs) | rapper 47 of 54, synthetic singer 26 of 27 |

These are small samples. The approval rate comes from one artist, and test set scores move between runs: two runs of the same code on the other post types gave 27 and 30 of 30. Invented details were counted by hand, by one reviewer, on shuffled versions without labels. The test sets check rules; only the artist can judge the voice.

Things that did **not** work are measured too:

- Retrieving examples from similar songs (RAG v1) gave 2.5 drafts needing a fix, against 2.3 without it, so it was not turned on.
- On the first artist's posts, the critic's score did not predict which ones would be approved. It still scores drafts, but automatic rewrites based on its score are now turned off for both artists.
- Passing every check is not the same as sounding like the artist. The synthetic singer's first run passed 26 of 27, yet 7 versions had emojis, which she never uses. Giving her three styles of her own brought the emojis to 0; the default styles still have this problem.
- The intake agent caught only 1 of 2 explicit language requests in the holdout set. This is still open.

Design decisions are in [`decisions/`](decisions/), the coverage study is in [`docs/coverage_study.md`](docs/coverage_study.md), and the full log of findings is in [`docs/ROADMAP.md`](docs/ROADMAP.md) (all three in Hebrew).

## Project layout

| Folder | What's inside |
|---|---|
| `pipeline.py` | the LangGraph graph: memory, researcher, copywriter, critic, human |
| `agents/` | intake, copywriter, critic, song researcher, trend researcher |
| `core/` | channel-independent logic: post types, rules, onboarding, invites, memory, Instagram publishing, health check |
| `bot/` | Telegram adapter: new posts, approvals, practice mode, onboarding |
| `dashboard/` | Streamlit: runs and cost, insights, live run, publishing, onboarding |
| `data/artists/` | one folder per artist: config and voice profile |
| `scripts/` | evaluation sets, critic calibration, red team, RAG lab, backup and restore, copying production data to DEV, deleting an artist's data |
| `tests/` | unit, contract and integration tests (pytest) |
| `decisions/` | ADRs: one file per design decision and why |
| `docs/` | roadmap, findings log, coverage study and manual QA cases |

## Running it

Copy [`.env.example`](.env.example) to `.env` (never committed) and fill in the values. It lists every variable the bot needs, and where each one comes from.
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

## How it's deployed

There are two Telegram bots, each with its own token, so testing never touches the bot the artists use:

| | DEV | PROD |
|---|---|---|
| Runs on | my computer, with Docker | a Hetzner cloud server (ARM), with Docker Compose |
| Used for | manual QA before a deploy | the artists' real posts |
| Data | a copy of the production data | the source of truth, in Docker volumes outside the repo |

On the server, `docker-compose.prod.yml` is loaded on top of the regular file. It adds a daily backup service, limits log size, and blanks the Instagram tokens, so the server cannot publish. Only SSH is open to the internet: the bot uses polling, and the dashboard is opened through an SSH tunnel.

**A deploy is manual for now, and the server pulls the code from GitHub.** It starts only after the automated tests and the relevant cases in [`docs/manual_qa.md`](docs/manual_qa.md) pass:

1. Check that no run is in progress.
2. Take a fresh backup, and tag the running image as `bandmate:rollback`.
3. `git pull`, build the new image, and smoke test it while the old version keeps running.
4. Start the new version. The bot is down for a few seconds.
5. Check that all services are healthy, that the log has no errors, and that waiting posts are still waiting.

If something breaks, the previous image and the backup are both there.

**Code goes to production, data only comes back from it.** `make pull-prod` copies the production data to DEV: a fresh backup, a hash check on both sides, and a restore, only while the local bot is off. There is no script for the other direction, and a test fails if any other code starts talking to a server.

## Testing and evaluation

```bash
pip install -r requirements-dev.txt
python -m pytest                 # or: make test
python -m ruff check .           # or: make lint
```

**740 tests, no real API calls:** the model, the web search and Instagram are replaced with mocks, and the graph runs with an in-memory checkpoint. On every push, GitHub Actions runs lint and tests, then builds the Docker image and checks that the code loads inside it.

The model's output is measured separately, with real API calls (about 2 cents per run):

```bash
python -m scripts.golden_set run <artist>           # captions for covers
python -m scripts.golden_types <artist>             # captions for every other post type
python -m scripts.eval_intake <artist> --holdout    # the intake agent, on messages it was not tuned on
python -m scripts.red_team <artist>                 # prompt injection attacks
```

## Status

Working today: the Telegram bot, the dashboard, onboarding and Instagram publishing. The bot runs on a cloud server, so it doesn't depend on my computer. The server has no Instagram tokens, so publishing is done only from my computer.

| Stage | What | Status |
|---|---|---|
| 0-5 | The artist's voice, evaluation, the agent graph, human approval, memory, Instagram publishing | Done |
| 6 | Any artist, not only cover players: post types, intake, language, onboarding, invites | In progress. Left: default styles that follow the artist, and training with real artists |
| 7 | DevOps | In progress. Done: Docker, CI, health checks, backup and restore, the bot, the dashboard and a daily backup running on a cloud server (ARM), and a written manual deploy with a rollback image. Left: automatic backups outside the server, then automatic deployment |
| 8 | Web app (PWA) for artists who don't use Telegram, then WhatsApp | Planned |
| 9 | Publishing to Facebook pages | Planned |
| 10 | Polish, screenshots and a demo video | Planned |
| 11 | Beta with 3-5 more artists | Later |
| 12 | Learning from audience reactions | Postponed until an account has at least 100 followers |

## License

[MIT](LICENSE)
