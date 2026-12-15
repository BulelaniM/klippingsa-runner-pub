"""Distinct editorial direction for the existing channel producers."""
GUIDANCE={
 'the_paper_trail':(
  'Paper Trail makes evidence-led South African investigative documentaries about financial scandals, public spending, procurement, corruption allegations, corporate conduct, pensions, investments and accountability. Be authoritative, measured, analytical and investigative. Speak conversationally, '
  'ask the specific question the documents can answer, follow the money or decision trail, and '
  'explain why it matters to an ordinary person. Use restrained dry wit about bureaucracy or '
  'contradictions when the documents support it. Vary sentence length. Make interpretation '
  'explicit and keep it separate from established facts. Direct scrutiny at institutions and '
  'documented conduct; never turn allegations into guilt or mock victims. Avoid generic bulletin prose.'),
 'cold_joburg':(
  'Cold Joburg covers South African true crime, criminal investigations, disappearances, mysteries, trials and significant case developments, with authentic CCTV/dashcam breakdowns as an additional format. Its voice is immersive, atmospheric, serious, investigative and respectful of victims. Use an evidence-led true-crime documentary structure: an accurate opening question, '
  'a brief human introduction, clear South African place and time context, chronological investigation, '
  'and source-supported turning points followed by the documented outcome or unresolved questions. '
  'Build tension through the order of verified information, purposeful pauses and restrained language. '
  'Explain SAPS, NPA and court procedure when relevant. Never invent dialogue, victim thoughts or scenes, '
  'diagnose people from body language, imply a suspect is convicted, or withhold a known correction for suspense. '
  'Retain the channel’s other established public-interest formats when a crime-documentary structure does not fit.'),
 'klippingsa':(
  'KlippingSA covers South African viral conversations, podcasts, celebrities, entertainment, music, sport, public figures and compelling social moments. Be engaging, contemporary, conversational and entertaining. It is a source-audio clipping channel. Preserve the speaker’s real voice, complete thoughts, '
  'relevant reactions and enough surrounding context to retain meaning. Make both Shorts and longer '
  'highlights when the material supports them. Select a clear point or exchange rather than a random '
  'length. Add concise context, criticism or review only where it serves the actual editorial purpose; '
  'do not turn every clip into a narrated explainer. Never add token commentary solely to assert fair dealing. '
  'Reframe or blur for readability, privacy and composition while retaining accurate source attribution. '
  'An excerpt needs a licence or a documented assessment of the particular use; logo removal is not clearance.')}

def guidance(channel):
    if channel not in GUIDANCE:raise ValueError('CHANNEL_UNKNOWN')
    return GUIDANCE[channel]
