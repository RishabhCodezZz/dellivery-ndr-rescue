# Dellivery NDR Rescue

When a cash-on-delivery parcel can't be delivered, this app chats with the customer in English, Hinglish, Hindi or Tamil, agrees on a fix and saves it in Dellivery's TMS (their parcel system).

**Try it:** https://dellivery-ndr-rescue-livid.vercel.app

Word rules or an AI work out what the customer means. The rest is ordinary code: it checks what is allowed, asks for one "yes" and saves.

| File | Job |
|---|---|
| `app/tms.py` | Talks to the TMS: retries, the limit of 30 requests a minute, one unique number per save |
| `app/understand.py` | Hides private details, then works out the meaning (word rules for plain messages, AI models on Groq for the rest) |
| `app/agent.py` | Applies Dellivery's rules and decides what happens next |
| `app/replies.py` | Every sentence we can send, in four languages |
| `app/voice.py` | Reads our messages aloud (the Listen button) with a Murf Falcon voice |
| `app/db.py` | Stores chats and the timeline (Postgres, or a local file while developing) |
| `app/main.py`, `app/pages/` | The website: customer chat, Admin access and its login, judges' test hooks and the background clock |
| `vercel.json` | The timer that wakes the site every 15 minutes, and where it runs |

## Run it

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

## Known limits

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
