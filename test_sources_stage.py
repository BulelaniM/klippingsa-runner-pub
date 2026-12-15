import bot, json

data = json.loads(open("work/runs/20261106_1636/sources.json", encoding="utf-8").read())
topic = data["topic"]
vids = data["vids"]
alias = {f"V{i}": v["id"] for i, v in enumerate(vids, 1)}
caps = {v["id"]: bot.captions(v["id"]) for v in vids}

corpus_parts = []
for a, v in zip(list(alias.keys()), vids):
    txt = bot.chunk_text(a, caps.get(v["id"], []))
    if txt.strip():
        corpus_parts.append(f"=== VIDEO {a} | title: {v.get('title','')}\n{txt}")

corpus = "\n\n".join(corpus_parts)
print("CORPUS LEN:", len(corpus))

prompt = f"TOPIC: {topic['topic']}\nBACKGROUND: {topic['summary']}\n\nTRANSCRIPTS:\n{corpus}"
print("PROMPT LEN:", len(prompt))

raw = bot.ask_json(prompt, bot.MOMENTS_SYS, schema=bot.Moments)
print("RAW MOMENTS COUNT:", len(raw.get("moments", [])))
