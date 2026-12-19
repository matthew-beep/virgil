# Virgil research agent: sources layer handoff

Dec 14, 2026 · @Matthew Herradura

## Goal and scope

Build the source layer of Virgil's research agent: pinned tools that pull Reddit posts and comments, TikTok transcripts and YouTube transcripts and comments, each returned as typed `SourceItem` records, with every paid or rate-limited call logged and budgeted. The first use case is basketball shoe research. The layer is generic, though: the planner, extraction and synthesis stages come later and consume SourceItems.

The work has two milestones and a hard checkpoint between them:

1. **Spike.** A standalone script inspects the Monid endpoints we plan to pin, makes one real run of each, and saves the inputs and outputs to JSON.
2. **Checkpoint.** Matthew reviews the captured schemas and outputs before any adapter is written. Several facts about the API are still unverified (see Monid API reference).
3. **Source layer.** The Monid client, `provider_calls` ledger, budget gate, pinned tools and per-endpoint adapters, all built against the captured outputs.

## Context: Virgil today

The repo is `matthew-beep/virgil`, a rebuild on FastAPI, PostgreSQL + ParadeDB, Qdrant, Redis, Celery and Next.js, with llama-server (llama.cpp) for inference. Read the repo's own CLAUDE.md and docs before writing code; where they disagree with this section, the repo wins.

What the source layer plugs into:

- **Tool registry.** Each area of `app/tools/` keeps an explicit `TOOLS` list per file, gathered by the area's `__init__.py` and then by `app/tools/__init__.py` (no decorator or directory scan). Every `Tool` declares `mutating` and `provenance`, one of `observed`, `documented` or `web`. Source tools are read-only (`mutating = False`) with provenance `web`: external, untrusted content. Agents name the tools they may use.
- **Agent loop.** `app/agents/base.py` cuts any one tool result over 9,000 characters of JSON (`MAX_RESULT_CHARS`), and an agent's results together get 36,000. A tool that reads something long hands it back in parts, as `fetch_page` does with `start`. A tool's `citation` gives `{url, title, date}` from its result, and the loop numbers it for the agent to cite.
- **Jobs.** `app/jobs.py` runs jobs with an SSE stream, cancel, deadline and an `events` log. A `decision_log` table records one row per step. A research run will be a job; this layer only needs a `job_id` to tag calls with.
- **Existing web stack.** SearXNG and Crawl4AI already run as services. They handle discovery and articles and are not part of this handoff.
- **Trust rule from the file architecture.** Fetched content is untrusted input. Tools return data only; nothing in a post, comment or transcript is ever treated as an instruction.

Sourcing plan this layer serves: SearXNG finds URLs, yt-dlp pulls YouTube captions locally, and Monid's free social API covers Reddit and TikTok. Reddit's own API closed to new apps on October 31, 2026, so Monid is the sanctioned route there.

## Monid API reference

Base URL `https://api.monid.ai`, Bearer auth with a workspace key (`monid_live_...`), read from the `MONID_API_KEY` env var. Facts below come from Monid's docs ([API overview](https://monid.ai/docs/api/overview), [start a run](https://monid.ai/docs/api-reference/runs/start-an-endpoint-run.md)) unless marked unverified.

| Call | What it does |
| --- | --- |
| `POST /v1/discover` | Natural-language endpoint search. Free. Not used at runtime. |
| `POST /v1/inspect` | Schemas, pricing notes and docs for one provider + endpoint. Free. |
| `POST /v1/run` | Runs an endpoint. Body: `provider`, `endpoint`, `input` (`body`, `queryParams`, `pathParams`), `maxCost`, `tag`. |
| `GET /v1/runs/:runId` | Run status and result; poll after a 202. |
| `POST /v1/runs/:runId/stop` | Stops a queued or running run. |
| `GET /v1/usage` | Run count and billed cost by day, provider and endpoint. |
| `GET /v1/wallet/balance` | Current balance. |

**Run behavior (documented):**

- Statuses: `READY`, `RUNNING`, `STOPPING`, `COMPLETED`, `FAILED`, `BLOCKED`, `STOPPED`, `TIMED_OUT`.
- `COMPLETED` only means the provider answered. It can wrap a provider 404, 429 or 500, so always check `providerResponse.httpStatus` and `output`.
- `maxCost: 0` allows only free runs. An estimate above `maxCost` returns 400 `MAX_COST_EXCEEDED` and charges nothing. `BLOCKED` is different: it comes from workspace budget and run-cap controls.
- 429 means rate limited: wait `Retry-After` seconds. 402 means low wallet balance. 408 `TIMED_OUT` is not charged.
- `idempotency-key` header: a repeated key returns the original run with no new charge. Keys are per workspace and last 7 days.
- `tag` is free text, 1–128 printable ASCII characters, set at creation.
- `output` is not normalized; it follows each provider's own schema.
- There is no endpoint for free-tier allowance remaining. Usage only reports billed runs.

**Free Social API ($0, launched December 7, 2026):**

- Reddit: `/free/reddit/search`, `subreddit-posts`, `post`, `comments`, `user`
- TikTok: `/free/tiktok/search`, `profile`, `videos`, `video`, `comments`, `transcript`
- YouTube: `/free/youtube/search`, `video`, `transcript`, `comments`, `channel`, `channel-videos`
- Published limits: 50 social calls per hour and 200 per day across all three platforms, 300 per day across all free tools, reset at 00:00 UTC (4pm Pacific). Empty results don't count. Free endpoints are throttled when over the limit, not billed.

**Unverified (from a Gemini summary; the spike must confirm):**

- Provider slug `sft` for the free endpoints
- Comment caps: 25 per call on Reddit, 20 on TikTok and YouTube
- Free `sft` runs are synchronous and take 3–7 seconds
- Whether `inspect` shows output shapes (the docs list only input schemas)

## Milestone 1: spike script

A standalone script, `scripts/spikes/monid_spike.py`, captures real inputs and outputs for the 11 endpoints we plan to pin. It spends about 15 free calls and nothing else. It imports nothing from the app, so it can run before any app code changes.

Endpoints to pin:

| Platform | Endpoints |
| --- | --- |
| Reddit | `search`, `post`, `comments` |
| TikTok | `search`, `video`, `transcript`, `comments` |
| YouTube | `search`, `video`, `transcript`, `comments` |

What the script does:

1. Calls `discover` once with "free reddit tiktok youtube social" to confirm the provider slug, and saves the result.
2. Calls `inspect` on each of the 11 endpoints and saves each response.
3. Runs the three `search` endpoints with the query "best outdoor basketball shoes".
4. Picks one result per platform for the detail endpoints. It looks for an ID or URL field in the search output; if it can't find one, it reads IDs from a `--ids` JSON file instead of guessing.
5. Runs each detail endpoint once.
6. Writes a `SUMMARY.md` (see below).

Rules for every run call:

- `maxCost: 0`, `tag: "spike"`, and an `idempotency-key` of sha256(provider + endpoint + canonical input JSON). Re-running the script must not spend new calls.
- Run calls go one at a time, at least 2 seconds apart. On a 429, honor `Retry-After` once, then stop and report.
- Handle a 202 by polling `GET /v1/runs/:runId` every 2 seconds for up to 60 seconds.
- Record wall-clock latency, HTTP status, run `status`, `providerResponse.httpStatus` and `billing` for each run.
- Hard stop after 20 run calls, whatever happens.
- The API key never appears in output files or logs.

Output goes to `scripts/spikes/out/monid/` (git-ignored): `discover.json`, `<platform>_<endpoint>.inspect.json` and `<platform>_<endpoint>.run.json`. `SUMMARY.md` gives, per endpoint:

- the input fields and which are required
- the top-level output keys, plus the item keys for list outputs
- the item count returned and whether there is a pagination cursor
- sort or limit parameters available (especially for comments)
- latency, sync or async, and cost
- for comments: the count returned and any cap
- for transcripts: whether timestamps are included, and the length in characters

The summary ends with a list of every unverified claim from the API reference, each marked confirmed, wrong or still unknown. **Stop after this milestone** and ask Matthew to review `SUMMARY.md`.

## Spike findings (Dec 14, 2026)

From `backend/scripts/spikes/monid_spike.py`; the captures are in `backend/scripts/spikes/out/monid/` (git-ignored). These override the guesses above.

- Provider slug is `sft`. Every endpoint is `POST` with a JSON `body`; no query or path params.
- All runs were synchronous (HTTP 200), 2.6–7.3 s by Monid's `createdAt`→`completedAt`, billed `billing.reportedCost = {value: 0, unit: "MICRO_DOLLAR"}`.
- Inputs: searches take `query` and `limit` (max 10; TikTok 20). Reddit search has `postedWithin` (`yesterday` … `all-time`), TikTok search has `postedWithin` and `sortBy`. Detail endpoints take one field, `post` or `video`, that accepts a URL or an ID. YouTube transcript takes an optional `language`.
- Reddit search needs every keyword in the post and defaults to the past month: the spike's query came back as a provider 404 until `postedWithin` was widened. `reddit_search` defaults to `this-year`.
- Comment caps are confirmed by the schemas: Reddit 25, TikTok and YouTube 20. No endpoint paginates and no comment endpoint sorts. Reddit comments are a flat list with `depth` and `parentId`.
- Transcripts return `segments[]` of `{startMs, durationMs, text}` plus the full `text` and `language`.
- The free tier's limits are shared with Monid's Instagram, X and LinkedIn tools: 50/hour, 200/day, 300/day across all `sft` endpoints. A private, deleted or unavailable target is a 404.
- `inspect` shows only input schemas, never output shapes.

## Milestone 2: source layer

Six pieces, built in this order. Each is small and testable without the network. Follow the repo's existing layout and naming; the module names below are suggestions.

### 1. Monid client

An async client (httpx) with `run(provider, endpoint, input, *, max_cost=0, tag, idempotency_key)` and `get_run(run_id)`. It polls 202 runs internally, with the same limits as the spike. It maps every outcome to a typed result or exception:

| Condition | Result |
| --- | --- |
| `COMPLETED` + provider 2xx | `RunResult` (output, cost, latency, run\_id) |
| `COMPLETED` + provider 404 or empty output | `RunResult` with `empty=True` |
| `COMPLETED` + provider 429 or 5xx | `ProviderError(http_status)` |
| HTTP 429 | `RateLimited(retry_after)` |
| 400 `MAX_COST_EXCEEDED` | `CostCeilingExceeded` |
| `BLOCKED` | `BudgetBlocked(reason)` |
| 402 | `WalletEmpty` |
| 408, `FAILED`, 5xx | `MonidUnavailable` |
| Other 4xx (bad key, bad input, retired endpoint) | `MonidRequestError` |

Monid mirrors a provider's status as its own HTTP status (a provider 404 arrives as HTTP 404 with a `COMPLETED` run body), so the client reads the body's run `status` first and only falls back to the HTTP status for error bodies.

### 2. `provider_calls` ledger

A Postgres table, one row per attempted call to an outside service that costs money or spends a quota, cache hits included. It is generic: Monid is its first provider, and a hosted LLM (DeepSeek or similar) or any other paid API can write to it later without a migration. Free services on central (SearXNG, Crawl4AI, llama-server) don't go here; the `events` log already covers them.

| Column | Meaning |
| --- | --- |
| `id` | uuid7, time-ordered |
| `provider` | `monid`, later `deepseek`, … |
| `endpoint` | the endpoint path, or the model for an LLM |
| `input_hash` | sha256 of provider + endpoint + canonical input JSON; also the cache key |
| `job_id` | nullable; no foreign key, so the row outlives its job |
| `external_id` | the service's own ID for the call (Monid's `runId`, an LLM response ID); nullable |
| `status` | our own outcome, not the provider's: `ok`, `empty`, `error`, `rate_limited`, `blocked`, `quota_exhausted` |
| `provider_http_status` | the upstream HTTP status, if any |
| `cost_micro_usd` | what the call cost, stored at call time; null when unknown |
| `cache_hit` | answered from the cache; spent nothing |
| `usage` | JSONB, what the provider meters: `{"results": 6}` for Monid, `{"input_tokens", "cached_tokens", "output_tokens"}` for an LLM |
| `latency_ms` | wall clock |
| `error` | short reason when status isn't `ok` or `empty` |
| `created_at` | |

Free-quota counts are derived from this table, since Monid exposes no allowance-remaining endpoint. When a provider needs typed, indexed fields that `usage` can't serve well, they go in a one-to-one extension table keyed by `provider_call_id` (e.g. `llm_call_details`), not in new columns here. Add the migration the way the repo does.

### 3. Cache

`fetch_cache`, a Postgres table keyed by `(provider, endpoint, input_hash)`, storing a fetcher's raw output with an expiry. It is generic, like the ledger: any fetcher can use it, free ones included (yt-dlp captions later, to save time and avoid YouTube blocking central's IP). In this milestone only Monid writes to it.

| Column | Meaning |
| --- | --- |
| `provider`, `endpoint`, `input_hash` | the primary key; `endpoint` is the operation (a Monid path, later e.g. `captions` for yt-dlp) |
| `resource_key` | nullable, indexed: what was fetched, independent of who fetched it, e.g. `youtube:transcript:<video id>`. Set by the tool, which knows the ID. |
| `output` | JSONB, the raw output, before any adapter; null when empty |
| `empty` | the source answered with nothing (a 404, no records) |
| `external_id` | the fetcher's ID for the call that filled the row (Monid's `runId`) |
| `fetched_at`, `expires_at` | |

- **TTLs**, by operation: search 24 hours; post, comments and video metadata 7 days; transcripts 30 days. Empty results are cached with the same TTL, so a deleted post isn't fetched again every time.
- **Raw output stays per provider.** Output formats differ by provider, so a row is only ever read by its own provider's adapter. "Do we already have this, from anyone?" is a lookup by `resource_key`, which returns the provider and endpoint so the caller picks the right adapter.
- **Shared across users.** Every pinned endpoint returns public content, and the free quota belongs to the one workspace key. Who asked is in the ledger (`job_id` → the job's user). The cache is internal: no API route lists it. A source that uses a user's own credentials (a future connector) must key its rows per user, by putting the user's ID in the hashed input.
- **Ledger.** The cache writes no ledger rows itself. On a hit, a Monid tool writes one with `cache_hit = true`, spending nothing; a free fetcher like yt-dlp writes none.
- A fresh fetch upserts over an expired row. Nothing else deletes rows yet.

### 4. Budget gate

`app/budget.py`, checked before every non-cached call. It keeps no state: each check counts rows in the `provider_calls` ledger.

- **Free social quota:** Monid calls in the last rolling hour and since 00:00 UTC. Stop at 45 per hour and 190 per day, leaving headroom for manual use; both are settings.
- **Paid spend:** `maxCost` is always 0 unless the job passes an explicit paid budget in USD. Nothing in this milestone sets one.

What counts, by ledger status. Cache hits never count.

| Status | Counts toward the free quota |
| --- | --- |
| `ok` | yes |
| `error` | yes (Monid doesn't say; counted to be safe) |
| `empty` | no (Monid doesn't count it) |
| `rate_limited`, `blocked` | no (Monid refused it) |
| `quota_exhausted` | no (our own refusal) |

The gate guards shared resources only. There is no per-job cap: how much to fetch in one run, and when to stop, is the research planner's call, with guardrails in its prompt or loop. A runaway job can spend at most the hourly limit each hour, and its deadline ends it.

The gate is plain functions per provider (`check_monid`), with the decision a pure function of the counts and the time. A second provider gets its own check; a general rule model waits until two or three real ones show what they share. If the ledger can't be read, the call is allowed and the failure logged: Monid's own throttle is the backstop, and free calls over its limit are throttled, not billed. Revisit that for a paid provider.

When a limit is hit, the check says which and when it resets: the hourly limit when enough calls age out of the hour, the daily one at 00:00 UTC. The tool returns that as a structured `quota_exhausted` result; it never raises into the orchestrator. The agent can then synthesize from what it already has.

### 5. Source items and adapters

`app/tools/sources/items.py`: Pydantic models, typed by media on a shared class per kind. (Named `SourceItem`, not Evidence: `Evidence` is already the orchestrator's per-turn findings.)

```
SourceItem         type, platform, id, url, text, posted_at, provider, run_id, fetched_at
├── Content        author{handle, display_name}, likes, comments, thumbnail_url, truncated
│   ├── RedditPost       + title, subreddit, upvote_ratio
│   ├── YouTubeVideo     + title, channel{id, name}, views, duration_seconds
│   └── TikTokVideo      + views, shares, duration_seconds, hashtags
├── Comment        parent_id, author, likes, replies
│   ├── RedditComment    + reply_to, depth
│   ├── YouTubeComment
│   └── TikTokComment
└── Transcript     parent_id, language, segments[{start_ms, duration_ms, text}]
    ├── YouTubeTranscript
    └── TikTokTranscript
```

- Code that needs only text, url and author takes a `SourceItem`; `Comment` covers every platform's comments; `RedditComment` adds threading.
- `type` (e.g. `reddit_comment`) tells a mixed list apart, so `list[AnySourceItem]` round-trips through JSON.
- `resource_key` is `<platform>:<kind>:<id>`, e.g. `youtube:transcript:IHByjDc0Qos`: the key `fetch_cache.by_resource` looks up.
- A class names the media, not the fetcher: a yt-dlp transcript is still a `YouTubeTranscript`, with `provider = "ytdlp"`.
- Field names follow Monid's outputs in snake_case, except where they'd clash: `parent_id` is always what an item belongs to (Monid's `postId`/`videoId`), and `reply_to` is the comment a Reddit comment answers (Monid's `parentId`). Comment authors, a plain string on Monid, become `{handle}` like everyone else's.
- Everything in `text`, titles and names is untrusted content: data, never instructions.

`app/tools/sources/adapters.py`: one pure function per endpoint from raw `output` to a list of one item class, collected in `MONID_ADAPTERS` by endpoint. Empty or missing output is `[]`; a missing field is `None`; an entry without an id is skipped. Specifics from the captures:

- Reddit comments drop `AutoModerator` and get a built link, `https://www.reddit.com/comments/<post>/_/<comment>/`.
- YouTube comments link to `watch?v=<video>&lc=<comment>`. TikTok comments and transcripts have no link (one needs the author's handle, which those endpoints don't return); the `TikTokVideo` has it.
- YouTube search cuts descriptions to ~100 characters, so its videos are `truncated`; fetch the video before relying on the text. Reddit and TikTok search return full text.
- YouTube comment dates are only accurate to the day.
- A transcript with no text is `[]`, so it's cached as empty.

Test fixtures are the spike captures trimmed to 3–4 items, with every handle, display name and creator code replaced (`user1`, `CODE2`, ...), since the repo is public.

### 6. Reader tools

Three tools, one file per platform in `app/tools/sources/` (`reddit.py`, `youtube.py`, `tiktok.py`), gathered into `sources.TOOLS`. `mutating = False`, provenance `web`.

| Tool | Monid calls | Returns |
| --- | --- | --- |
| `reddit_thread(post, start=0)` | post + comments (25) | the post, then its comments in parts |
| `youtube_video(video, start=0)` | video + transcript | details and description, then the transcript in parts |
| `tiktok_video(video, start=0)` | video + transcript | details and caption, then the transcript in parts |

`web_search_agent` gets all three next to `web_search` and `fetch_page`, with instructions to use them for Reddit, YouTube and TikTok links instead of `fetch_page` (which can't read those sites), to read only the one or two best, to skip videos in another language, to attribute opinions to whoever said them, and to keep findings under 300 words without headings. Its `max_steps` goes from 6 to 8 and its `max_tokens` from the default 1,024 to 2,048: findings from transcripts were cut off mid-sentence at 1,024. A post Monid cut at 1,000 characters carries a `text_cut` note saying the rest can't be read.

The searches (`reddit_search`, `youtube_search`, `tiktok_search`) and the comment tools (`youtube_comments`, `tiktok_comments`) wait for the research planner, the first thing that would use them. The adapters for all eleven endpoints already exist.

**IDs.** Each file turns a link into the platform's id (`post_id`, `video_id`): watch, youtu.be, shorts, embed and live links; old and new Reddit links, redd.it and `t3_` ids; TikTok `/video/<digits>`. The id is what's sent, so one item has one cache entry however it was linked. A link that doesn't parse (a Reddit `/s/` share link, a `vm.tiktok.com` short link) goes to Monid as given, without a `resource_key`.

**Pipeline** (`fetch.py`, `monid_fetch(endpoint, body, resource_key=)`):

1. Cache hit: one ledger row (`cache_hit`, status `ok` or `empty`, cost 0), adapt the stored output.
2. Gate refuses: one ledger row (`quota_exhausted`), return `Refused(limit, resets_at)`.
3. No `MONID_API_KEY`: fail with "sources aren't set up".
4. Call Monid: `sft`, `{"body": body}`, `maxCost` 0, tag = the job id or `chat`, idempotency key = sha256 of the input hash and the UTC date (Monid remembers a key for 7 days, so the bare hash would replay an old run after the cache expires).
5. On an error: one ledger row with its status. Monid's 429 returns `Refused` with its `Retry-After`; anything else fails the tool.
6. On an answer: cache it (empty answers too), one ledger row, adapt.

**Results.** Compact dicts, not SourceItems: url, title, date (the day), author or channel, the engagement counts Monid gives, `provider`, and the text. Run ids, fetch times, thumbnails and segments stay out. Each result fits under 8,500 characters of JSON, leaving room for the loop's `cite_as`: a transcript comes in parts of about 6,000 characters cut at a sentence or word, and a thread fills each part with as many comments as fit. A result that has more says `"more": "… ask again with start=N"`. Later parts drop the post body or description but keep url, title and date, so the citation number stays the same. Paging re-reads the cache, so it costs no Monid calls.

**Two calls at once.** Each reader's two Monid calls run together (`fetch.together`), since neither needs the other and each takes 2–13 s. Both are always waited for, so neither is cut off before its ledger row is written; when the post or video is missing or refused, the second call was spent for nothing (a missing post's comments answer empty, which the free quota doesn't count).

**Partial answers.** A refusal on the first call returns `{"status": "quota_exhausted", "limit", "resets_at", "note"}` as a successful result with nothing to cite. A missing post or video fails the tool. When only the second call (comments, transcript) is refused, fails or is empty, the tool still returns the post or video with a `note` saying why.

**Citations.** Each reader cites the thread or video: its result's top-level `url`, `title` and `date`. TikTok has no titles, so the caption's first line stands in, or "TikTok by @handle".

### 7. yt-dlp for YouTube

`youtube_video` reads with yt-dlp first (`app/tools/sources/ytdlp.py`), run on Virgil's own machine: free, and about 2 s a video against Monid's 9–11 s. Monid stays as the fallback. A spike on Dec 19 read six videos from a real trace this way, with no bot checks.

- **One extraction, both items.** yt-dlp's info gives the video's details (title, channel, views, likes, comment count, duration, upload time, full description, language), and one caption track is a plain download in `json3` (timed segments). Two cache rows under `provider = "ytdlp"`: `video` (7 days) and `transcript` (30 days), with the same `resource_key`s as Monid's copies. Only the fields the adapter reads are cached, not yt-dlp's whole info (formats, caption URLs).
- **Which captions.** English when there's any (manual, then the automatic original, then automatic), else the video's own language. English on a video in another language is YouTube's machine translation: the transcript carries `translated_from`, the tool result says names and numbers may be off, and `web_search_agent` is told to treat them as approximate. (The spike's Japanese video came back in English, with "HALI2" turned into "All-Pro Nitro 2".)
- **Order.** Cache, then yt-dlp, then Monid only when yt-dlp fails (an error, a bot check, a timeout of 30 s) or the link gave no id. When yt-dlp says a video is missing or has no captions, Monid isn't asked: its copy comes from the same captions.
- **Safety.** yt-dlp reads 1,000+ sites, so it only gets a `youtube.com/watch?v=<id>` address built from a parsed id, with only its YouTube extractor allowed, no config files, cookies or cache directory. One extraction at a time, so YouTube never sees a burst.
- **No JavaScript runtime.** Without one, yt-dlp warns that video formats may be missing; Virgil never downloads video, so that warning is dropped. With node it wanted to download a challenge solver from GitHub and still failed.
- **Ledger.** Each extraction writes one `provider_calls` row (`provider = "ytdlp"`, cost 0, cache hits too), so a run of bot checks (`blocked`) shows in the Monitor. The budget gate counts only Monid.
- **Off switch.** `YTDLP_ENABLED=false` sends YouTube straight to Monid, for when YouTube is blocking the address.
- **Version.** Pinned (`yt-dlp==2026.12.12`). YouTube changes often; when reads start failing, upgrade this first. The Monid fallback covers the gap.

## Non-goals

These are deliberately left for later handoffs:

- The research planner, claim extraction, aggregation and the comparison page. How much to fetch per run, and when to stop, is the planner's call, with guardrails in its prompt or loop, not in the source layer. Extraction also judges sponsorship per claim: whether the source has a financial tie to that product (affiliate links, discount codes, free product, a sponsor read). A keyword check can't tell an unrelated ad from a conflict of interest, so the source layer doesn't flag it.
- Local Whisper transcription, for videos without captions, and TikTok through yt-dlp. (yt-dlp captions for YouTube are §7.)
- SearXNG discovery and Crawl4AI articles, which already exist
- Runtime `discover` calls or letting the agent pick Monid endpoints itself
- Any paid Monid endpoint, paid budget UI, or wallet top-up
- The Monid MCP server, CLI or skill: the HTTP API only
- Monid webhooks, since central isn't reachable from the public internet

## Acceptance criteria and tests

Tests follow the repo's TDD approach: pure logic is tested directly, and the network is mocked at the client boundary. No test may call Monid.

**Milestone 1 is done when:**

- [ ] One run of the spike produces every inspect and run file plus `SUMMARY.md`, using 20 or fewer run calls
- [ ] A second run spends no new free calls (idempotency keys work)
- [ ] `SUMMARY.md` marks each unverified claim confirmed, wrong or unknown
- [ ] No API key appears in any output file

**Milestone 2 is done when:**

- [ ] Client tests cover every row of the outcome table, using recorded responses
- [ ] Gate tests cover the hourly and daily free limits, the UTC-midnight reset, and that cache hits and empty results don't count
- [ ] Each adapter has a fixture test built from spike output, and returns a valid `SourceItem` for every item
- [ ] A cache hit costs zero Monid calls and still writes a ledger row
- [ ] Every tool writes exactly one ledger row per call
- [ ] With the gate exhausted, a tool returns `quota_exhausted` instead of raising
- [ ] Every reader result fits the loop's 9,000-character cap, in parts when long
- [ ] One manual end-to-end check: asked about outdoor basketball shoes on r/BBallShoes, `web_search_agent` reads a thread with `reddit_thread` and cites it, with ledger rows tagged by job ID; asking again makes no new Monid calls

## Open questions

- Do the free comment endpoints take a sort parameter, and do they paginate past the reported caps of 20–25?
- Is any free endpoint asynchronous?
- Does the TikTok transcript come back for most videos, or often empty?
- Should SourceItems be persisted in their own table now, or only once extraction exists? The default is a model only, no table.
- Where should job context come from when a tool runs outside a job, such as in a plain chat turn? The default is `job_id = null` and the tag `chat`.
- **Reader tool.** A tool that reads long content (a long transcript, a big thread) against a question with the local model, in chunks, and returns the relevant quotes instead of every part. It would save the agent's result budget and steps. Costs: llama-server has one slot (`-np 1`), so each chunk queues behind the agent's own calls, and a summary loses detail the agent might have wanted. It overlaps with claim extraction, so it belongs with that work; it would be a tool, not a nested agent.

## Claude Code prompt

Export this doc as Markdown to `docs/specs/research-sources.md` in the repo, set `MONID_API_KEY` in your local env, then paste:

```markdown
Read docs/specs/research-sources.md. It specs the source layer for Virgil's research agent: pinned Monid tools for Reddit, TikTok and YouTube, a provider_calls ledger, a cache, a budget gate, and adapters into typed SourceItem models.

Before writing code, read CLAUDE.md and the repo's existing tool registry, jobs module and migrations, so new code follows their conventions. If the repo contradicts the spec's Context section, the repo wins; tell me where.

Do Milestone 1 only:
1. Write scripts/spikes/monid_spike.py exactly as specced. It must not import app code. Add scripts/spikes/out/ to .gitignore.
2. Show me the script and wait for my go-ahead before running it. It calls a live API.
3. After I say go, run it once, then run it again to confirm the second run spends no new calls.
4. Show me SUMMARY.md, including the confirmed/wrong/unknown list for the unverified claims.

Then stop. Do not start Milestone 2 until I've reviewed the summary. Rules throughout: maxCost 0 on every run, never log or write the API key, and stop on a second 429 instead of retrying.
```

After the review, start Milestone 2 with: "Milestone 1 reviewed. Corrections: \<notes>. Start Milestone 2, one piece at a time in the spec's order, with tests first for each piece. Stop after the client and ledger for a check-in."
