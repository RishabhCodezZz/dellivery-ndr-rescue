# Architecture

This is how the app is built and why I chose it this way. The [README](README.md) covers what it does and how to run it.

## The main idea

I didn't want an AI that could promise a refund or book a courier by mistake. So the AI only reads. It picks labels from a fixed list, such as "wants a new day" or "tomorrow", and that is all it can do. Ordinary code checks Dellivery's rules, asks the customer for one yes, and saves the fix. The automatic replies were all written in advance.

## The parts

```mermaid
flowchart LR
    tms["Dellivery's TMS"]
    client["TMS client<br/>app/tms.py"]
    web["Website<br/>app/main.py"]
    agent["Agent<br/>app/agent.py"]
    reader["Message reader<br/>app/understand.py"]
    groq["AI models on Groq"]
    replies["Reply texts<br/>app/replies.py"]
    db[("Postgres<br/>app/db.py")]
    pages["Customer chat and staff screen<br/>app/pages/"]

    tms -->|"webhook: something is new"| web
    pages <--> web
    web --> agent
    agent --> reader
    reader -->|"private details hidden"| groq
    agent --> replies
    agent <--> db
    agent <--> client
    client <-->|"read and save"| tms
```

It is one Python app (FastAPI) on Vercel. It runs in Singapore, close to its Postgres database on Neon. The pages are plain HTML, with no build step.

## What happens to one customer message

1. The chat is locked, so two messages in the same chat are never handled at the same time.
2. Word rules look for STOP before anything else, so the usual ways of saying it work even when no AI is available. The AI also catches less usual wordings.
3. The code finds the address, pincode and phone number, and hides them along with the customer's name.
4. Word rules read plain messages, such as "kal shaam ko bhej do". Everything else goes to an AI model. If it fails or has used up its allowance, the next one tries. If all three fail, the word rules do their best.
5. The agent checks the request: at most 3 days ahead, no Sundays, and a pincode the TMS delivers to.
6. It repeats the fix and asks for a yes.
7. After the yes, it saves the fix in the TMS and tells the customer.

## How a fix is saved only once

Sometimes the TMS saves a fix and then its reply gets lost. From the app's side that looks exactly like a failed save, so it has to be safe to try again.

```mermaid
sequenceDiagram
    participant C as Customer
    participant A as Agent
    participant D as Postgres
    participant T as TMS
    C->>A: yes
    A->>D: store the fix with its own number
    A->>T: save the fix, with that number
    T--xA: saved, but the reply is lost
    A->>T: the same fix, the same number
    T-->>A: the first result, not a second booking
    A->>D: mark it as saved, add it to the timeline
    A->>C: Done. Your delivery is booked.
```

- The number goes in the `Idempotency-Key` header. It is stored before the first try, so it survives a restart.
- Every new decision gets a new number. Otherwise the TMS would answer a changed day with the old result.
- If the TMS stays down, the fix waits in the database and the timer tries again. The customer is told that it is not saved yet.
- While a fix is waiting, the chat takes no new one, so the order cannot get mixed up. A STOP still counts.

## How failed deliveries are found

The TMS sends a webhook when something is new. The app treats it only as a nudge and reads the list of failed deliveries itself. Karan, the TMS engineer, warned on the kick-off call that webhooks sometimes get lost, so a timer runs the same check every 15 minutes.

The first run reads every page. Later runs read only the last two, and every 60th run reads everything again. Each failed delivery (`ndr_id`) gets one chat, however often it shows up.

## Request limit

The TMS allows 30 requests a minute for each key. The app stops at 28 and counts them in Postgres, so all copies of the site share one count. Reading the list always leaves 10 requests free, so a customer's save doesn't have to wait for it. When a request fails, the app tries again with longer and longer pauses, for up to 75 seconds.

## What is stored

| Table | What is in it |
|---|---|
| `conversations` | One row per chat: parcel, language, status, and fixes that are not saved yet |
| `messages` | Every message from the customer, the agent and the staff |
| `events` | The timeline, and what each AI call cost. No phone numbers or addresses |
| `turns` | Recent use of limited things: TMS requests, logins, demo chats |
| `facts`, `notes` | Small things to remember, such as the last page that was read |

A chat's status is one of: `open`, `staff` (needs a person), `human` (a person is chatting), `no_reply`, `resolved`, `returned`, `closed` or `opted_out`.

## When something breaks

| Problem | What happens |
|---|---|
| The TMS gives errors or loses a reply | Same save, same number, again. After that it waits in the database |
| The TMS refuses a fix | The app asks for another day or pincode, or passes the chat to the staff |
| All AI models are down or used up | The word rules take over. They are weaker on unusual messages |
| The site stops halfway | The timer sends the waiting fixes. A chat without an answer goes to the staff |
| Two copies of the site do the same job | Locks in Postgres let only one do it |
| The practice TMS makes no new parcel | "Try the chat" uses an older demo parcel |

## Privacy and access

- Phone numbers, addresses and names are hidden before the AI gets a message. Something written in an unusual way can still slip through. The logs hold only the meaning of a message, never its words.
- The staff screen needs a password. The login ends after 12 hours, and wrong tries are limited.
- The webhook has a secret address, and the timer needs a secret.
- The judges' test addresses work only when `EVAL_HOOKS=1`. A judge's TMS key is kept with that chat, because later messages need it. It is never shown or logged.

## Choices and what they cost

| Choice | Why | What it costs |
|---|---|---|
| The AI labels, the code replies | It can't make false promises, and it is easy to test | It sounds less natural than a chatbot that writes freely |
| Word rules before the AI | Fast, free, and they work when the AI is down | Many word lists to look after in four languages |
| Web chat, not WhatsApp | No approval needed, so it could be tested right away | A customer needs the link. WhatsApp must come before a real launch |
| Vercel with a timer | It is free, and every push goes live | Reminders and repeated saves can be up to half an hour late |
| Locks and counters in Postgres | One less system to run | Each busy chat holds a database connection |

## What I would build next

WhatsApp comes first, because without it no real customer gets the message. After that, phone calls to people who don't reply, and settings for each brand (tone, languages and allowed fixes).

I'd also ask Dellivery for the final result of each new delivery. Right now the app can count bookings, but it can't tell whether the parcel arrived.
