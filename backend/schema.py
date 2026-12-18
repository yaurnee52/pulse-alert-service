from . import monitor
from .db import db
from .models import Rule

def init():
    with db() as c:
        c.schema("""
        CREATE TABLE IF NOT EXISTS rules(id INTEGER PRIMARY KEY AUTOINCREMENT, data TEXT, since REAL);
        CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY, kind TEXT, message TEXT, ts REAL);
        CREATE INDEX IF NOT EXISTS by_kind ON events(kind,ts);
        CREATE TABLE IF NOT EXISTS alerts(id INTEGER PRIMARY KEY, ts REAL, body TEXT, chat TEXT,
            topic INTEGER, state TEXT, tries INTEGER DEFAULT 0, due REAL DEFAULT 0, error TEXT);
        CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
        """)
        monitor.schema(c)
        if not c.execute("SELECT 1 FROM meta WHERE k='init'").fetchone():
            for name, kind, n, level in [
                ("Новая подписка", "subscription.created", 1, "info"),
                ("Ошибки подключения", "connection.error", 3, "critical"),
                ("Отказ оплаты", "payment.failed", 1, "warning")
            ]:
                rule = Rule(name=name, kind=kind, count=n, seconds=60, chat="demo", level=level)
                c.execute("INSERT INTO rules(data,since) VALUES (?,0)", (rule.model_dump_json(),))
            c.execute("INSERT INTO meta VALUES ('init','1')")
