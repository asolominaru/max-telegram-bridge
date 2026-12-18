import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

import bridge
import manage


def message():
    return NS(
        chat=NS(title="Demo", id=-7, type="supergroup", username=None, is_forum=True),
        from_user=NS(id=1, is_bot=False),
        sender_chat=None,
        forward_origin=None,
        is_topic_message=True,
        message_thread_id=12,
        text="/link_test",
    )


class Pairing(IsolatedAsyncioTestCase):
    def test_command_is_scoped(self):
        m = message()
        self.assertTrue(manage.matches(m, "/link_test", -7, 1))
        self.assertFalse(manage.matches(m, "/link_test", -7, 2))
        self.assertFalse(manage.matches(m, "/link_test", -8, 1))
        self.assertFalse(manage.matches(m, "/link_other"))
        m.chat.username = "public"
        self.assertFalse(manage.matches(m, "/link_test"))
        m.chat.username = None
        m.forward_origin = object()
        self.assertFalse(manage.matches(m, "/link_test"))

    def test_wrong_bot(self):
        with self.assertRaises(PermissionError):
            bridge.check_bot(dict(slot=1, bots=[10]), NS(id=20))

    async def test_setup_one(self):
        await self.exercise(1)

    async def test_setup_two(self):
        await self.exercise(2)

    async def exercise(self, count):
        bots = []
        apis = []
        messages = []
        for i in range(count):
            bot = MagicMock(id=i + 10, token="mock")
            bot.__aenter__.return_value = bot
            bot.get_me = AsyncMock(return_value=NS(id=bot.id, username=f"demo{i}_bot"))
            bot.get_webhook_info = AsyncMock(return_value=NS(url=None))
            bot.send_message = AsyncMock()
            bots.append(bot)
            apis.append(
                NS(me=NS(contact=NS(id=i + 5, phone=f"000{i}")), stop=AsyncMock())
            )
            m = message()
            m.message_thread_id += i
            messages.append(m)
        if count == 2:
            second = message()
            second.from_user.id = 2
            messages.append(second)
        answers = [str(count), "да" if count == 2 else "нет"] + [
            f"000{i}" for i in range(count)
        ]
        with (
            TemporaryDirectory() as d,
            patch.object(manage, "ROOT", Path(d)),
            patch.object(manage.sys.stdin, "isatty", return_value=True),
            patch.object(manage, "Bot", side_effect=bots),
            patch.object(manage, "getpass", return_value="mock"),
            patch.object(manage, "identify", side_effect=messages),
            patch.object(bridge, "safe", return_value=True),
            patch.object(bridge, "auth", side_effect=apis),
            patch("builtins.input", side_effect=answers),
            patch("builtins.print"),
        ):
            await manage.setup()
            for i in range(count):
                path = Path(d) / str(i + 1) / "settings.json"
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                c = json.loads(path.read_text())
                self.assertEqual(c["uid"], i + 5)
                self.assertEqual(c["inbox"], 12 + i)
                self.assertEqual(c["second"], 2 if count == 2 else None)
                bots[i].send_message.assert_awaited_once()
                apis[i].stop.assert_awaited_once()
