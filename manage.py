"""Interactive setup and service entry point for Linux and macOS."""

import argparse
import asyncio
import fcntl
import json
import os
import secrets
import sys
from contextlib import AsyncExitStack, ExitStack, chdir
from getpass import getpass
from pathlib import Path

from aiogram import Bot

import bridge
from bind_pins import bind
from pinned import collect

ROOT = (
    Path(os.environ.get("MAX_BRIDGE_HOME", "~/.local/share/max-telegram-bridge"))
    .expanduser()
    .resolve()
)


class SetupError(Exception):
    pass


def private_dir(slot):
    path = ROOT / str(slot)
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.chmod(0o700)
    return path


def lock(stack, slot):
    f = stack.enter_context((private_dir(slot) / "lock").open("a"))
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SetupError(
            f"Аккаунт {slot} уже используется. Остановите его перед настройкой."
        )


def write_json(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def matches(m, command, group=None, owner=None, topic=True):
    return bool(
        m
        and m.chat.type == "supergroup"
        and not m.chat.username
        and m.chat.is_forum
        and m.from_user
        and not m.from_user.is_bot
        and not m.sender_chat
        and not m.forward_origin
        and (not topic or (m.is_topic_message and m.message_thread_id))
        and (not group or group == m.chat.id)
        and (not owner or owner == m.from_user.id)
        and (m.text or "").strip().split("@")[0] == command
    )


async def identify(bot, group=None, owner=None, second=False):
    command = "/link_" + secrets.token_hex(8)
    print(
        "Отправьте со второго профиля Telegram в эту же группу:"
        if second
        else "Отправьте от владельца группы в нужную тему входящих (кроме General):"
    )
    print(command, flush=True)
    offset = None
    async with asyncio.timeout(420):
        while True:
            for update in await bot.get_updates(
                offset=offset, timeout=20, allowed_updates=["message", "callback_query"]
            ):
                offset = update.update_id + 1
                m = update.message
                if not matches(
                    m, command, group, None if second else owner, not second
                ):
                    continue
                member = await bot.get_chat_member(m.chat.id, m.from_user.id)
                if second:
                    if m.from_user.id == owner or member.status not in (
                        "member",
                        "administrator",
                    ):
                        continue
                elif member.status != "creator":
                    continue
                return m


async def setup():
    if not sys.stdin.isatty():
        raise SetupError("Запустите настройку в интерактивном терминале.")
    count = input("Количество аккаунтов MAX [1/2, по умолчанию 1] > ").strip() or "1"
    if count not in ("1", "2"):
        raise SetupError("Укажите 1 или 2.")
    slots = list(range(1, int(count) + 1))
    with ExitStack() as stack:
        for i in [1, 2]:
            lock(stack, i)
            if (private_dir(i) / "settings.json").exists():
                raise SetupError(
                    "Настройка уже существует. Для другого проекта задайте новый MAX_BRIDGE_HOME."
                )
        async with AsyncExitStack() as resources:
            bots = []
            for i in slots:
                token = getpass(f"Токен нового Telegram-бота {i} (скрыт) > ").strip()
                bot = await resources.enter_async_context(Bot(token))
                me = await bot.get_me()
                if (
                    any(b.id == me.id for b in bots)
                    or (await bot.get_webhook_info()).url
                ):
                    raise SetupError(
                        "Нужен отдельный бот без webhook для каждого номера."
                    )
                print(f"Аккаунт {i} → @{me.username}")
                bots.append(bot)
            group = owner = second = None
            topics = []
            for i, bot in enumerate(bots, 1):
                print(f"Тема для аккаунта {i}")
                m = await identify(bot, group, owner)
                group, owner = m.chat.id, m.from_user.id
                if m.message_thread_id in topics:
                    raise SetupError("Выберите разные темы.")
                topics.append(m.message_thread_id)
            if input(
                "Разрешить ответы со второго профиля Telegram? [да/нет] > "
            ).strip().lower() in ("да", "yes", "y"):
                second = (await identify(bots[0], group, owner, True)).from_user.id
            common = dict(
                group=group, owner=owner, second=second, bots=[b.id for b in bots]
            )
            for bot in bots:
                if not await bridge.safe(bot, common):
                    raise SetupError(
                        "Проверьте состав группы, приватность, темы и статус ботов."
                    )
            print(
                "Группа:",
                m.chat.title,
                "Темы:",
                topics,
                "Профилей Telegram:",
                1 + int(bool(second)),
            )
            configs = []
            for i, bot in enumerate(bots, 1):
                print(
                    f"Откройте MAX для аккаунта {i} → Настройки → Устройства. Отсканируйте QR-код."
                )
                with chdir(private_dir(i)):
                    api = await bridge.auth(True)
                    try:
                        uid = api.me.contact.id
                        tail = str(
                            api.me.contact.phone or getattr(api, "phone", "") or ""
                        )[-4:]
                        if (
                            not uid
                            or not tail.isdigit()
                            or len(tail) != 4
                            or any(c["uid"] == uid for c in configs)
                        ):
                            raise SetupError(
                                "Номер не определён или повторяется. Проверьте сессии MAX."
                            )
                        if (
                            input(
                                f"Введите последние 4 цифры номера MAX для темы {topics[i - 1]} > "
                            ).strip()
                            != tail
                        ):
                            raise SetupError(
                                "Номер не совпал. Перед повтором проверьте сессию MAX."
                            )
                        configs.append(
                            dict(
                                common,
                                slot=i,
                                uid=uid,
                                token=bot.token,
                                inbox=topics[i - 1],
                                label=f"MAX {i}",
                            )
                        )
                    finally:
                        await api.stop()
            for bot, c in zip(bots, configs):
                if not await bridge.safe(bot, c):
                    raise SetupError("Состав группы изменился.")
                await bot.send_message(
                    group,
                    f"MAX {c['slot']} · Тема подключена. После запуска используйте кнопку «Ответить».",
                    message_thread_id=c["inbox"],
                )
            for c in configs:
                write_json(private_dir(c["slot"]) / "settings.json", c)
            print(
                "Готово. Запустите python manage.py run 1 и, если нужно, run 2 в другом терминале."
            )


async def execute(command, slot):
    if command == "setup":
        return await setup()
    with ExitStack() as stack:
        lock(stack, slot)
        stack.enter_context(chdir(private_dir(slot)))
        if not bridge.cfg.exists():
            raise SetupError("Сначала выполните python manage.py setup.")
        if command == "run":
            return await bridge.main()
        if command == "pins":
            await collect()
            if input("Создать темы для этих чатов? [да/нет] > ").strip().lower() in (
                "да",
                "yes",
                "y",
            ):
                if await bind():
                    raise SetupError("Нужно право «Управление темами».")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="MAX ↔ Telegram")
    parser.add_argument("command", choices=["setup", "run", "pins"])
    parser.add_argument("slot", nargs="?", type=int, choices=[1, 2], default=1)
    args = parser.parse_args()
    try:
        asyncio.run(execute(args.command, args.slot))
    except KeyboardInterrupt:
        sys.exit(130)
    except SetupError as e:
        sys.exit(str(e))
    except Exception as e:
        sys.exit(
            "Ошибка "
            + type(e).__name__
            + ". Проверьте подключение, настройки и права ботов."
        )
