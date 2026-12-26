# Dellivery NDR Rescue

About 18% of Dellivery's cash-on-delivery parcels fail on the first attempt, and every one that goes back costs the brand ₹150 to ₹200. Often the fix is small: a better day, a missing landmark, or paying online because there was no cash at home.

I built an agent that chats with the customer in English, Hinglish, Hindi or Tamil, sorts that out, and saves the answer in Dellivery's TMS (the system that tracks every parcel).

The quickest way to see it work is to open https://dellivery-ndr-rescue-livid.vercel.app and choose "My address was wrong".

1. Send `Flat 12, Rose Apartments, near City Mall, 560001`. Dellivery doesn't deliver to that pincode, so the app asks for another one.
2. Send `400013`, then say yes. The new address goes into the TMS, and the app asks which day suits you.

The AI only works out what the customer means. It never writes the replies, because the brief is very clear that nobody may promise a discount. Ordinary code checks the rules, asks for a yes, and saves.

Saving is the part that has to be right. The TMS sometimes saves a booking and then loses its reply, so the app can repeat a save without booking twice. It got a real test on 26 December, when saves to the practice TMS kept failing for about an hour. The app held on to the waiting fixes and saved them by itself once the TMS was back.

If you want more, the [discovery note](docs/discovery.md) covers who this is for and how to measure it, and [ARCHITECTURE.md](ARCHITECTURE.md) explains how it is built and why.

## Test logins

| Who | Where | Login |
|---|---|---|
| Customer | `/` on the live site | None needed |
| Staff | `/ops`, called "Admin access" on the site | Just a password, no username. I put it in the submission form because this repository is public |
| Judges' automatic tests | `/api/eval/...` | Your own TMS key, see [the test connection](#for-the-judges-the-test-connection) |

If you run it on your own computer, the staff password is whatever you put in `STAFF_PASSWORD`.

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

1. The TMS tells the app about a failed delivery through a webhook. Those sometimes get lost, so a timer checks as well.
2. The first question depends on what went wrong. Someone with a wrong address is asked for the address, not for a day.
3. Before the AI sees a message, the app hides phone numbers, addresses and the customer's name.
4. The AI picks the meaning from a fixed list, and the code takes it from there. Every automatic reply was written in advance.
5. Each fix gets its own number, which is stored before anything is sent. A retry uses the same number, so the TMS knows it has seen it before.

| File | Job |
|---|---|
| `app/tms.py` | Talks to the TMS: retries, the limit of 30 requests a minute, one unique number per save |
| `app/understand.py` | Hides private details, then works out the meaning (word rules for plain messages, AI models on Groq for the rest) |
| `app/agent.py` | Applies Dellivery's rules and decides what happens next |
| `app/replies.py` | Every sentence the app can send, in four languages |
| `app/voice.py` | Reads the app's messages aloud (the Listen button) with a Murf Falcon voice |
| `app/db.py` | Stores chats and the timeline (Postgres, or a local file while developing) |
| `app/main.py`, `app/pages/` | The website: customer chat, Admin access and its login, judges' test hooks and the background clock |
| [`docs/design.html`](docs/design.html) | The plan in pictures. Download it and open it in a browser |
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

A few things to know while testing:

- Step 2 waits until the TMS has answered the save. If the TMS stays down for over a minute, the reply says the fix is noted but not saved yet, and the app tries again later.
- After an address or online payment is saved, the app still asks for a day, because the TMS doesn't book a new delivery by itself.
- Once a customer says STOP and gets the last reply, or while a person has taken over, no more messages come back.
- A 401 means the TMS refused the key, a 404 means it has no failed delivery with that AWB, and a 503 means it isn't answering.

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
| Bonus | Pincode check with the TMS, before an address is accepted | Done, live. Steps 1 and 2 at the top show it |
| Bonus | Replies in Hindi and Tamil script | Done, live. Choose हिन्दी or தமிழ், or write in that script and the chat switches |
| Bonus | Phone call to customers who don't reply | Not built |
| Extra | A Listen button that reads the messages aloud | Done, live |

## Test results

| Test | Result |
|---|---|
| Automatic tests (`pytest`) | 954 passed. 9 skipped: 7 need a Postgres database, 2 don't apply |
| 300 sample chats | Right outcome in 300 of 300 |
| 16 hard messages that are not in the samples | Each of the three AI models 16 of 16 (15 or 16 in earlier runs). Word rules alone: 5 |
| 138 new chats made up by an AI reviewer | Word rules alone: 107 right at first, 117 after fixing some of the problems |
| Replies lost on purpose, real TMS sandbox | A new day, an address, a return and a STOP were each saved once |

Please don't read too much into the 300 out of 300. The word rules were built with those same chats, so it mostly shows that nothing broke along the way. The hard messages and the made-up chats say more about new customers, and they are the reason unusual messages go to the AI.

The staff screen shows the AI cost per rescued parcel in rupees. "Rescued" means a new delivery is booked. The sandbox can't say whether the parcel arrived.

## AI usage log

I used Claude Code (Claude Opus 5.6) as my pair programmer. I decided what to build: a web chat instead of WhatsApp, where it runs, how it looks and which voice it uses.

| Date (December 2026) | What I used Claude for |
|---|---|
| 23 | The plan, the TMS client, the message reader, the agent, the judges' test connection, tests, and the first chat page and staff screen |
| 24 | Running several copies on Vercel, the staff login, new pages, the discovery note, and a review that led to fixes for double bookings, privacy and STOP |
| 25 | Reading messages more carefully, small talk, the Listen button, and 138 made-up chats to find mistakes |
| 26 | A full review, a backup for "Try the chat" when the TMS is down, `ARCHITECTURE.md`, and rewriting the documents |

The app itself uses AI too. When the word rules can't read a message, a model on Groq labels it: `qwen/qwen3.8-27b` first, then `openai/gpt-oss-120b` or `openai/gpt-oss-20b` if that one is busy. You can read the prompt in `app/understand.py`. The timeline stores what each call cost. The voice behind the Listen button is Murf Falcon.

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

I would fix these before real customers use it:

- The chat is a web page, so a customer needs the link. It needs WhatsApp or SMS.
- Groq's free plan gives each of the three models about 100 requests a day. After that only the word rules are left, and they are much weaker on unusual messages. A paid plan solves this.
- On Vercel's free plan, a reminder or a repeated save can come up to half an hour late. On a paid plan, change `*/15` to `*` and `jitter` to 1 in `vercel.json`. Vercel Schedules are also still in beta. If the timer stops, chats keep working, but reminders and repeated saves wait.
- Private details written in an unusual way can still reach the AI, such as a phone number spelled out in words, some area names, or another person's name.
- For the old cases read on the first day, the app doesn't check whether the customer had already told the desk to stop. It does check for every new case.

These are smaller:

- An answer can take about a minute if the TMS keeps failing or many customers say yes at once.
- If someone mentions a flat or floor in passing ("I stay on the 3rd floor, come tomorrow evening"), the app takes it as a new address and asks for the rest.
- Listen works only for automatic messages. Murf gets the words of that message without the address, but it does get a wrong pincode that the app asks about. To protect the free credit, one chat can listen 40 times a day, and everyone together 30 times a minute and 300 times a day.
- STOP blocks every parcel with that phone number. In the judges' tests and practice chats it blocks only the one parcel, because all test parcels share a number.
- With the local file database, run only one copy of the app. Several copies need Postgres.
