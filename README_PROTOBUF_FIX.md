# Protobuf compatibility update

## What changed
- Removed the `google.protobuf.runtime_version` import and generated-runtime validation from the canonical generated modules. The serialized descriptors, message definitions, descriptor-pool registration, and builder calls are preserved.
- Added snake_case canonical module names:
  - `thunder_ff_pb2.py`
  - `zx_team_pb2.py`
  - `zx_ff_pb2.py`
  - `info_clan_pb2.py`
  - `req_clan_pb2.py`
- Kept the original mixed-case filenames as compatibility shims so older imports continue to work.
- Updated project imports and dynamic module purge names in `main.py`, `br_engine.py`, and `runner.py`.
- No game, bot, API, networking, or business logic was intentionally changed.

## Protobuf version / blackboxprotobuf
Do not force `protobuf==7.x` just to satisfy the generated files. This patch removes their dependency on `google.protobuf.runtime_version`, allowing the protobuf version selected alongside `blackboxprotobuf` to be used, provided it supports the generated descriptor/builder APIs. No dependency file was included in the upload, so no package pins were changed.

## Validation performed
- All supplied Python files parse and compile.
- Canonical and legacy protobuf module imports succeed in the available environment (protobuf 6.33.6).
- Representative protobuf messages serialize and parse successfully.
- This is not a Railway deployment test and does not verify every third-party dependency.

## Apply
Upload the contents of this folder to the project root, preserving filenames. Keep both canonical snake_case modules and legacy shim files.
