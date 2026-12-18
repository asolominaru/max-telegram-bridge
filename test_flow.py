from contextlib import chdir
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from bridge import Bridge


class Flow(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with chdir(tmp.name):
            self.api = NS(
                me=NS(contact=NS(id=55)),
                send_message=AsyncMock(),
                get_chat=AsyncMock(return_value=NS(title="Анна")),
                get_user=AsyncMock(return_value=NS(first_name="Анна", last_name="")),
            )
            self.bot = NS(
                id=5,
                get_chat_member=AsyncMock(return_value=NS(can_manage_topics=True)),
                send_message=AsyncMock(return_value=NS(message_id=7)),
                create_forum_topic=AsyncMock(return_value=NS(message_thread_id=88)),
                set_message_reaction=AsyncMock(),
            )
            self.b = Bridge(
                dict(owner=1, group=-1, inbox=17, label="MAX 1"), self.bot, self.api
            )
        self.addCleanup(self.b.r.db.close)
        self.safe = self.enterContext(
            patch("bridge.safe", new=AsyncMock(return_value=True))
        )
        self.inc = NS(
            chat_id=21,
            message_id=102,
            sender_id=8,
            status="USER",
            text="Привет",
            attaches=[],
        )
        self.m = NS(
            chat=NS(id=-1),
            from_user=NS(id=1),
            is_topic_message=True,
            sender_chat=None,
            message_thread_id=17,
            reply_to_message=NS(message_id=7),
            text="Добрый день",
            message_id=23,
            forum_topic_created=None,
            photo=None,
            document=None,
            voice=None,
            video=None,
            audio=None,
            video_note=None,
            sticker=None,
            reply=AsyncMock(),
        )
        self.u = NS(message=self.m, callback_query=None)

    async def test_reply(self):
        await self.b.incoming(self.inc)
        await self.b.handle(self.u)
        await self.b.handle(self.u)
        self.api.send_message.assert_awaited_once_with(
            21, text="Добрый день", attaches=None
        )
        self.bot.set_message_reaction.assert_not_called()
        self.m.reply.assert_not_called()

    async def test_failed_send_warns_without_reaction(self):
        await self.b.incoming(self.inc)
        self.api.send_message.side_effect = TimeoutError()
        await self.b.handle(self.u)
        self.m.reply.assert_awaited_once_with(
            "Отправка не подтверждена. Проверь MAX перед повтором."
        )
        self.bot.set_message_reaction.assert_not_called()

    async def test_reply_button(self):
        await self.b.incoming(self.inc)
        self.assertIn(
            "Ответить",
            self.bot.send_message.await_args.kwargs["reply_markup"]
            .inline_keyboard[0][0]
            .text,
        )
        self.bot.send_message.return_value = NS(message_id=52)
        q = NS(
            data="reply5",
            message=NS(**{**vars(self.m), "message_id": 7}),
            from_user=NS(id=1),
            answer=AsyncMock(),
        )
        await self.b.handle(NS(callback_query=q))
        self.assertTrue(
            self.bot.send_message.await_args.kwargs["reply_markup"].force_reply
        )
        self.api.send_message.assert_not_awaited()
        self.m.reply_to_message = NS(message_id=52)
        await self.b.handle(self.u)
        self.api.send_message.assert_awaited_once_with(
            21, text="Добрый день", attaches=None
        )

    async def test_split(self):
        await self.b.incoming(self.inc)
        q = NS(
            data="split5",
            message=NS(**{**vars(self.m), "message_id": 7}),
            from_user=NS(id=1),
            answer=AsyncMock(),
        )
        await self.b.handle(NS(callback_query=q))
        self.bot.create_forum_topic.assert_awaited_once_with(-1, "Анна")
        self.m.message_thread_id = 88
        self.m.reply_to_message = None
        await self.b.handle(self.u)
        self.api.send_message.assert_awaited_once()
        self.inc.message_id = 103
        await self.b.incoming(self.inc)
        self.assertEqual(
            self.bot.send_message.await_args.kwargs["message_thread_id"], 88
        )

    async def test_privacy(self):
        self.inc.text = "Код входа 123456"
        await self.b.incoming(self.inc)
        self.bot.send_message.assert_not_awaited()
        self.inc.text = "Добрый день"
        self.safe.return_value = False
        with self.assertRaises(PermissionError):
            await self.b.incoming(self.inc)
        self.bot.send_message.assert_not_awaited()

    async def test_wrong_owner(self):
        await self.b.incoming(self.inc)
        self.m.from_user.id = 22
        await self.b.handle(self.u)
        self.api.send_message.assert_not_awaited()


class Members(IsolatedAsyncioTestCase):
    async def test_exact_membership(self):
        from bridge import safe

        c = dict(group=-1, owner=1, second=2, bots=[3, 4])
        bot = NS(
            get_chat=AsyncMock(return_value=NS(is_forum=True, username=None)),
            get_chat_member_count=AsyncMock(return_value=4),
            get_chat_administrators=AsyncMock(
                return_value=[NS(user=NS(id=1), status="creator")]
            ),
            get_chat_member=AsyncMock(
                side_effect=lambda g, i: NS(
                    user=NS(id=i, is_bot=i > 2),
                    status="member" if i == 2 else "administrator",
                    can_manage_topics=True,
                )
            ),
        )
        self.assertTrue(await safe(bot, c))
        bot.get_chat_member_count.return_value = 5
        self.assertFalse(await safe(bot, c))
        bot.get_chat_member_count.return_value = 4
        bot.get_chat_member.side_effect = lambda g, i: NS(
            user=NS(id=i, is_bot=False), status="left"
        )
        self.assertFalse(await safe(bot, c))


class Layout(IsolatedAsyncioTestCase):
    def test_header_and_actions(self):
        from bridge import actions, heading

        self.assertEqual(
            heading("Семья", "Аня & Катя"), "<b>Аня &amp; Катя</b> · Семья"
        )
        self.assertEqual(heading("Контакт 🌱"), "<b>Контакт 🌱</b>")
        self.assertEqual(
            [[x.text for x in row] for row in actions(5).inline_keyboard],
            [["Ответить", "Отдельная тема"]],
        )
