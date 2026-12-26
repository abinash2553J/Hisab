import datetime
import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

CONSENT_POLICY_VERSION = 2
PRIVACY_MIGRATION_VERSION = 1
PRIVACY_MIGRATION_NAME = "purge_legacy_unconsented_scripts_v1"


class StorageError(RuntimeError):
    pass


class MigrationError(StorageError):
    pass


class DuplicateVoteError(RuntimeError):
    pass


class AlreadyVotedError(DuplicateVoteError):
    pass


class ConcurrentStateChangeError(RuntimeError):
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
                state_version INTEGER NOT NULL DEFAULT 0,
                voted INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        # Ensure migration for existing local DBs created before translation_ok/state_version existed
        cols = {
            r["name"]
            for r in conn.execute("PRAGMA table_info(evaluations)").fetchall()
        }
        if "translation_ok" not in cols:
            conn.execute(
                "ALTER TABLE evaluations ADD COLUMN translation_ok INTEGER NOT NULL DEFAULT 1"
            )
        if "state_version" not in cols:
            conn.execute(
                "ALTER TABLE evaluations ADD COLUMN state_version INTEGER NOT NULL DEFAULT 0"
            )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                applied_at TEXT NOT NULL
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
                script TEXT,
                consent_policy_version INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        fb_cols = {
            r["name"]
            for r in conn.execute("PRAGMA table_info(feedback_votes)").fetchall()
        }
        if "consent_policy_version" not in fb_cols:
            conn.execute(
                "ALTER TABLE feedback_votes ADD COLUMN consent_policy_version INTEGER NOT NULL DEFAULT 0"
            )


def _migrate_legacy_jsonl(log_path: Path | None) -> bool:
    if log_path is None or not log_path.exists():
        return False
    tmp_path = log_path.with_name(f"{log_path.name}.mig.tmp")
    try:
        raw_text = log_path.read_text(encoding="utf-8")
        raw_lines = raw_text.splitlines()
        changed = False
        cleaned_lines: list[str] = []
        for line in raw_lines:
            stripped = line.strip()
            if not stripped:
                continue
            try:
                rec = json.loads(stripped)
            except ValueError:
                # Drop corrupted non-JSON lines so unparsed legacy text cannot retain scripts.
                changed = True
                continue
            if not isinstance(rec, dict):
                changed = True
                continue
            if "script" in rec and rec.get("consent_policy_version") != CONSENT_POLICY_VERSION:
                rec = {k: v for k, v in rec.items() if k != "script"}
                changed = True
            cleaned_lines.append(json.dumps(rec, ensure_ascii=False))
        if changed:
            payload = ("\n".join(cleaned_lines) + "\n") if cleaned_lines else ""
            tmp_path.write_text(payload, encoding="utf-8")
            os.replace(tmp_path, log_path)
        return changed
    except OSError as exc:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise MigrationError("Failed to migrate legacy JSONL feedback log.") from exc


def run_privacy_migrations(db_path: Path, log_path: Path | None = None) -> bool:
    try:
        init_db(db_path)
        with _connect(db_path) as conn:
            done = conn.execute(
                "SELECT 1 FROM schema_migrations WHERE version = ?",
                (PRIVACY_MIGRATION_VERSION,),
            ).fetchone()
            if done is not None:
                return False

            # Scrub legacy JSONL scripts first via atomic temp-file swap before marking migration complete.
            _migrate_legacy_jsonl(log_path)

            conn.execute("BEGIN IMMEDIATE")
            try:
                already = conn.execute(
                    "SELECT 1 FROM schema_migrations WHERE version = ?",
                    (PRIVACY_MIGRATION_VERSION,),
                ).fetchone()
                if already is not None:
                    conn.execute("ROLLBACK")
                    return False

                conn.execute(
                    "UPDATE evaluations SET summary = NULL WHERE summary IS NOT NULL"
                )
                conn.execute(
                    """
                    UPDATE feedback_votes
                    SET script = NULL
                    WHERE script IS NOT NULL
                      AND COALESCE(consent_policy_version, 0) < ?
                    """,
                    (CONSENT_POLICY_VERSION,),
                )
                now_utc = datetime.datetime.now(datetime.timezone.utc).isoformat()
                conn.execute(
                    """
                    INSERT INTO schema_migrations (version, name, applied_at)
                    VALUES (?, ?, ?)
                    """,
                    (PRIVACY_MIGRATION_VERSION, PRIVACY_MIGRATION_NAME, now_utc),
                )
                conn.execute("COMMIT")
                return True
            except Exception as exc:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise MigrationError("Failed to complete SQLite privacy migration.") from exc
    except MigrationError:
        raise
    except StorageError as exc:
        raise MigrationError("Database unavailable for required privacy migration.") from exc


def consume_rate_limits(
    db_path: Path, checks: list[tuple[str, str, int]]
) -> str | None:
    init_db(db_path)
    with _connect(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            for window_key, scope, limit in checks:
                row = conn.execute(
                    "SELECT count FROM rate_limits WHERE window_key = ? AND scope = ?",
                    (window_key, scope),
                ).fetchone()
                current = int(row["count"]) if row else 0
                if current >= limit:
                    conn.execute("ROLLBACK")
                    return scope
            for window_key, scope, _ in checks:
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


def consume_rate_limit(
    db_path: Path, window_key: str, checks: list[tuple[str, int]]
) -> str | None:
    return consume_rate_limits(
        db_path, [(window_key, scope, limit) for scope, limit in checks]
    )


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
) -> int:
    init_db(db_path)
    with _connect(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            # Never persist spoken summary text before explicit user retention consent.
            conn.execute(
                """
                INSERT INTO evaluations (
                    evaluation_id, created_at, output_lang, doc_lang,
                    model_a, model_b, voice_a, voice_b, summary,
                    translation_ok, state_version, voted
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, 0, 0)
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
            return 0
        except Exception:
            conn.execute("ROLLBACK")
            raise


def _diagnose_missing_or_locked(
    conn: sqlite3.Connection, evaluation_id: str, expected_version: int | None
) -> None:
    row = conn.execute(
        "SELECT voted, state_version FROM evaluations WHERE evaluation_id = ?",
        (evaluation_id,),
    ).fetchone()
    if row is None:
        raise EvaluationNotFoundError("Scan the bill again.")
    if int(row["voted"]) != 0:
        raise AlreadyVotedError("Cannot modify a bill after voting.")
    if expected_version is not None and int(row["state_version"]) != expected_version:
        raise ConcurrentStateChangeError(
            "This bill changed concurrently. Refresh or try again."
        )
    raise ConcurrentStateChangeError("Evaluation state could not be updated.")


def update_evaluation_state(
    db_path: Path,
    evaluation_id: str,
    *,
    translation_ok: bool = True,
    voices: dict[str, str] | None = None,
    expected_version: int | None = None,
) -> int:
    init_db(db_path)
    with _connect(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            ver_clause = " AND state_version = ?" if expected_version is not None else ""
            ver_params = (expected_version,) if expected_version is not None else ()
            if voices is not None:
                cur = conn.execute(
                    f"""
                    UPDATE evaluations
                    SET summary = NULL,
                        translation_ok = ?,
                        voice_a = ?,
                        voice_b = ?,
                        state_version = state_version + 1
                    WHERE evaluation_id = ? AND voted = 0{ver_clause}
                    """,
                    (
                        1 if translation_ok else 0,
                        voices.get("A"),
                        voices.get("B"),
                        evaluation_id,
                        *ver_params,
                    ),
                )
            else:
                cur = conn.execute(
                    f"""
                    UPDATE evaluations
                    SET summary = NULL,
                        translation_ok = ?,
                        state_version = state_version + 1
                    WHERE evaluation_id = ? AND voted = 0{ver_clause}
                    """,
                    (1 if translation_ok else 0, evaluation_id, *ver_params),
                )
            if cur.rowcount != 1:
                _diagnose_missing_or_locked(conn, evaluation_id, expected_version)
            new_row = conn.execute(
                "SELECT state_version FROM evaluations WHERE evaluation_id = ?",
                (evaluation_id,),
            ).fetchone()
            new_ver = int(new_row["state_version"]) if new_row else 1
            conn.execute("COMMIT")
            return new_ver
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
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
    expected_version: int | None = None,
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
            cur_ver = int(ev["state_version"] if "state_version" in ev.keys() else 0)
            if expected_version is not None and cur_ver != expected_version:
                conn.execute("ROLLBACK")
                raise ConcurrentStateChangeError(
                    "The bill explanation changed while submitting your vote. Listen to the updated audio and vote again."
                )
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

            ver_clause = " AND state_version = ?" if expected_version is not None else ""
            ver_params = (expected_version,) if expected_version is not None else ()
            upd = conn.execute(
                f"""
                UPDATE evaluations
                SET voted = 1, state_version = state_version + 1
                WHERE evaluation_id = ? AND voted = 0{ver_clause}
                """,
                (evaluation_id, *ver_params),
            )
            if upd.rowcount != 1:
                _diagnose_missing_or_locked(conn, evaluation_id, expected_version)

            script_val = (
                consented_script.strip()[:900]
                if isinstance(consented_script, str) and consented_script.strip()
                else None
            )
            policy_ver = CONSENT_POLICY_VERSION if script_val is not None else CONSENT_POLICY_VERSION
            conn.execute(
                """
                INSERT INTO feedback_votes (
                    evaluation_id, created_at, output_lang, doc_lang,
                    model_a, model_b, voice_a, voice_b, winner,
                    caught_json, ratings_json, comment, script, consent_policy_version
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                    policy_ver,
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
