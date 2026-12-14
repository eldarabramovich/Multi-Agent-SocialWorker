# ספריית ההשראה של אמן: כיתובים שהאמן בחר בעצמו, עם תג, הערה ושיפוט "זה אני / לא אני".
# זה הבסיס ל-RAG: בשלב הבא נשלוף מכאן את הדוגמאות הכי דומות לסרטון הנוכחי.
# נשמר כ-JSONL (שורת JSON לכל כיתוב) ב-data/artists/<id>/references.jsonl.
# data/ פרטי: לא מעלים לריפו ציבורי טקסטים של אנשים אחרים.
import json
import uuid

from core.artists import ARTISTS_DIR
from core.logger import now

TAGS = ["cover", "jam", "gear", "other"]
VERDICTS = ["me", "not_me"]  # None = עוד לא שפטת
EDITABLE = {"tag", "note", "verdict", "removed"}


def _path(artist_id):
    return ARTISTS_DIR / artist_id / "references.jsonl"


def load_references(artist_id, include_removed=False):
    path = _path(artist_id)
    if not path.exists():
        return []
    refs = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    # עיקרון 3: לא מוחקים, מסמנים. כיתוב שהוסר נשאר בקובץ עם removed=True
    return refs if include_removed else [r for r in refs if not r.get("removed")]


def _save_all(artist_id, refs):
    path = _path(artist_id)
    tmp = path.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in refs), encoding="utf-8")
    tmp.replace(path)  # החלפה אטומית: אם התהליך נופל באמצע, הקובץ הישן נשאר שלם


def add_reference(artist_id, text, tag="other", note="", source=""):
    """מוסיף כיתוב. מחזיר את הרשומה, או None אם הכיתוב כבר קיים בספרייה."""
    text = text.strip()
    if not text:
        raise ValueError("empty caption")
    if tag not in TAGS:
        raise ValueError(f"tag must be one of {TAGS}")
    refs = load_references(artist_id, include_removed=True)
    if any(r["text"] == text and not r.get("removed") for r in refs):
        return None
    ref = {
        "id": uuid.uuid4().hex[:8],
        "created_at": now(),
        "text": text,
        "tag": tag,
        "note": note.strip(),
        "source": source.strip(),
        "verdict": None,
        "removed": False,
    }
    refs.append(ref)
    _save_all(artist_id, refs)
    return ref


def update_reference(artist_id, ref_id, **changes):
    bad = set(changes) - EDITABLE
    if bad:
        raise ValueError(f"cannot edit {bad}")
    if changes.get("tag") is not None and changes["tag"] not in TAGS:
        raise ValueError(f"tag must be one of {TAGS}")
    if changes.get("verdict") not in (None, *VERDICTS):
        raise ValueError(f"verdict must be one of {VERDICTS} or None")
    refs = load_references(artist_id, include_removed=True)
    for r in refs:
        if r["id"] == ref_id:
            r.update(changes)
            _save_all(artist_id, refs)
            return r
    raise KeyError(ref_id)


def split_bulk(raw):
    """הדבקה של הרבה כיתובים בבת אחת: מפרידים ביניהם בשורה של ---"""
    parts, current = [], []
    for line in raw.splitlines():
        if line.strip() == "---":
            parts.append("\n".join(current))
            current = []
        else:
            current.append(line)
    parts.append("\n".join(current))
    return [p.strip() for p in parts if p.strip()]