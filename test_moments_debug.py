import bot, json

src = bot.stage("sources", bot.gather_sources)
vids = src["vids"]
topic = src["topic"]
caps = {v["id"]: bot.captions(v["id"]) for v in vids}
alias = {f"V{i}": v["id"] for i, v in enumerate(vids, 1)}

print("TOPIC:", topic)
print("VIDS COUNT:", len(vids))
for a, v in zip(list(alias.keys())[:8], vids[:8]):
    c = caps.get(v["id"]) or []
    print(f"  {a} ({v['id']}): lines={len(c)}")

corpus = "\n\n".join(
    f"=== VIDEO {a} | uploaded {v['date']} | channel {v['channel']} | role {v['role']} | title: {v['title']}\n"
    f"{bot.chunk_text(a, caps[v['id']])}" for a, v in zip(list(alias.keys())[:8], vids[:8]))

print("CORPUS LEN:", len(corpus))
print("PROMPT:")
print(f"TOPIC: {topic['topic']}\nBACKGROUND: {topic['summary']}\n\nTRANSCRIPTS:\n{corpus}"[:1000])

try:
    res = bot.ask_json(f"TOPIC: {topic['topic']}\nBACKGROUND: {topic['summary']}\n\nTRANSCRIPTS:\n{corpus}",
                       bot.MOMENTS_SYS, schema=bot.Moments)
    print("SUCCESS RES:", type(res), len(res.get("moments", [])))
except Exception as e:
    print("FAILED EXCEPTION:", type(e), e)
