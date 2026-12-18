from bridge import Bot, Path, Routes, asyncio, cfg, check_bot, json, safe


async def bind():
    c = json.loads(cfg.read_text())
    pins = json.loads(Path("pins.json").read_text())
    r = Routes("routes.db")
    async with Bot(c["token"]) as b:
        check_bot(c, await b.get_me())
        if not await safe(b, c):
            raise PermissionError()
        if not (await b.get_chat_member(c["group"], b.id)).can_manage_topics:
            print("waiting for manage_topics", flush=True)
            return 2
        for item in pins:
            if r.thread(item["chat"]):
                continue
            if not await safe(b, c):
                raise PermissionError()
            topic = await b.create_forum_topic(c["group"], item["label"])
            tid = topic.message_thread_id
            r.db.execute("INSERT INTO topics VALUES(?,?)", (item["chat"], tid))
            print("bound", tid, flush=True)
            await b.send_message(
                c["group"],
                "Закреплённый чат MAX · "
                + item["label"]
                + "\nНовые сообщения появятся здесь. Всё, что ты напишешь в этой теме, уйдёт в этот чат MAX.",
                message_thread_id=tid,
            )
            await asyncio.sleep(2)
        return 0
