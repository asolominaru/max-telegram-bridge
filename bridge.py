import asyncio
import getpass
import json
import logging
import os
from html import escape
from pathlib import Path

from aiogram import Bot
from aiogram.types import (
    BufferedInputFile,
    ForceReply,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LinkPreviewOptions,
    ReplyParameters,
)
from pyromax import MaxApi
from pyromax.interaction.auth import AuthCallbacks
from pyromax.models import FileAttachment, Message

from routing import Routes, blocked
from transport_max import options

logging.disable(logging.CRITICAL)
os.umask(0o077)
cfg = Path("settings.json")


def check_bot(c, identity):
    if identity.id != c["bots"][c["slot"] - 1]:
        raise PermissionError("Токен принадлежит другому боту")


async def auth(login=False):
    async def password(_):
        if not login:
            raise RuntimeError()
        return getpass.getpass("Пароль MAX (скрыт) > ")

    async def deny(*args):
        raise RuntimeError("Нужен новый вход")

    api = await MaxApi(
        **options(),
        auth_callbacks=AuthCallbacks(
            qr_url=None if login else deny, sms_code=deny, password=password
        ),
    )
    if not api.me:
        raise RuntimeError()
    return api


async def safe(bot, c):
    group = c["group"]
    info = await bot.get_chat(group)
    if (
        info.username
        or not info.is_forum
        or await bot.get_chat_member_count(group)
        != (len(c["bots"]) + 1 + int(bool(c.get("second"))))
    ):
        return False
    if c.get("second"):
        other = await bot.get_chat_member(group, c["second"])
        if (
            other.user.is_bot
            or other.user.id == c["owner"]
            or other.status not in ("member", "administrator")
        ):
            return False
    admins = await bot.get_chat_administrators(group)
    if not any(a.user.id == c["owner"] and a.status == "creator" for a in admins):
        return False
    for uid in c["bots"]:
        a = await bot.get_chat_member(group, uid)
        if a.status != "administrator":
            return False
    return True


def actions(bot_id, inbox=True):
    rows = [
        [InlineKeyboardButton(text="Ответить", callback_data="reply" + str(bot_id))]
    ]
    if inbox:
        rows[0].append(
            InlineKeyboardButton(
                text="Отдельная тема", callback_data="split" + str(bot_id)
            )
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def heading(title, name="", edited=False):
    subject = escape(name or title, quote=False)
    room = " · " + escape(title, quote=False) if name and name != title else ""
    return f"<b>{subject}</b>" + room + (" · <i>изменено</i>" if edited else "")


class Bridge:
    def __init__(self, c, bot, api):
        self.c, self.bot, self.api = c, bot, api
        self.group, self.inbox = c["group"], c["inbox"]
        self.r = Routes("routes.db")
        self.lock = asyncio.Lock()

    async def incoming(self, m):
        if m.sender_id == self.api.me.contact.id or m.status == "REMOVED":
            return
        chat = m.chat_id
        body = m.text or ""
        if blocked(body):
            return
        room = await self.api.get_chat(chat)
        user = await self.api.get_user(m.sender_id) if m.sender_id else None
        name = " ".join(filter(None, [user.first_name, user.last_name])) if user else ""
        title = (room.title or name or f"Чат {chat}")[:100]
        files = m.attaches or []
        if blocked(
            title,
            name,
            getattr(user, "link", ""),
            getattr(room, "link", ""),
            *[getattr(f, "file_name", "") for f in files],
        ):
            return
        if not await safe(self.bot, self.c):
            raise PermissionError()
        async with self.lock:
            thread = self.r.thread(chat) or self.inbox
            keyboard = actions(self.bot.id, thread == self.inbox)

            def record(msg):
                self.r.db.execute(
                    "INSERT OR REPLACE INTO refs VALUES(?,?,?,?)",
                    (msg.message_id, thread, chat, title),
                )

            async def post(text):
                record(
                    await self.bot.send_message(
                        self.group,
                        text,
                        message_thread_id=thread,
                        reply_markup=keyboard,
                        parse_mode="HTML",
                        link_preview_options=LinkPreviewOptions(is_disabled=True),
                    )
                )

            header = heading(title, name[:100], m.status == "EDITED")
            key = f"m:{chat}:{m.message_id}:{m.status}"
            if not self.r.claim(key):
                return
            if not body and not files:
                body = "Сообщение доступно в MAX"
            for i in range(0, max(1, len(body)), 1600):
                await post(header + "\n" + escape(body[i : i + 1600], quote=False))
            for f in files:
                try:
                    if (getattr(f, "size", 0) or 0) > 48000000:
                        raise ValueError()
                    data, _ = await self.api.download_file(f)
                    if not data or len(data) > 48000000:
                        raise ValueError()
                    kind = type(f).__name__.lower()
                    ext = next(
                        (
                            v
                            for k, v in [
                                ("photo", "jpg"),
                                ("video", "mp4"),
                                ("voice", "ogg"),
                            ]
                            if k in kind
                        ),
                        "bin",
                    )
                    filename = Path(getattr(f, "file_name", None) or "MAX." + ext).name
                    if blocked(filename):
                        continue
                    record(
                        await self.bot.send_document(
                            self.group,
                            BufferedInputFile(data, filename=filename),
                            caption=header,
                            parse_mode="HTML",
                            message_thread_id=thread,
                            reply_markup=keyboard,
                        )
                    )
                except Exception:
                    await post(header + "\nОткрой вложение в MAX.")

    async def handle(self, u):
        q = u.callback_query
        m = q.message if q else u.message
        if not m or m.chat.id != self.group:
            return
        if not m.is_topic_message:
            return
        sender = q.from_user if q else m.from_user
        if (
            not sender
            or sender.id not in (self.c["owner"], self.c.get("second"))
            or m.sender_chat
        ):
            return
        thread = m.message_thread_id
        if q and q.data == "reply" + str(self.bot.id):
            row = self.r.db.execute(
                "SELECT chat,title FROM refs WHERE msg=? AND thread=?",
                (m.message_id, thread),
            ).fetchone()
            if not row or self.r.target(self.inbox, thread, m.message_id) != row[0]:
                await q.answer(
                    "Не удалось определить чат. Ничего не отправлено.", show_alert=True
                )
                return
            await q.answer("Открываю ответ")
            if not await safe(self.bot, self.c):
                return
            chat, title = row
            prompt = await self.bot.send_message(
                self.group,
                f"Ответ в MAX → {title}",
                message_thread_id=thread,
                reply_parameters=ReplyParameters(message_id=m.message_id),
                reply_markup=ForceReply(
                    force_reply=True, input_field_placeholder="Ответ для " + title[:48]
                ),
            )
            self.r.db.execute(
                "INSERT OR REPLACE INTO refs VALUES(?,?,?,?)",
                (prompt.message_id, thread, chat, title),
            )
            return
        if q:
            if q.data != "split" + str(self.bot.id) or thread != self.inbox:
                return
            if not await safe(self.bot, self.c):
                return
            async with self.lock:
                row = self.r.db.execute(
                    "SELECT chat,title FROM refs WHERE msg=?", (m.message_id,)
                ).fetchone()
                if not row:
                    return
                chat, title = row
                dest = self.r.thread(chat)
                if not dest:
                    if not (
                        await self.bot.get_chat_member(self.group, self.bot.id)
                    ).can_manage_topics:
                        await q.answer(
                            "Telegram не разрешает боту создавать темы. Пока можно отвечать на сообщения здесь.",
                            show_alert=True,
                        )
                        return
                    t = await self.bot.create_forum_topic(self.group, title[:48])
                    dest = t.message_thread_id
                    self.r.db.execute("INSERT INTO topics VALUES(?,?)", (chat, dest))
                    await self.bot.send_message(
                        self.group,
                        "Новые сообщения появятся здесь. Всё, что ты напишешь в этой теме, уйдёт в MAX в чат «"
                        + title
                        + "».",
                        message_thread_id=dest,
                    )
                await q.answer("Отдельная тема подключена")
            return
        reply = m.reply_to_message
        chat = self.r.target(self.inbox, thread, reply.message_id if reply else None)
        if thread != self.inbox and chat is None:
            return
        if not await safe(self.bot, self.c):
            return
        body = m.text or m.caption or ""
        if body.startswith("/") or m.forum_topic_created:
            return
        file = (
            m.photo[-1]
            if m.photo
            else m.document or m.voice or m.video or m.audio or m.video_note
        )
        if not body and not file and not m.sticker:
            return
        if chat is None:
            await m.reply(
                "Не отправлено. В этой теме нажми «Ответить» на нужном сообщении."
            )
            return
        if blocked(body) or m.sticker or (file and (file.file_size or 0) > 20000000):
            await m.reply("Не отправлено. Проверь текст или формат вложения в MAX.")
            return
        if not self.r.claim(f"t:{m.message_id}"):
            return
        try:
            docs = None
            if file:
                data = await self.bot.download(file)
                docs = await self.api.upload_file(
                    data.read(),
                    FileAttachment,
                    file_name=getattr(file, "file_name", None)
                    or (
                        "photo.jpg"
                        if m.photo
                        else "audio.ogg"
                        if m.voice
                        else "video.mp4"
                    ),
                )
                if not docs:
                    raise ValueError()
            result = await self.api.send_message(chat, text=body, attaches=docs)
            if result is None:
                raise RuntimeError()
        except Exception:
            await m.reply("Отправка не подтверждена. Проверь MAX перед повтором.")
            return

    async def max_loop(self):
        translate, updates = self.api.listen_updates(context={"max_api": self.api})
        async for event in updates:
            try:
                m = translate(event)
                if isinstance(m, Message):
                    await self.incoming(m)
            except Exception as e:
                print("MAX", type(e).__name__, flush=True)
        raise ConnectionError()

    async def telegram_loop(self):
        offset = None
        while True:
            for u in await self.bot.get_updates(
                offset=offset, timeout=25, allowed_updates=["message", "callback_query"]
            ):
                try:
                    await self.handle(u)
                except Exception as e:
                    print("Telegram", type(e).__name__, flush=True)
                offset = u.update_id + 1


async def main():
    c = json.loads(cfg.read_text())
    async with Bot(c["token"]) as bot:
        check_bot(c, await bot.get_me())
        if not await safe(bot, c):
            raise PermissionError("Проверьте состав группы и администраторов")
        api = await auth()
        try:
            if api.me.contact.id != c["uid"]:
                raise PermissionError()
            b = Bridge(c, bot, api)
            print("Подключён аккаунт", c["slot"], flush=True)
            await asyncio.gather(b.max_loop(), b.telegram_loop())
        finally:
            await api.stop()
