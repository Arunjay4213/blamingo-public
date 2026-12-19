"""The issue's own script of zarr-python 4288, run on a tree mounted at /work: `from_array` of an array made with
`fill_value=42` and `attributes={"units": "K"}`, with no fill value, with `write_data=False`, and with an explicit
`fill_value=None`, the line the issue calls "the exact inverse". It is not a test and no suite reads it
(reading-rest-batch-2.md)."""

import zarr

src = zarr.create_array({}, shape=(4,), dtype="int32", fill_value=42, attributes={"units": "K"})
copy = zarr.from_array({}, data=src)
print(f"default: fill_value {copy.fill_value}, attrs {dict(copy.attrs)}")
meta_only = zarr.from_array({}, data=src, write_data=False)
print(f"write_data=False reads {meta_only[:].tolist()}")
explicit_none = zarr.from_array({}, data=src, fill_value=None)
print(f"fill_value=None: fill_value {explicit_none.fill_value}")
