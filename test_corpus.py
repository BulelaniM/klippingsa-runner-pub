import bot, json

src = bot.stage("sources", bot.gather_sources)
vids = src["vids"]
topic = src["topic"]
alias = {f"V{i}": v["id"] for i, v in enumerate(vids, 1)}
caps = {v["id"]: bot.captions(v["id"]) for v in vids}

corpus_lines = []
for a, v in zip(list(alias.keys())[:8], vids[:8]):
    lines = caps.get(v["id"]) or []
    c_text = bot.chunk_text(a, lines)
    if c_text.strip():
        corpus_lines.append(f"=== VIDEO {a} | channel {v.get('channel','')} | title: {v.get('title','')}\n{c_text}")

corpus = "\n\n".join(corpus_lines)
print("CORPUS LEN:", len(corpus))
print("SAMPLE:\n", corpus[:600])

prompt = f"TOPIC: {topic['topic']}\nBACKGROUND: {topic['summary']}\n\nTRANSCRIPTS:\n{corpus}"
print("PROMPT LEN:", len(prompt))

res = bot.ask(prompt, system=bot.MOMENTS_SYS, schema=bot.Moments)
print("RAW RES:", type(res), str(res)[:300])
