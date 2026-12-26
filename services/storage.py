import json
import os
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
                translation_ok INTEGER NOT NULL DEFAULT 1,
                voted INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        # Ensure migration for existing local DBs created before translation_ok existed
        cols = {
            r["name"]
            for r in conn.execute("PRAGMA table_info(evaluations)").fetchall()
        }
        if "translation_ok" not in cols:
            conn.execute(
                "ALTER TABLE evaluations ADD COLUMN translation_ok INTEGER NOT NULL DEFAULT 1"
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
    translation_ok: bool = True,
) -> None:
    init_db(db_path)
    with _connect(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            # Never persist spoken summary text before explicit user retention consent.
            conn.execute(
                """
                INSERT INTO evaluations (
                    evaluation_id, created_at, output_lang, doc_lang,
                    model_a, model_b, voice_a, voice_b, summary, translation_ok, voted
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, 0)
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
                    1 if translation_ok else 0,
                ),
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise


def update_evaluation_state(
    db_path: Path,
    evaluation_id: str,
    *,
    translation_ok: bool = True,
    voices: dict[str, str] | None = None,
) -> None:
    init_db(db_path)
    with _connect(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            if voices is not None:
                conn.execute(
                    """
                    UPDATE evaluations
                    SET summary = NULL, translation_ok = ?, voice_a = ?, voice_b = ?
                    WHERE evaluation_id = ? AND voted = 0
                    """,
                    (
                        1 if translation_ok else 0,
                        voices.get("A"),
                        voices.get("B"),
                        evaluation_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    UPDATE evaluations
                    SET summary = NULL, translation_ok = ?
                    WHERE evaluation_id = ? AND voted = 0
                    """,
                    (1 if translation_ok else 0, evaluation_id),
                )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise


def delete_evaluation(db_path: Path, evaluation_id: str) -> bool:
    init_db(db_path)
    with _connect(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            cur_del = conn.execute(
                "DELETE FROM evaluations WHERE evaluation_id = ? AND voted = 0",
                (evaluation_id,),
            )
            if cur_del.rowcount > 0:
                conn.execute("COMMIT")
                return True

            cur_ev = conn.execute(
                "UPDATE evaluations SET summary = NULL WHERE evaluation_id = ?",
                (evaluation_id,),
            )
            cur_fb = conn.execute(
                "UPDATE feedback_votes SET script = NULL WHERE evaluation_id = ?",
                (evaluation_id,),
            )
            conn.execute("COMMIT")
            return (cur_ev.rowcount + cur_fb.rowcount) > 0
        except Exception:
            conn.execute("ROLLBACK")
            raise


def scrub_jsonl_script(log_path: Path, evaluation_id: str) -> bool:
    if not log_path.exists():
        return False
    try:
        raw_lines = log_path.read_text(encoding="utf-8").splitlines()
        changed = False
        kept: list[str] = []
        for line in raw_lines:
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                kept.append(line)
                continue
            if isinstance(rec, dict) and rec.get("evaluation_id") == evaluation_id:
                if "script" in rec:
                    rec = {k: v for k, v in rec.items() if k != "script"}
                    changed = True
            kept.append(json.dumps(rec, ensure_ascii=False))
        if changed:
            tmp_path = log_path.with_name(f"{log_path.name}.tmp")
            payload = ("\n".join(kept) + "\n") if kept else ""
            tmp_path.write_text(payload, encoding="utf-8")
            os.replace(tmp_path, log_path)
        return changed
    except OSError as exc:
        raise StorageError("Failed to scrub legacy JSONL log") from exc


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
    consented_script: str | None = None,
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
            if int(ev["translation_ok"] if "translation_ok" in ev.keys() else 1) == 0:
                conn.execute("ROLLBACK")
                raise ValueError(
                    "Voice evaluation is unavailable while fallback language audio is active. Retry translation first."
                )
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

            script_val = (
                consented_script.strip()[:900]
                if isinstance(consented_script, str) and consented_script.strip()
                else None
            )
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
