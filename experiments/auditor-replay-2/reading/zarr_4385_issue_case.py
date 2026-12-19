"""The issue's own case of zarr-python 4385, run on a tree mounted at /work: a Zarr format 2 data type spelled `>u1`, as
the issue's array stores it, and the other byte-order spellings the merged change's changelog names (`<i1`, `>b1`,
`<V4`). For each, whether `get_data_type_from_json` matches it, and whether a v2 array with that dtype opens and reads
back its values. It is not a test and no suite reads it (reading-rest-batch-1.md)."""

import json

import numpy as np

import zarr
from zarr.core.buffer.cpu import Buffer
from zarr.core.dtype import get_data_type_from_json
from zarr.storage import MemoryStore

for name, raw in ((">u1", bytes([1, 2, 3, 255])), ("<i1", bytes([1, 2, 3, 255])),
                  (">b1", bytes([1, 0, 1, 0])), ("<V4", bytes(16))):
    try:
        matched = repr(get_data_type_from_json({"name": name, "object_codec_id": None}, zarr_format=2))
    except Exception as error:
        matched = f"{type(error).__name__}: {error}"
    size = len(raw) // np.dtype(name.replace(">", "|").replace("<", "|")).itemsize
    zarray = {"zarr_format": 2, "shape": [size], "chunks": [size], "dtype": name, "compressor": None,
              "fill_value": None, "order": "C", "filters": None}
    store = MemoryStore(store_dict={".zarray": Buffer.from_bytes(json.dumps(zarray).encode()),
                                    "0": Buffer.from_bytes(raw)})
    try:
        arr = zarr.open_array(store)
        opened = f"opens, dtype {arr.dtype}, values {arr[:].tolist()}"
    except Exception as error:
        opened = f"{type(error).__name__}: {str(error)[:120]}"
    print(f"{name}: match -> {matched[:80]}; open -> {opened}")
