# Free research development implementation — 26 October 2026

Work from `C:\Users\Bulel\sa_viral_bot_dev_planv2_gate_20261014_172223`.
The consolidated evidence lives in `reports/plan_v3_free_complete_20261026/`.
Check `FINAL_PLAN_V3_COMPLETION_REPORT.md` there for the actual latest results,
limitations and review-only production proposal.

## Safe verification

```powershell
python scripts/verify_free_complete.py
```

This allowlisted runner isolates each suite in a separate process and runs suites
sequentially, including scheduler stress. Its inherited guard refuses external
network/DNS, live bot commands, remote media, provider subprocesses and Windows
controller/task commands. It records exit codes, per-test JUnit evidence, durations,
skips, all attempts and latest results in `test_ledger.json`. Synthetic media tests
may use the installed local FFmpeg. The standalone `test_search.py` is a live
YouTube probe and is excluded. No dependencies are installed by verification.

The existing Python 3.11 environment includes Pillow, FFmpeg/ffprobe, pytest,
yt-dlp, google-genai and httpx. Research uses stdlib plus optional existing Pillow
and yt-dlp; missing optional capabilities degrade or refuse safely. No new
research dependency is required. `dependencies.json` records detected versions.

## Commands and defaults

```powershell
python bot.py doctor
python bot.py research-doctor
python bot.py search "South Africa public accountability" --hours 48 --json
python bot.py scan --query "South Africa public accountability"
python bot.py dossier --top 1
python bot.py dossier TOPIC_ID --assets
python bot.py add-url "https://x.com/ACCOUNT/status/PUBLIC_POST_ID"
```

`doctor` performs local checks and reports configured/disabled providers. Explicit
`doctor --reachability` or `research-doctor --reachability` probes public research
feeds. It does not update yt-dlp, synthesize speech, download a video, call Gemini
or exchange YouTube tokens. Search/scan are explicit public-network operations;
the completion campaign verifies them with fixtures only. `add-url` validates
public DNS and stores the URL as an unverified lead without fetching metadata.

`config/search.json` is validated strictly. `use_multi_source=false` preserves
the original run discovery path and exact `search_meta`, `search_ids` and
`news_headlines` contracts. Setting it true explicitly selects the free discovery
bridge into the existing producer. Empty results stop that bridge without a paid
fallback. All five existing tiers and bounded concurrent rendering are preserved.
No heavy cycle was executed during this campaign.

Google News ZA search and ZA top-story RSS are keyless defaults for explicit
research commands. GDELT, RSS autodiscovery, Trends, automated social metadata,
Wikimedia and asset/article downloads default off. Publisher RSS/Atom feeds must
be configured or discovered from owner-configured publisher pages, then checked
for validity and permissions; this release makes no live feed-availability claim.
GDELT requests are spaced by at least five seconds. Source timeouts are at most
ten seconds, retries at most two, and search has a global process deadline.

Paid, Gemini dossier and X request budgets are zero. Instagram/X API enablement
is rejected until a separately reviewed free entitlement implementation exists.
The Instagram rolling hashtag guard is implemented independently and does not
contact Instagram. The future YouTube client interface requires explicit verified
free entitlement, shares persistent budgets by project and caps `search.list` at
30/day across destinations. Its mostPopular/playlist alternatives and caching
are fixture-tested. It never discovers or exchanges credentials automatically.
Existing legacy Gemini routes remain; their account billing status is unverified.

## Persistent contracts

`work/research/research.sqlite3` is created idempotently. Tables hold normalized
topic items, topics, hourly heat snapshots, covered-topic evidence, caches,
provider circuit/pacing state, shared budgets, hashtag guards and an operation
ledger. Canonicalization removes known trackers and preserves meaningful query
parameters. Topic grouping checks dates, numeric anchors and entity identities;
wire copies remain one corroboration family. Heat is explainable and bounded
0–100. Unknown dates do not masquerade as recent events.

Research topic identity and the captured evidence snapshot follow the selected
topic through fresh or resumed production plans. Covered-topic snapshots are
recorded only after an upload requests Private, returns a valid video ID, and
the successful upload receipt is saved locally. Visibility read-back can still
be pending; its actual verification status stays explicit, and the saved receipt
prevents another upload of the same output. `scan` never calls an upload API.
Repeated coverage remains skipped until the
conservative new-source/new-claim threshold is met. Topic grouping and
significance remain heuristics; owner/editorial review of discoveries is needed.

`logs/search_log.jsonl` records provider timing, cache, counts and reason codes
without raw queries, article bodies, URLs with credentials, headers or API values.
Dossiers are versioned JSON in `dossiers/`. Default output is explicitly degraded
heuristic research. It retains claims, contradictions, denials/right of reply,
qualifications, source timestamps, entities, risks and writing rules. It does not
invent narration to pass documentary gates. Verbatim linked quotes must be exact
substrings of fetched source text and no more than 25 words.

Article fetching requires `article_fetch_enabled=true` and `--fetch-articles`.
It validates public DNS/IP on every redirect, pins validated addresses, checks
robots, observes two-second domain pacing, skips paywalls and enforces eight
articles, 2,000-character excerpts, 24-hour cache and seven-day body purge.
Source attribution establishes what a speaker or police statement said; it does
not prove guilt. Unsupported social claims remain unverified.

## Story assets and editing

`dossier TOPIC_ID --assets` creates honest source/text cards and immutable
topic-scoped manifests under `assets/overlays/TOPIC_ID/`. Optional
`--fetch-assets` also requires reviewed `wikimedia_enabled` and/or
`asset_download_enabled` config. Commons/Wikipedia discovery records rights and
identity leads; names and search matches alone cannot approve a real person.
Unverified identity or unknown rights remains link-only/review. Video references
remain link-only. Watermarks and full originals are preserved.

Existing Pillow creates previews and bounded derivatives. Background removal is
limited to simple uniform borders, with explicit derivative permission; complex
photos remain crops/review. Every beat receives a neutral fallback when an
authentic approved subject image is unavailable. Manifests include source,
license, author, attribution, hashes, dimensions, beat/entity IDs and usage.

`sources.assets.story_asset_directive(handoff)` supplies `story_assets` rows.
Attach those rows to the corresponding existing edit item. Opt-in
`story_assets_enabled=true` allows `edit_compiler.attach_story_assets` to carry
them around model schemas and bind them to actual rendered-part timing. Python
owns exact placement and duration, safe zones, source credits and derivative
hash checks. Native motion candidates pass through the existing visual adapter
with canonical event IDs and correct short/long render kind. No new renderer
replaces the five tiers. Source decode proof and critical audio checks still
block uploads. Documentary prebuild still requires 850 narrated words, eight
VO beats, three valid resolved research URLs and the applicable four-source gate.
Podcast coming-soon montage completeness and real editorial quality remain
subject to the explicit blockers in the completion report.

## Channels and PC scheduling

Paper Trail (`UCWQzOn4vgTXRj0cbKOQDhSw`) is the owner-provided active destination.
Cold Joburg (`UCKddrIk8tdszpd8yYCahTVw`) remains pending connection/approval.
Their local profiles/palettes are separate; they are not a verified Channel Kit.
Set an intended `youtube_channel_id` and shared Cloud `youtube_project_id` only
after review. Missing project metadata blocks quota-accounted API operations.
Uploads require an exact
authenticated channel match and private visibility; missing/pending/mismatched
identity fails closed. Existing upload-only OAuth grants may lack read-only
identity scope and require future explicit authorization. No token exchange or
upload was performed. Source/rights and content gates remain effective.

The weekly window remains Wednesday 12:00 to Thursday 06:00,
Africa/Johannesburg. Supervisor/controller/tasks stay disabled. New resource
policy checks exact executable, owner/session, PID creation identity, instance,
idle state, foreground/save state and fresh post-stop evidence. A verified
Windows evidence collector is still absent, so real stopping defers safely.
Only actually closed owned processes qualify for durable restart notices.
There is no automatic ESB/MuMu/Evony relaunch or force kill.

## Migration, rollback and deployment review

The package contains development deltas, diffs and expected hashes. It is a
review artifact. Port each reviewed change onto a separately backed-up production
checkout after explicit deployment approval; production and development can
have different base hashes. Preserve credentials, real config, state and media.
Deploy research modules/config off first, then reviewed producer/upload/worker
changes, and run the guarded offline campaign. Back up SQLite using its backup
API before any migration. New research tables are additive `CREATE IF NOT EXISTS`.
Rollback restores the exact backed-up files and database snapshot with jobs
disabled, then reruns local health checks. Retain reports and original assets.
The current campaign does not enable scheduled tasks or perform deployment.
