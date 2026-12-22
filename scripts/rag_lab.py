"""RAG lab: משווים שתי שיטות שליפה, ומודדים רק את השליפה (בלי מודל שכותב).

השאלה: בהינתן פוסט שהאמן אישר, האם השיטה מוצאת את העובדה שהפוסט נכתב סביבה?
  - שאילתה (query): הטקסט של פוסט מאושר שנכתב סביב עובדה מהמחקר
  - הקורפוס: כל העובדות בכל כרטיסי השירים (data/song_cache/), כל עובדה היא "chunk"
  - התשובה הנכונה: העובדה שהאמן בחר לאותו פוסט. ידועה מראש, אז אין צורך בסימון ידני

שתי שיטות:
  1. BM25: מחפש מילים זהות. כתוב כאן ביד, כ-20 שורות, כדי להבין מה הוא עושה
  2. Embeddings: הופך כל טקסט לווקטור של משמעות, ומחפש את הקרוב ביותר (cosine)

המדדים:
  - Recall@k: באיזה אחוז מהשאילתות התשובה הנכונה נמצאת ב-k התוצאות הראשונות
  - MRR: ממוצע של 1/המקום של התשובה הנכונה. 1.0 = תמיד ראשונה, 0.5 = בממוצע שנייה

הרצה:
  python -m scripts.rag_lab eldar
  embeddings דורש פעם אחת:  pip install sentence-transformers   (מוריד מודל קטן, כ-90MB)
"""
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

from core.memory import _decisions
from core.rules import FACT_MARK

CACHE_DIR = Path("data/song_cache")
KS = (1, 3, 5)
STOP = {"the", "a", "an", "and", "of", "to", "in", "on", "with", "is", "it", "its", "this", "that",
        "by", "for", "as", "at", "from", "bass", "cover", "song"}


def tokens(text):
    return [w for w in re.findall(r"[a-z0-9']+", text.lower()) if w not in STOP]


# ---------- הנתונים ----------

def load_corpus():
    """כל עובדה בכל כרטיס היא מסמך אחד. שומרים גם את שם השיר, כדי לראות על מה טעינו"""
    docs = []
    for path in sorted(CACHE_DIR.glob("*.json")):
        card = json.loads(path.read_text(encoding="utf-8"))
        for f in card.get("facts", []):
            docs.append({"text": f["fact"], "song": f"{card.get('song')} - {card.get('artist')}"})
    return docs


def load_queries(artist_id, corpus):
    """פוסטים מאושרים שנכתבו סביב עובדה מהמחקר. התשובה הנכונה: העובדה שבנושא"""
    texts = [d["text"] for d in corpus]
    queries = []
    for d in _decisions(artist_id, limit_runs=500):
        song = d.get("_song") or ""
        if d.get("decision") not in ("approved", "edited") or FACT_MARK not in song or not d.get("text"):
            continue
        fact = song.split(FACT_MARK, 1)[1].strip()
        if fact in texts:
            queries.append({"query": d["text"], "answer": texts.index(fact)})
    return queries


# ---------- שיטה 1: BM25, כתוב ביד ----------

class BM25:
    """הנוסחה של BM25, בפשטות: מילה נדירה שמופיעה במסמך שווה הרבה (IDF),
    חזרה על אותה מילה עוזרת אבל עם תקרה (k1), ומסמך ארוך לא מקבל יתרון רק כי הוא ארוך (b)"""

    def __init__(self, texts, k1=1.5, b=0.75):
        self.docs = [tokens(t) for t in texts]
        self.k1, self.b = k1, b
        self.avg_len = sum(map(len, self.docs)) / len(self.docs)
        n = len(self.docs)
        df = Counter(w for d in self.docs for w in set(d))
        self.idf = {w: math.log(1 + (n - c + 0.5) / (c + 0.5)) for w, c in df.items()}

    def scores(self, query):
        q = tokens(query)
        out = []
        for d in self.docs:
            tf = Counter(d)
            norm = self.k1 * (1 - self.b + self.b * len(d) / self.avg_len)
            out.append(sum(self.idf.get(w, 0) * tf[w] * (self.k1 + 1) / (tf[w] + norm) for w in q if w in tf))
        return out


# ---------- שיטה 2: embeddings ----------

class Embeddings:
    MODEL = "all-MiniLM-L6-v2"  # מודל קטן ומהיר, רץ על המחשב בלי GPU ובלי API

    def __init__(self, texts):
        from sentence_transformers import SentenceTransformer
        self.model = SentenceTransformer(self.MODEL)
        # normalize: וקטורים באורך 1, ואז cosine similarity = מכפלה סקלרית
        self.vectors = self.model.encode(texts, normalize_embeddings=True)

    def scores(self, query):
        q = self.model.encode([query], normalize_embeddings=True)[0]
        return (self.vectors @ q).tolist()


# ---------- המדידה ----------

def rank_of_answer(scores, answer):
    """המקום של התשובה הנכונה (1 = ראשונה). תיקו נספר לרעת התשובה, כדי לא לנפח את התוצאה"""
    return 1 + sum(s >= scores[answer] for i, s in enumerate(scores) if i != answer)


def evaluate(name, method, queries, corpus):
    ranks = [rank_of_answer(method.scores(q["query"]), q["answer"]) for q in queries]
    recall = {k: sum(r <= k for r in ranks) / len(ranks) for k in KS}
    mrr = sum(1 / r for r in ranks) / len(ranks)
    print(f"{name:<11}" + "".join(f"  R@{k}: {recall[k]:>4.0%}" for k in KS) + f"  MRR: {mrr:.2f}")
    return ranks


def main():
    if len(sys.argv) != 2:
        print("usage: python -m scripts.rag_lab <artist_id>")
        sys.exit(1)
    corpus = load_corpus()
    queries = load_queries(sys.argv[1], corpus)
    if not queries:
        print("No approved posts written around a researched fact. Do a few /practice with 🔎 first.")
        return
    print(f"corpus: {len(corpus)} facts from {len(list(CACHE_DIR.glob('*.json')))} songs · queries: {len(queries)}\n")

    texts = [d["text"] for d in corpus]
    results = {"BM25": evaluate("BM25", BM25(texts), queries, corpus)}
    try:
        results["Embeddings"] = evaluate("Embeddings", Embeddings(texts), queries, corpus)
    except ImportError:
        print("Embeddings  skipped: pip install sentence-transformers")

    # הכי מלמד: איפה השיטות לא מסכימות. שם רואים מה כל אחת מבינה
    if len(results) == 2:
        print("\nWhere they disagree (rank of the right fact):")
        for q, a, b in zip(queries, results["BM25"], results["Embeddings"]):
            if a != b:
                print(f"  BM25 #{a} · Embeddings #{b} · {corpus[q['answer']]['song']}: {q['query'][:70]}...")


if __name__ == "__main__":
    main()