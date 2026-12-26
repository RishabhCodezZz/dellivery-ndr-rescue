# Dellivery NDR Rescue

When a cash-on-delivery parcel can't be delivered, this app chats with the customer in English, Hinglish, Hindi or Tamil, agrees on a fix and saves it in Dellivery's TMS (their parcel system).

**Try it:** https://dellivery-ndr-rescue-livid.vercel.app. Pick a problem and a language, then chat as the customer. The staff screen is at `/ops`. It needs the staff password, which is not in this repository.

**Read first:** [the discovery note](docs/discovery.md), two pages on who this is for, how we measure it and what could go wrong.

**Then:** [ARCHITECTURE.md](ARCHITECTURE.md), how it is built and why.

## Test logins

| Who | Where | Login |
|---|---|---|
| Customer | `/` on the live site | None needed |
| Staff | `/ops` | Only a password, no username. It is in the submission form, not in this public repository |
| Judges' automatic tests | `/api/eval/...` | Your own TMS key, see [the test connection](#for-the-judges-the-test-connection) |

On your own computer, the staff password is whatever you put in `STAFF_PASSWORD`.

## How it works

```mermaid
flowchart TD
    tms["Dellivery's TMS<br/>(parcel system)"]
    agent["Agent<br/>checks the rules, asks for one yes"]
    chat["Customer's web chat"]
    reader["Message reader<br/>hides private details, then word rules or AI"]
    db[("Postgres<br/>chats, timeline, unsaved fixes")]
    ops["Staff screen<br/>all chats, takeover, results"]

    tms -->|"1. failed delivery"| agent
    agent -->|"2. question"| chat
    chat -->|"3. answer"| reader
    reader -->|"4. meaning"| agent
    agent -->|"5. fix, after a yes"| tms
    agent <--> db
    db <--> ops
```

1. The TMS tells us about a failed delivery (webhook). A timer also checks, in case that message is lost.
2. The first question fits the reason. Someone with a wrong address is asked for the address, not for a day.
3. Phone numbers, addresses and the customer's name are hidden before the AI sees a message.
4. The AI only picks meanings from a fixed list. Our own code decides what happens, and we wrote every automatic reply in advance, so the AI cannot promise a discount.
5. Each fix is stored with its own number before it is sent. A retry uses the same number, so the TMS does not save it twice.

| File | Job |
|---|---|
| `app/tms.py` | Talks to the TMS: retries, the limit of 30 requests a minute, one unique number per save |
| `app/understand.py` | Hides private details, then works out the meaning (word rules for plain messages, AI models on Groq for the rest) |
| `app/agent.py` | Applies Dellivery's rules and decides what happens next |
| `app/replies.py` | Every sentence we can send, in four languages |
| `app/voice.py` | Reads our messages aloud (the Listen button) with a Murf Falcon voice |
| `app/db.py` | Stores chats and the timeline (Postgres, or a local file while developing) |
| `app/main.py`, `app/pages/` | The website: customer chat, Admin access and its login, judges' test hooks and the background clock |
| [`docs/design.html`](docs/design.html) | Our plan in pictures, from 23 December (download it and open it in a browser). It says there is no voice; we added the Listen button later |
| `vercel.json` | The timer that wakes the site every 15 minutes, and where it runs |

## For the judges: the test connection

It is on when `EVAL_HOOKS=1`, as on the live site. Put your own TMS key and a failed delivery's AWB here:

```bash
SITE=https://dellivery-ndr-rescue-livid.vercel.app

# 1. Start the chat. The parcel is read from the TMS with your key
curl -X POST $SITE/api/eval/conversations -H "Content-Type: application/json" \
  -d '{"awb": "YOUR_AWB", "tms_api_key": "YOUR_TMS_KEY"}'
# {"conversation_id": "...", "messages": [{"text": "Hi, this is Dellivery. ..."}]}

# 2. Send one customer message
curl -X POST $SITE/api/eval/conversations/CONVERSATION_ID/messages -H "Content-Type: application/json" \
  -d '{"text": "tomorrow evening"}'
# {"messages": [{"text": "Delivery on ..., evening. Is this correct? (Yes / No)"}]}
```

- Step 2 answers after the TMS has replied to the save. If the TMS stays down for over a minute, the answer says the fix is noted but not saved yet, and we try again later.
- After an address or online payment is saved, we still ask for a day, because the TMS books no new delivery by itself.
- After the reply to a STOP, or while a person has taken over, no more messages come back.
- Problems: 401 means the TMS refused the key, 404 that it has no failed delivery with that AWB, and 503 that it is not answering.

## Feature status

| | Feature | Status |
|---|---|---|
| M1 | Discovery note | Done: [docs/discovery.md](docs/discovery.md) |
| M2 | TMS client: retries, request limit, pages, no double saves | Done |
| M3 | Conversation agent: a first question for each reason, four languages, confirmation, one reminder, polite close | Done |
| M4 | Save to the TMS, and a timeline for each parcel | Done |
| M5 | Staff screen: filters, chat view, takeover, results | Done |
| M6 | Safety: private details hidden, no false promises, STOP | Done, with the limits listed [below](#known-limits) |
| G1 | Test on the 300 sample chats, and cost per rescue in rupees | Done. The cost covers only the AI |
| G2 | Settings for each brand | Not built |
| Bonus | Pincode check | Done, live |
| Bonus | Replies in Hindi and Tamil script | Done, live |
| Bonus | Phone call to customers who don't reply | Not built. The Listen button is not a phone call |

## Bonus features

| Feature | Try it on the live site |
|---|---|
| **Pincode check** with the TMS, before we accept an address | Choose "My address was wrong" and send `Flat 12, Rose Apartments, near City Mall, 560001`. The practice TMS does not deliver there, so we ask for another pincode. Then send `400013` |
| **Replies in Hindi and Tamil script** | Choose हिन्दी or தமிழ், or just write in that script and the chat switches |

Extra: a Listen button reads our messages aloud. It is not a phone call. We have not built calls to customers who don't reply, or separate settings for each brand.

## Test results

Measured on 25 December 2026.

| Test | Result |
|---|---|
| Automatic tests (`pytest`), run again on 26 December | 935 passed. 9 skipped: 7 need a Postgres database, 2 don't apply |
| 300 sample chats, right outcome | 300 of 300 |
| 16 hard messages that are not in the samples | First AI model 16, the two backup models 15 or 16, word rules alone 5 |
| Replies lost on purpose, real TMS sandbox | A new day, an address, a return and a STOP were each saved once |

**300 of 300 does not mean every customer is understood.** Many samples repeat, and word rules read all 499 messages, so that score says nothing about the AI. We also had an AI reviewer make up 138 new chats. The word rules alone got 107 right. We fixed some of the problems it found, and now they get 117. The AI scores are from an earlier run; we don't repeat it often because of the daily limit below.

The staff screen shows the AI cost per rescued parcel in rupees. "Rescued" there means a new delivery is booked, not that the parcel arrived.

## AI usage log

**While building.** The project was built with Claude Code (Claude Opus 5.6). It wrote most of the code, tests and documents, and every commit it helped with names it as co-author.

| Date (December 2026) | What AI was used for |
|---|---|
| 23 | The plan, TMS client, message reader, agent, judges' test connection, tests, first chat page and staff screen |
| 24 | Several copies on Vercel, staff login, new pages, discovery note, and a review that led to fixes for double bookings, privacy and STOP |
| 25 | More careful reading of messages, small talk, the Listen button, and 138 made-up chats to find mistakes |
| 26 | A full review, the backup for "Try the chat", `ARCHITECTURE.md` and this log |

**While running.** AI models on Groq only label customer messages that the word rules cannot read: `qwen/qwen3.8-27b` first, then `openai/gpt-oss-120b` and `openai/gpt-oss-20b`. The prompt is in `app/understand.py`. Each call's cost is stored in the timeline. Murf Falcon makes the voice for the Listen button.

## Run it

You need Python 3.12.

    pip install -r requirements.txt
    copy .env.example .env        # cp on Mac or Linux. Then fill in TMS_API_KEY, GROQ_API_KEY and STAFF_PASSWORD
    uvicorn app.main:app          # customer demo at /, Admin access at /ops (log in with STAFF_PASSWORD)

## Test it

    pytest                                # edge cases, privacy, TMS failures
    python -m tests.eval_samples          # the 300 sample chats. The word rules read all of them, so the AI is hardly tested here
    python -m tests.eval_samples --rules  # the same with backup rules only
    python -m tests.eval_hard             # the real test of the AI: hard messages not in the samples, per model

With an empty Postgres, `pytest` also checks that two copies of the site never book twice: set `TEST_DATABASE_URL` to it first. Its contents are deleted.

## Put it online (Vercel)

1. Import this repository in Vercel. It finds `app/main.py` by itself.
2. Add a Neon Postgres database in Singapore, the same region as `vercel.json` (`sin1`). Use its pooled address as `DATABASE_URL`, without extras such as `?pgbouncer=true`. Pick one that allows about 100 connections: with only 15, some chats failed when 20 customers said yes at once.
3. Copy the other settings from `.env.example`, with a long random `CRON_SECRET`. In the project settings, keep "Enable access to System Environment Variables" ticked: the app uses it to know it is on Vercel. Then deploy again.
4. Open `/health`. `clock` should say "Vercel timer" and `missing` should be empty.
5. Under Schedules, run `clock` once. The first read of all old cases may need a few runs; each one goes on where the last stopped.

Several copies of the site can run at once. Chat locks and the TMS request counter are in Postgres, so they still take turns. On an ordinary server the same code uses its own background clock and needs no timer.

## Web addresses

| Address | Who uses it |
|---|---|
| `/`, `/chat/{id}` | Customers: the practice page and the chat |
| `/login`, `/ops` | Staff: log in, then all chats, filters, takeover and results |
| `/api/eval/conversations`, `/api/eval/conversations/{id}/messages` | The judges' tests |
| `/webhooks/tms/{secret}` | The TMS, to report a new failed delivery |
| `/api/tick` | Vercel's timer: retries, reminders and new cases |
| `/health` | Whoever runs the site: is a setting missing? |

## Known limits

- Groq's free plan gives each AI model about 100 requests a day. We have three models. When all are used up, the word rules answer alone, and they are much weaker on unusual messages.
- Private details written in an unusual way can still reach the AI: a phone number spelled out in words, some area names, or another person's name.
- Listen works for our automatic messages, not for ones the team types. Murf gets the words of that message, but "the one shown on your screen" instead of an address. If we ask about a wrong pincode, Murf does get that pincode. One chat can listen 40 times a day, and all visitors together 30 times a minute and 300 times a day, to protect the Murf credit.
- There is no WhatsApp or SMS yet. The chat is a web page, so a customer needs the link.
- On Vercel's free plan the timer runs every 15 minutes and may itself be up to 15 minutes late, so a reminder or a repeated save can come half an hour later than planned. On a paid plan, change `*/15` to `*` and `jitter` to 1 in `vercel.json` for every minute.
- If the TMS keeps failing, an answer can take a little over a minute. The fix is kept and tried again later.
- If someone mentions a flat or floor in passing ("I stay on the 3rd floor, come tomorrow evening"), we take it as a new address and ask for the rest.
- Vercel Schedules are still in beta. If the timer stops, chats keep working, but reminders and repeated saves wait.
- With the local file database, run only one copy: the shared locks need Postgres.
- If many customers say yes at once, some wait up to about a minute for the TMS request limit.
- STOP blocks every parcel with that phone number in our own chats. In the judges' tests and the practice chats it blocks only the one parcel, because all test parcels share a number.
- When the app first reads the old cases, it doesn't check whether each customer already told the desk to stop. It does check for every new case.
