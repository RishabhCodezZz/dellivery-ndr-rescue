# Dellivery NDR Rescue

Chats with customers whose delivery failed, in English, Hinglish, Hindi or Tamil, and saves the fix in Dellivery's TMS.
**The AI only reads what the customer means. Our code decides, asks for one yes, and saves.**

| File | Job |
|---|---|
| `app/tms.py` | Talks to the TMS: retries, 30-a-minute limit, one unique number per save |
| `app/understand.py` | Hides private details, then works out the meaning (word rules for plain messages, AI models on Groq for the rest) |
| `app/agent.py` | Follows Dellivery's rules and decides what happens next |
| `app/replies.py` | Every sentence we can send, in four languages |
| `app/db.py` | Stores chats and the timeline (Postgres, or a local file while developing) |
| `app/main.py`, `app/pages/` | The website: customer chat, staff screen, judges' test hooks and the background clock |

## Run it

    pip install -r requirements.txt
    copy .env.example .env        # then fill in TMS_API_KEY and GROQ_API_KEY
    uvicorn app.main:app          # customer demo at /, staff screen at /ops

## Test it

    pytest                                # edge cases, privacy, TMS failures
    python -m tests.eval_samples          # the 300 sample chats with the AI
    python -m tests.eval_samples --rules  # the same with backup rules only
    python -m tests.eval_hard             # hard messages not in the samples, per AI model

## Known limits

- Run one web worker: the TMS request counter and chat locks live in memory.
- The TMS allows 30 requests a minute per key, so many customers saying yes at once wait their turn (up to about a minute).
- STOP blocks every parcel with that phone number in our own chats, but only the one parcel in the judges' tests, because all test parcels share a number.
- On the very first read of old cases we don't check each parcel for an earlier STOP given to the desk; for new cases we do.
