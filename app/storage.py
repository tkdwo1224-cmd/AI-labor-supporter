from contextlib import contextmanager, nullcontext
from datetime import date, datetime
from pathlib import Path
import json
import sqlite3
import uuid
from mail_body import legacy_body


MESSAGE_FIELDS = """id INTEGER PRIMARY KEY AUTOINCREMENT,role TEXT,body TEXT,at TEXT,
                    thread TEXT NOT NULL DEFAULT 'legacy'"""


def now():
    return datetime.now().replace(microsecond=0).isoformat()


def stamp(value):
    if not value:
        return ""
    try:
        moment = datetime.fromisoformat(str(value))
    except ValueError:
        raise ValueError("날짜와 시간을 확인해 주세요.") from None
    if moment.tzinfo is not None:
        moment = moment.astimezone().replace(tzinfo=None)
    return moment.isoformat(timespec="minutes")


class Store:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.path = self.folder / "assistant.sqlite3"
        self.load_schema()

    def load_schema(self):
        with self.db() as c:
            c.executescript(f"""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY,title TEXT NOT NULL,
                    due TEXT NOT NULL DEFAULT '',remind TEXT NOT NULL DEFAULT '',status TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT '',note TEXT NOT NULL DEFAULT '',updated TEXT NOT NULL,
                    notified TEXT NOT NULL DEFAULT '');
                CREATE UNIQUE INDEX IF NOT EXISTS task_origin ON tasks(source) WHERE source<>'';
                CREATE TABLE IF NOT EXISTS inbox(id TEXT PRIMARY KEY,provider TEXT,title TEXT,body TEXT,
                    origin TEXT,updated TEXT,summary TEXT DEFAULT '',suggestion TEXT DEFAULT '');
                CREATE TABLE IF NOT EXISTS mail_context(
                    source TEXT PRIMARY KEY, account TEXT NOT NULL, contact TEXT NOT NULL,
                    latest_at INTEGER NOT NULL, latest_inbound INTEGER NOT NULL, latest_body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS messages({MESSAGE_FIELDS});
                CREATE TABLE IF NOT EXISTS chat_requests(token TEXT PRIMARY KEY, user_id INTEGER NOT NULL,
                    reply_id INTEGER NOT NULL, action TEXT NOT NULL, tool TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS chat_private(message_id INTEGER PRIMARY KEY, payload BLOB NOT NULL);
                CREATE TABLE IF NOT EXISTS chat_threads(id TEXT PRIMARY KEY, created TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS feedback_draft(
                    id INTEGER PRIMARY KEY CHECK(id=1), payload BLOB NOT NULL);
                CREATE TABLE IF NOT EXISTS memos(message_id INTEGER PRIMARY KEY, body TEXT NOT NULL, at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS dashboard_cache(name TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS tools(id TEXT PRIMARY KEY,name TEXT,kind TEXT,
                    instructions TEXT,analysis TEXT,enabled INTEGER,digest TEXT,origin TEXT,added TEXT);
                CREATE TABLE IF NOT EXISTS tool_history(tool_id TEXT,digest TEXT,payload TEXT,
                    PRIMARY KEY(tool_id,digest));
                CREATE TABLE IF NOT EXISTS tool_options(tool_id TEXT PRIMARY KEY,
                    pet INTEGER DEFAULT 0,scheduled INTEGER DEFAULT 0,inbox INTEGER DEFAULT 0);
                CREATE TABLE IF NOT EXISTS tool_packages(digest TEXT PRIMARY KEY,archive TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS tool_runs(tool_id TEXT,task_id TEXT,due TEXT,
                    digest TEXT,output TEXT,delivered INTEGER DEFAULT 0,
                    PRIMARY KEY(tool_id,task_id,due,digest));
            """)
            c.execute("BEGIN IMMEDIATE")
            schema = c.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='messages'").fetchone()[0]
            if "AUTOINCREMENT" not in schema.upper():
                has_thread = any(row["name"] == "thread" for row in c.execute("PRAGMA table_info(messages)"))
                # Keep old message IDs. A retained memo must never attach to a later message.
                c.execute(f"CREATE TABLE messages_migrated({MESSAGE_FIELDS})")
                cols = "id,role,body,at,thread" if has_thread else "id,role,body,at"
                c.execute(f"INSERT INTO messages_migrated({cols}) SELECT {cols} FROM messages")
                c.execute("DROP TABLE messages")
                c.execute("ALTER TABLE messages_migrated RENAME TO messages")
                c.execute("""UPDATE sqlite_sequence SET seq=max(seq,coalesce((SELECT max(message_id) FROM memos),0))
                             WHERE name='messages'""")
            c.execute("CREATE INDEX IF NOT EXISTS message_thread ON messages(thread,id)")
            c.execute("""INSERT OR IGNORE INTO chat_threads
                SELECT 'legacy',coalesce((SELECT min(at) FROM messages WHERE thread='legacy'),?)
                WHERE EXISTS(SELECT 1 FROM messages WHERE thread='legacy') OR NOT EXISTS(SELECT 1 FROM chat_threads)
            """, (now(),))
        self.migrate_workspace_ui()
        self.repair_mail_cache()

    def migrate_workspace_ui(self):
        # Apply the new default once, without replacing later personal choices.
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM settings WHERE k='workspace_ui_1'").fetchone():
                return
            previous = db.execute("SELECT v FROM settings WHERE k='theme'").fetchone()
            if previous:
                db.execute("INSERT OR IGNORE INTO settings VALUES('workspace_previous_theme',?)",
                           (previous[0],))
            db.execute("INSERT OR REPLACE INTO settings VALUES('theme',?)", (json.dumps("codex"),))
            db.execute("INSERT OR IGNORE INTO settings VALUES('pet_visible','true')")
            db.execute("INSERT INTO settings VALUES('workspace_ui_1','true')")

    def repair_mail_cache(self):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM settings WHERE k='mail_body_cleanup_1'").fetchone():
                return
            for row in db.execute("SELECT id,body FROM inbox WHERE provider IN ('Gmail','네이버','다음') AND body IS NOT NULL"):
                cleaned = legacy_body(row["body"])
                if cleaned != row["body"]:
                    db.execute("UPDATE inbox SET body=?,summary='',suggestion='' WHERE id=?", (cleaned, row["id"]))
            db.execute("INSERT INTO settings VALUES('mail_body_cleanup_1','true')")

    def chat_threads(self, selected=None):
        with self.db() as db:
            return [dict(row) for row in db.execute("""
                SELECT t.id,t.created,coalesce(m.at,t.created) AS updated,
                  substr(coalesce((SELECT body FROM messages
                    WHERE thread=t.id AND role='user' ORDER BY id LIMIT 1),''),1,90) AS title
                FROM chat_threads t LEFT JOIN messages m ON
                  m.id=(SELECT max(id) FROM messages WHERE thread=t.id)
                WHERE t.id=? OR m.id IS NOT NULL
                ORDER BY updated DESC,t.rowid DESC
            """, (selected,))]

    def chat_select(self, ident=None, *, create=False):
        if create:
            ident = uuid.uuid4().hex
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if create:
                db.execute("INSERT INTO chat_threads VALUES(?,?)", (ident, now()))
            if not db.execute("SELECT 1 FROM chat_threads WHERE id=?", (ident,)).fetchone():
                raise ValueError("대화 기록을 다시 선택해 주세요.")
            db.execute("INSERT OR REPLACE INTO settings VALUES('chat_thread',?)", (json.dumps(ident),))
        return ident

    def current_chat(self, db, preferred=None):
        return db.execute("""
            SELECT id FROM chat_threads
            ORDER BY id IS ? DESC,
                     id IS (SELECT json_extract(v,'$') FROM settings WHERE k='chat_thread') DESC,
                     rowid DESC
            LIMIT 1
        """, (preferred,)).fetchone()["id"]

    def delete_chat(self, ident):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM chat_threads WHERE id=?", (ident,)).fetchone():
                raise ValueError("이미 삭제된 대화입니다.")
            db.execute("""DELETE FROM chat_requests
                WHERE user_id IN (SELECT id FROM messages WHERE thread=?)
                   OR reply_id IN (SELECT id FROM messages WHERE thread=?)""", (ident, ident))
            db.execute("DELETE FROM chat_private WHERE message_id IN (SELECT id FROM messages WHERE thread=?)", (ident,))
            db.execute("DELETE FROM messages WHERE thread=?", (ident,))
            db.execute("DELETE FROM chat_threads WHERE id=?", (ident,))
            if not db.execute("SELECT 1 FROM chat_threads LIMIT 1").fetchone():
                db.execute("INSERT INTO chat_threads VALUES(?,?)", (uuid.uuid4().hex, now()))
            selected = self.current_chat(db)
            db.execute("INSERT OR REPLACE INTO settings VALUES('chat_thread',?)", (json.dumps(selected),))
            return selected

    @contextmanager
    def db(self):
        c = sqlite3.connect(self.path, timeout=10)
        c.row_factory = sqlite3.Row
        try:
            with c:
                yield c
        finally:
            c.close()

    def settings(self):
        with self.db() as c:
            return {k: json.loads(v) for k, v in c.execute("SELECT k,v FROM settings")}

    def set(self, k, v):
        with self.db() as c:
            c.execute(
                "INSERT OR REPLACE INTO settings VALUES (?,?)",
                (k, json.dumps(v, ensure_ascii=False)),
            )

    def tasks(self):
        with self.db() as c:
            return [
                dict(r)
                for r in c.execute(
                    "SELECT * FROM tasks ORDER BY status='done',due='',due,title"
                )
            ]

    def save_task(self, data, *, db=None):
        title = str(data.get("title", "")).strip()
        if not title or len(title) > 240:
            raise ValueError("제목은 1~240자로 입력해 주세요.")
        status = data.get("status", "open")
        if status not in ("open", "waiting", "done"):
            raise ValueError("업무 상태를 확인해 주세요.")
        due_value = str(data.get("due") or "")
        due = (
            date.fromisoformat(due_value).isoformat()
            if len(due_value) == 10
            else stamp(due_value)
        )
        remind = stamp(data.get("remind"))
        if not remind and len(due) > 10:
            remind = due
        source = str(data.get("source", ""))[:300]
        with (self.db() if db is None else nullcontext(db)) as c:
            if db is None:
                c.execute("BEGIN IMMEDIATE")
            task_id = data.get("id")
            if (
                task_id
                and not c.execute(
                    "SELECT 1 FROM tasks WHERE id=?", (task_id,)
                ).fetchone()
            ):
                raise ValueError("이미 삭제된 업무입니다.")
            if source:
                row = c.execute(
                    "SELECT id FROM tasks WHERE source=?", (source,)
                ).fetchone()
                if row:
                    task_id = row["id"]
            task_id = task_id or uuid.uuid4().hex
            old = c.execute(
                "SELECT due,remind FROM tasks WHERE id=?", (task_id,)
            ).fetchone()
            if old and old["due"] != due and old["remind"] == old["due"] == remind:
                remind = due if len(due) > 10 else ""
            c.execute(
                """INSERT INTO tasks(id,title,due,remind,status,source,note,updated)
                 VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                 title=excluded.title,due=excluded.due,remind=excluded.remind,status=excluded.status,
                 source=excluded.source,note=excluded.note,updated=excluded.updated,
                 notified=CASE WHEN tasks.remind=excluded.remind AND tasks.status=excluded.status
                 THEN tasks.notified ELSE '' END""",
                (
                    task_id,
                    title,
                    due,
                    remind,
                    status,
                    source,
                    str(data.get("note", ""))[:10000],
                    now(),
                ),
            )
        return task_id

    def alerts(self):
        # Delivery acknowledgement is separate so a crash before display can be retried.
        with self.db() as c:
            return [
                dict(r)
                for r in c.execute(
                    """SELECT id,title,remind FROM tasks WHERE
                status<>'done' AND remind<>'' AND remind<=? AND notified<>remind
                ORDER BY remind LIMIT 30""",
                    (now(),),
                )
            ]

    def ack_alerts(self, shown):
        with self.db() as c:
            c.executemany(
                "UPDATE tasks SET notified=? WHERE id=? AND remind=?",
                [(r["remind"], r["id"], r["remind"]) for r in shown],
            )

    def record_items(self, items):
        with self.db() as c:
            for x in items:
                if x.get("context"):
                    c.execute("INSERT OR REPLACE INTO mail_context VALUES(?,?,?,?,?,?)",
                              (x["id"], *x["context"]))
                c.execute(
                    """INSERT INTO inbox(id,provider,title,body,origin,updated)
                    VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET title=excluded.title,
                    body=excluded.body,origin=excluded.origin,updated=excluded.updated,
                    summary=CASE WHEN inbox.body=excluded.body THEN inbox.summary ELSE '' END,
                    suggestion=CASE WHEN inbox.body=excluded.body THEN inbox.suggestion ELSE '' END""",
                    tuple(
                        x[k]
                        for k in (
                            "id",
                            "provider",
                            "title",
                            "body",
                            "origin",
                            "updated",
                        )
                    ),
                )

    def listing(self, table):
        queries = {
            "memos": "SELECT message_id,body,at FROM memos ORDER BY message_id DESC",
            "inbox": """SELECT id,provider,title,origin,updated,summary,suggestion,substr(body,1,1200) AS preview
                        FROM (SELECT *,row_number() OVER (PARTITION BY provider ORDER BY updated DESC,id) AS provider_rank
                              FROM inbox) ORDER BY provider_rank>8,updated DESC,id LIMIT 250""",
            "messages": "SELECT * FROM (SELECT * FROM messages ORDER BY id DESC LIMIT 100) ORDER BY id",
            "tools": """SELECT t.id,t.name,t.kind,t.analysis,t.enabled,t.digest,t.origin,t.added,
                   coalesce(o.pet,0) pet,coalesce(o.scheduled,0) scheduled,coalesce(o.inbox,0) inbox
                   FROM tools t LEFT JOIN tool_options o ON o.tool_id=t.id ORDER BY t.name""",
        }
        with self.db() as c:
            return [dict(r) for r in c.execute(queries[table])]

    def message(self, role, body):
        with self.db() as c:
            c.execute("BEGIN IMMEDIATE")
            c.execute(
                "INSERT INTO messages(role,body,at,thread) VALUES(?,?,?,?)",
                (role, body, now(), self.current_chat(c))
            )
