import json, pathlib

d = pathlib.Path("data/lightrag")

chunks = json.loads((d / "kv_store_text_chunks.json").read_text(encoding="utf-8"))
print("чанков в хранилище:", len(chunks))
print("макс. токенов в чанке:", max((v.get("tokens", 0) for v in chunks.values()), default=0))
print("примеры file_path:", {v.get("file_path") for v in list(chunks.values())[:5]})

vdb = json.loads((d / "vdb_chunks.json").read_text(encoding="utf-8"))
print("векторов чанков:", len(vdb.get("data", [])))