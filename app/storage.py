from contextlib import contextmanager, nullcontext
from datetime import date, datetime
from pathlib import Path
import json
import sqlite3
import uuid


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
            c.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY,title TEXT NOT NULL,
                    due TEXT NOT NULL DEFAULT '',remind TEXT NOT NULL DEFAULT '',status TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT '',note TEXT NOT NULL DEFAULT '',updated TEXT NOT NULL,
                    notified TEXT NOT NULL DEFAULT '');
                CREATE UNIQUE INDEX IF NOT EXISTS task_origin ON tasks(source) WHERE source<>'';
                CREATE TABLE IF NOT EXISTS inbox(id TEXT PRIMARY KEY,provider TEXT,title TEXT,body TEXT,
                    origin TEXT,updated TEXT,summary TEXT DEFAULT '',suggestion TEXT DEFAULT '');
                CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY,role TEXT,body TEXT,at TEXT);
                CREATE TABLE IF NOT EXISTS chat_requests(token TEXT PRIMARY KEY, user_id INTEGER NOT NULL,
                    reply_id INTEGER NOT NULL, action TEXT NOT NULL, tool TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS chat_private(message_id INTEGER PRIMARY KEY, payload BLOB NOT NULL);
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
            c.execute(
                "INSERT INTO messages(role,body,at) VALUES(?,?,?)", (role, body, now())
            )
