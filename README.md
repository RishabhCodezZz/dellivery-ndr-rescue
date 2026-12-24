# Dellivery NDR Rescue

When a cash-on-delivery parcel can't be delivered, this app messages the customer in English, Hinglish, Hindi or Tamil, agrees on a fix and saves it in Dellivery's TMS.

The AI only works out what the customer means. Our code decides what is allowed, asks for one "yes" and saves.

| File | Job |
|---|---|
| `app/tms.py` | Talks to the TMS: retries, the limit of 30 requests a minute, one unique number per save |
| `app/understand.py` | Hides private details, then works out the meaning (word rules for plain messages, AI models on Groq for the rest) |
| `app/agent.py` | Applies Dellivery's rules and decides what happens next |
| `app/replies.py` | Every sentence we can send, in four languages |
| `app/db.py` | Stores chats and the timeline (Postgres, or a local file while developing) |
| `app/main.py`, `app/pages/` | The website: customer chat, Admin access and its login, judges' test hooks and the background clock |
| `vercel.json` | The timer that wakes the site every 15 minutes, and where it runs |

## Run it

    pip install -r requirements.txt
    copy .env.example .env        # then fill in TMS_API_KEY and GROQ_API_KEY
    uvicorn app.main:app          # customer demo at /, Admin access at /ops (log in with STAFF_PASSWORD)

## Test it

    pytest                                # edge cases, privacy, TMS failures
    python -m tests.eval_samples          # the 300 sample chats with the AI
    python -m tests.eval_samples --rules  # the same with backup rules only
    python -m tests.eval_hard             # hard messages not in the samples, per AI model

With an empty Postgres, `pytest` also checks that two copies of the site never book twice: set `TEST_DATABASE_URL` to it first. Its contents are deleted.

## Put it online (Vercel)

1. Import this repository in Vercel. It finds `app/main.py` by itself.
2. Add a Postgres database in the same region as `vercel.json` (`sin1`, Singapore), and use its pooled address as `DATABASE_URL`.
3. Copy the other settings from `.env.example`, with a long random `CRON_SECRET`, and deploy again.
4. Under Schedules, run `clock` once. The first read of all old cases may need a few runs; each one goes on where the last stopped.

Several copies of the site can run at once. Chat locks and the TMS request counter are in Postgres, so they still take turns. On an ordinary server the same code uses its own background clock and needs no timer.

## Known limits

- On Vercel's free plan the timer comes every 15 minutes at most, so a reminder or a repeated save can be that much later. On a paid plan, change `*/15` to `*` and `jitter` to 1 in `vercel.json` for every minute.
- With the local file database, run only one copy: the shared locks need Postgres.
- If many customers say yes at once, some wait up to about a minute for the TMS request limit.
- STOP blocks every parcel with that phone number in our own chats. In the judges' tests it blocks only the one parcel, because all test parcels share a number.
- When the app first reads the old cases, it doesn't check whether each customer already told the desk to stop. It does check for every new case.
