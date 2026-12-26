import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path


class StorageError(RuntimeError):
    pass


class DuplicateVoteError(RuntimeError):
    pass


class EvaluationNotFoundError(RuntimeError):
    pass


@contextmanager
def _connect(db_path: Path):
    try:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(db_path), timeout=10.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
    except sqlite3.Error as exc:
        raise StorageError("Database connection failed") from exc
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        yield conn
    except sqlite3.Error as exc:
        raise StorageError("Database operation failed") from exc
    finally:
        conn.close()


def init_db(db_path: Path) -> None:
    with _connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS rate_limits (
                window_key TEXT NOT NULL,
                scope TEXT NOT NULL,
                count INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (window_key, scope)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS evaluations (
                evaluation_id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                output_lang TEXT NOT NULL,
                doc_lang TEXT NOT NULL,
                model_a TEXT NOT NULL,
                model_b TEXT,
                voice_a TEXT,
                voice_b TEXT,
                summary TEXT,
                voted INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS feedback_votes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                evaluation_id TEXT UNIQUE NOT NULL,
                created_at TEXT NOT NULL,
                output_lang TEXT NOT NULL,
                doc_lang TEXT NOT NULL,
                model_a TEXT NOT NULL,
                model_b TEXT NOT NULL,
                voice_a TEXT,
                voice_b TEXT,
                winner TEXT NOT NULL,
                caught_json TEXT NOT NULL,
                ratings_json TEXT NOT NULL,
                comment TEXT NOT NULL,
                script TEXT
            )
            """
        )


def consume_rate_limit(
    db_path: Path, window_key: str, checks: list[tuple[str, int]]
) -> str | None:
    init_db(db_path)
    with _connect(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            for scope, limit in checks:
                row = conn.execute(
                    "SELECT count FROM rate_limits WHERE window_key = ? AND scope = ?",
                    (window_key, scope),
                ).fetchone()
                current = int(row["count"]) if row else 0
                if current >= limit:
                    conn.execute("ROLLBACK")
                    return scope
            for scope, _ in checks:
                conn.execute(
                    """
                    INSERT INTO rate_limits (window_key, scope, count)
                    VALUES (?, ?, 1)
                    ON CONFLICT(window_key, scope) DO UPDATE SET count = count + 1
                    """,
                    (window_key, scope),
                )
            conn.execute("COMMIT")
            return None
        except Exception:
            conn.execute("ROLLBACK")
            raise


def create_evaluation(
    db_path: Path,
    *,
    evaluation_id: str,
    created_at: str,
    output_lang: str,
    doc_lang: str,
    models: dict[str, str],
    voices: dict[str, str],
    summary: str,
) -> None:
    init_db(db_path)
    with _connect(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute(
                """
                INSERT INTO evaluations (
                    evaluation_id, created_at, output_lang, doc_lang,
                    model_a, model_b, voice_a, voice_b, summary, voted
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                """,
                (
                    evaluation_id,
                    created_at,
                    output_lang,
                    doc_lang,
                    models["A"],
                    models.get("B"),
                    voices.get("A"),
                    voices.get("B"),
                    summary,
                ),
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise


def update_evaluation_summary(db_path: Path, evaluation_id: str, summary: str) -> None:
    init_db(db_path)
    with _connect(db_path) as conn:
        conn.execute(
            "UPDATE evaluations SET summary = ? WHERE evaluation_id = ? AND voted = 0",
            (summary, evaluation_id),
        )


def delete_evaluation(db_path: Path, evaluation_id: str) -> bool:
    init_db(db_path)
    with _connect(db_path) as conn:
        cur = conn.execute(
            "DELETE FROM evaluations WHERE evaluation_id = ? AND voted = 0",
            (evaluation_id,),
        )
        if cur.rowcount > 0:
            return True
        # Scrub stored summary even if already voted
        cur2 = conn.execute(
            "UPDATE evaluations SET summary = NULL WHERE evaluation_id = ?",
            (evaluation_id,),
        )
        return cur2.rowcount > 0


def get_evaluation(db_path: Path, evaluation_id: str) -> dict | None:
    init_db(db_path)
    with _connect(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM evaluations WHERE evaluation_id = ?",
            (evaluation_id,),
        ).fetchone()
        return dict(row) if row else None


def record_vote(
    db_path: Path,
    *,
    evaluation_id: str,
    created_at: str,
    winner: str,
    caught: dict,
    ratings: dict,
    comment: str,
    share_script: bool,
    allowed_models: set[str],
    allowed_languages: set[str],
) -> dict[str, str]:
    init_db(db_path)
    with _connect(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            ev = conn.execute(
                "SELECT * FROM evaluations WHERE evaluation_id = ?",
                (evaluation_id,),
            ).fetchone()
            if not ev:
                conn.execute("ROLLBACK")
                raise EvaluationNotFoundError("Scan the bill again.")
            if int(ev["voted"]) != 0:
                conn.execute("ROLLBACK")
                raise DuplicateVoteError("You've already voted on this bill.")
            if not ev["model_b"]:
                conn.execute("ROLLBACK")
                raise KeyError("Voice comparison is disabled.")

            out_lang = ev["output_lang"]
            model_a, model_b = ev["model_a"], ev["model_b"]
            if (
                out_lang not in allowed_languages
                or model_a not in allowed_models
                or model_b not in allowed_models
            ):
                conn.execute("ROLLBACK")
                raise ValueError("Invalid evaluation model or language configuration.")

            upd = conn.execute(
                "UPDATE evaluations SET voted = 1 WHERE evaluation_id = ? AND voted = 0",
                (evaluation_id,),
            )
            if upd.rowcount != 1:
                conn.execute("ROLLBACK")
                raise DuplicateVoteError("You've already voted on this bill.")

            script_val = ev["summary"] if share_script else None
            conn.execute(
                """
                INSERT INTO feedback_votes (
                    evaluation_id, created_at, output_lang, doc_lang,
                    model_a, model_b, voice_a, voice_b, winner,
                    caught_json, ratings_json, comment, script
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    evaluation_id,
                    created_at,
                    out_lang,
                    ev["doc_lang"],
                    model_a,
                    model_b,
                    ev["voice_a"],
                    ev["voice_b"],
                    winner,
                    json.dumps(caught, ensure_ascii=False),
                    json.dumps(ratings, ensure_ascii=False),
                    comment,
                    script_val,
                ),
            )
            conn.execute("COMMIT")
            return {"A": model_a, "B": model_b}
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise


def list_votes(db_path: Path) -> list[dict]:
    init_db(db_path)
    with _connect(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM feedback_votes ORDER BY id ASC"
        ).fetchall()
    out = []
    for r in rows:
        out.append(
            {
                "evaluation_id": r["evaluation_id"],
                "created_at": r["created_at"],
                "lang": r["output_lang"],
                "document_language": r["doc_lang"],
                "models": {"A": r["model_a"], "B": r["model_b"]},
                "voices": {"A": r["voice_a"], "B": r["voice_b"]},
                "winner": r["winner"],
                "caught": json.loads(r["caught_json"]),
                "ratings": json.loads(r["ratings_json"]),
                "comment": r["comment"],
                "script": r["script"],
            }
        )
    return out
