"""בדיקה של חוקר השירים על רשימת שירים, לפני שמחברים אותו לבוט.

    python -m scripts.research_songs eldar              כל השירים ב-research_test.txt
    python -m scripts.research_songs eldar --fresh      בלי cache (חוקר מחדש, עולה כסף)

הרשימה: data/artists/<artist>/research_test.txt, שורה לכל שיר, בפורמט של פוסטי האימון:
    קאבר בס ל-Pull Me Under של Dream Theater

פלט: טבלה במסך ו-CSV ב-outputs/ עם כל העובדות והמקורות, לבדיקה ידנית:
האם העובדה נכונה? האם היא מעניינת מי שמנגן את השיר? (את זה רק האמן יכול לשפוט)
"""
import csv
import sys
from datetime import datetime
from pathlib import Path

from agents.song_researcher import get_song_card, parse_topic
from core.utils import output_path


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) != 1:
        print("usage: python -m scripts.research_songs <artist_id> [--fresh]")
        sys.exit(1)
    artist_id = args[0]
    fresh = "--fresh" in sys.argv
    path = Path(f"data/artists/{artist_id}/research_test.txt")
    topics = [l.strip() for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]

    rows, totals = [], {"kept": 0, "dropped": 0, "empty": 0, "failed": 0}
    for i, topic in enumerate(topics, 1):
        parsed = parse_topic(topic)
        if parsed is None:
            print(f"[{i}/{len(topics)}] skip (not 'קאבר ל-X של Y'): {topic}")
            continue
        song, artist = parsed
        print(f"[{i}/{len(topics)}] {song} - {artist}")
        card = get_song_card(song, artist, artist_id=artist_id, fresh=fresh)
        if card is None:
            totals["failed"] += 1
            rows.append({"song": song, "artist": artist, "status": "failed"})
            continue
        kept, dropped = card["facts"], card.get("dropped", [])
        totals["kept"] += len(kept)
        totals["dropped"] += len(dropped)
        totals["empty"] += not kept
        base = {"song": song, "artist": artist, "bassist": card.get("bassist"),
                "tuning": card.get("tuning"), "mood": card.get("mood"),
                "album": card.get("album"), "year": card.get("year")}
        for f in kept:
            rows.append({**base, "status": "kept", "kind": f.get("kind"), "fact": f["fact"], "source": f["source"]})
        for d in dropped:
            rows.append({**base, "status": f"dropped:{d['why']}", "fact": d["fact"]})
        if not kept and not dropped:
            rows.append({**base, "status": "no_facts", "fact": card.get("notes")})
        print(f"    kept {len(kept)} · dropped {len(dropped)} · bassist: {card.get('bassist')} · mood: {card.get('mood')}")

    all_facts = totals["kept"] + totals["dropped"]
    print("\n--- summary ---")
    print(f"songs: {len(topics)} · failed: {totals['failed']} · no facts kept: {totals['empty']}")
    print(f"facts kept: {totals['kept']} · dropped: {totals['dropped']}"
          + (f" ({totals['dropped'] / all_facts:.0%} of what the model returned)" if all_facts else ""))

    out = output_path(f"research_{artist_id}_{datetime.now():%Y%m%d-%H%M}.csv")
    fields = ["song", "artist", "status", "kind", "fact", "source", "bassist", "tuning", "mood", "album", "year"]
    with open(out, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    print(f"\nSaved {out}  (open in Excel, mark each kept fact: correct? interesting?)")


if __name__ == "__main__":
    main()