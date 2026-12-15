import bot, json

src = bot.stage("sources", bot.gather_sources)
vids = src["vids"]
topic = src["topic"]
alias = {f"V{i}": v["id"] for i, v in enumerate(vids, 1)}
caps = {v["id"]: bot.captions(v["id"]) for v in vids}

valid_vids = [v for v in vids if caps.get(v["id"]) and len(caps[v["id"]]) > 0]
print(f"TOTAL VIDS: {len(vids)}, VIDS WITH CAPTIONS: {len(valid_vids)}")

corpus_entries = []
for a, v in zip(list(alias.keys())[:8], valid_vids[:8]):
    lines = caps[v["id"]]
    ct = bot.chunk_text(a, lines)
    if ct.strip():
        corpus_entries.append(f"=== VIDEO {a} | uploaded {v.get('date','')} | channel {v.get('channel','')} | role {v.get('role','')} | title: {v.get('title','')}\n{ct}")

corpus = "\n\n".join(corpus_entries)
print("CORPUS CHARS:", len(corpus))
print("CALLING ASK_JSON...")

raw = bot.ask_json(f"TOPIC: {topic['topic']}\nBACKGROUND: {topic['summary']}\n\nTRANSCRIPTS:\n{corpus}",
                   bot.MOMENTS_SYS, schema=bot.Moments)

print("MOMENTS COUNT:", len(raw.get("moments", [])))
print("FIRST MOMENT:", raw.get("moments", [])[0] if raw.get("moments") else "NONE")
