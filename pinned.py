from bridge import Path, auth, blocked, cfg, json
from transport_max import MsgPackDictEncoding


async def collect():
    c = json.loads(cfg.read_text())
    captured = []
    original = MsgPackDictEncoding.decode

    def inspect(self, *args, **kwargs):
        data = original(self, *args, **kwargs)
        payload = data.get("payload")
        if isinstance(payload, dict) and isinstance(payload.get("folders"), list):
            captured.append(
                [x for f in payload["folders"] for x in (f.get("favorites") or [])]
            )
        return data

    MsgPackDictEncoding.decode = inspect
    a = await auth()
    try:
        if a.me.contact.id != c["uid"]:
            raise PermissionError()

        await a.get_folders()
        if not captured:
            raise RuntimeError("No folder data")
        ids = list(dict.fromkeys(captured[-1]))
        rooms = {r.id: r for r in a.chats or []}
        pending = []
        for chat in ids:
            room = rooms.get(chat) or await a.get_chat(chat)
            name = room.title
            if room.type == "DIALOG":
                user = await a.get_user(a.me.contact.id ^ chat)
                if user:
                    name = (
                        " ".join(filter(None, [user.first_name, user.last_name]))
                        or name
                    )
            if not name or blocked(name, getattr(room, "link", "")):
                raise ValueError("Check title")
            label = " ".join(name.split())[:48]
            pending.append(dict(chat=chat, label=label, kind=room.type))
        if len({x["label"] for x in pending}) != len(pending):
            raise ValueError("Duplicate title")
        print(
            c["label"], len(ids), [(x["label"], x["kind"]) for x in pending], flush=True
        )
        Path("pins.tmp").write_text(json.dumps(pending, ensure_ascii=False))
        Path("pins.tmp").replace("pins.json")
    finally:
        MsgPackDictEncoding.decode = original
        await a.stop()
