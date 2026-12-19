import numpy as np

import zarr
from zarr.codecs import BytesCodec, ShardingCodec
from zarr.storage import MemoryStore


def make():
    a = zarr.create_array(
        MemoryStore(), shape=(4, 4, 4), chunks=(2, 4, 4), dtype="int32",
        serializer=ShardingCodec(chunk_shape=(2, 2, 2), codecs=(BytesCodec(),)),
        compressors=None, fill_value=0,
    )
    a[:] = np.arange(64, dtype="int32").reshape(4, 4, 4)
    return a


def try_set(label, selection, value):
    a = make()
    try:
        a.oindex[selection] = value
        print(f"{label}: accepted")
    except Exception as error:
        print(f"{label}: {type(error).__name__}: {str(error)[:90]}")


rows, deps = np.array([3, 1, 2]), np.array([0, 2])
try_set("ticket's call, value (3, 2)", (rows, 1, deps), np.arange(6, dtype="int32").reshape(3, 2))
try_set("same call, value (2, 3)", (rows, 1, deps), np.arange(6, dtype="int32").reshape(2, 3))
try_set("same call, value (3, 2, 1)", (rows, 1, deps), np.arange(6, dtype="int32").reshape(3, 2, 1))
try_set("same call, value (6,)", (rows, 1, deps), np.arange(6, dtype="int32"))
