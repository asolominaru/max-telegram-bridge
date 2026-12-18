import re
import sqlite3
import unicodedata


def blocked(*values):
    s = unicodedata.normalize("NFKC", " ".join(str(x or "") for x in values)).casefold()
    s = "".join(c for c in s if unicodedata.category(c) != "Cf")
    compact = re.sub(r"[\W_]", "", s)
    if any(
        v in compact
        for v in (
            "verificationcodes",
            "кодыподтверждения",
            "кодподтверждения",
            "кодвхода",
            "коддлявхода",
            "одноразовыйпароль",
            "никомунепередавайте",
            "несообщайтекод",
            "никомунепоказывайте",
            "login code".replace(" ", ""),
            "securitycode",
            "onetimepassword",
        )
    ):
        return True
    return bool(
        re.search(
            r"(?:код(?!екс|иров)|парол|пин\b|\botp\b|\bpin\b|\bcode\b|подтвержд|верификац|verification|авторизац|вход[а ]|войдите|2fa|passcode|password|не сообщайте|не называйте)",
            s,
        )
        and (
            re.search(r"\d", s)
            or re.search(r"\b(?:код|code|otp|пароль|pin)\s*[:—-]", s)
        )
        or re.fullmatch(r"[\s\W_]*(?:\d[\s\W_]*){4,10}", s)
    )


class Routes:
    def __init__(self, path):
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS topics(chat INTEGER PRIMARY KEY, thread INTEGER UNIQUE);
        CREATE TABLE IF NOT EXISTS refs(msg INTEGER PRIMARY KEY, thread INTEGER, chat INTEGER, title TEXT);
        CREATE TABLE IF NOT EXISTS done(k TEXT PRIMARY KEY);
        """)

    def one(self, sql, *args):
        row = self.db.execute(sql, args).fetchone()
        return row[0] if row else None

    def thread(self, chat):
        return self.one("SELECT thread FROM topics WHERE chat=?", chat)

    def target(self, inbox, thread, reply):
        if thread == inbox:
            return self.one(
                "SELECT chat FROM refs WHERE msg=? AND thread=?", reply, thread
            )
        return self.one("SELECT chat FROM topics WHERE thread=?", thread)

    def claim(self, key):
        return (
            self.db.execute("INSERT OR IGNORE INTO done VALUES(?)", (key,)).rowcount
            == 1
        )
