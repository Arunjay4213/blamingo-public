"""The issue's own case of zarr-python 4316, run on a tree mounted at /work: an orthogonal set mixing numpy index
arrays and an integer on a sharded array, which the issue reports fails with "shape mismatch". It prints whether the
set succeeds and gives the values numpy's orthogonal set gives. It is not a test and no suite reads it
(reading-rest-batch-2.md)."""

import numpy as np

import zarr
from zarr.codecs import BytesCodec, ShardingCodec
from zarr.storage import MemoryStore

a = zarr.create_array(
    MemoryStore(), shape=(4, 4, 4), chunks=(2, 4, 4), dtype="int32",
    serializer=ShardingCodec(chunk_shape=(2, 2, 2), codecs=(BytesCodec(),)),
    compressors=None, fill_value=0,
)
a[:] = np.arange(64, dtype="int32").reshape(4, 4, 4)
expected = np.arange(64, dtype="int32").reshape(4, 4, 4)
expected[np.ix_([3, 1, 2], [1], [0, 2])] = np.arange(6, dtype="int32").reshape(3, 1, 2)
try:
    a.oindex[np.array([3, 1, 2]), 1, np.array([0, 2])] = np.arange(6, dtype="int32").reshape(3, 2)
    print("set ok; values match numpy's orthogonal set:", bool((a[:] == expected).all()))
except Exception as error:
    print(f"{type(error).__name__}: {error}")
