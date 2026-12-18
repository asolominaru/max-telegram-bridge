import msgpack
from pyromax.config import EncodingRegistry, ExtraConfig, WebSocketTransportConfig
from pyromax.encoding.MsgPack import MsgPackDictEncoding


def unpack(v):
    if isinstance(v, msgpack.ExtType) and v.code == 1:
        return unpack(msgpack.unpackb(v.data, strict_map_key=False))
    if isinstance(v, dict):
        return {unpack(k): unpack(x) for k, x in v.items()}
    if isinstance(v, list):
        return [unpack(x) for x in v]
    return v


original_decode = MsgPackDictEncoding.decode


def decode(self, *a, **kw):
    return unpack(original_decode(self, *a, **kw))


MsgPackDictEncoding.decode = decode


def options():
    return dict(
        encoding=EncodingRegistry.MsgPackDictEncoding,
        extra_config=ExtraConfig(
            transport=WebSocketTransportConfig(url="wss://api.oneme.ru/websocket")
        ),
    )
