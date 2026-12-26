# Architecture

How the Dellivery NDR Rescue app is built, and why. For what it does and how to run it, see the [README](README.md).

## The main idea

**The AI reads. Our code decides.** The AI only picks labels from a fixed list, such as "wants a new day" or "tomorrow". Our own code checks Dellivery's rules, asks the customer for one yes, and saves the fix. We wrote every automatic reply in advance, so the AI cannot promise a refund or book anything.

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

It is one Python app (FastAPI) on Vercel, in Singapore, next to its Postgres database on Neon. The pages are plain HTML, with no build step.

## What happens to one customer message

1. The chat is locked, so two messages in the same chat are never handled at the same time.
2. Word rules look for STOP first. A STOP never depends on the AI.
3. Our code finds the address, pincode and phone number, and hides them together with the customer's name.
4. Word rules read plain messages, such as "kal shaam ko bhej do". Everything else goes to an AI model. If that model fails or is used up, the next one tries. After three models, the word rules decide.
5. The agent checks the request: at most 3 days ahead, no Sundays, and a pincode the TMS delivers to.
6. It repeats the fix and asks for a yes.
7. After the yes, it saves the fix in the TMS and tells the customer.

## How a fix is saved only once

The TMS can save a fix and then lose its reply. We cannot tell that apart from a failed save, so we must be able to repeat it safely.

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

- The number is the `Idempotency-Key` header. It is stored **before** the first try, so it survives a restart.
- Every new decision gets a new number. Otherwise the TMS would answer a changed day with the old result.
- If the TMS stays down, the fix waits in the database and the timer tries again. The customer is told that it is not saved yet.
- While a fix is waiting, the chat takes no new one, so the order cannot get mixed up. A STOP still counts.

## How we find failed deliveries

- **Webhook:** the TMS tells us that something is new. We don't trust its contents; we read the list of failed deliveries ourselves.
- **Timer:** the same check runs every 15 minutes, in case a webhook is lost.
- The first run reads all pages. Later runs read only the last two, and every 60th run reads everything again.
- Each failed delivery (`ndr_id`) gets one chat, however often we see it.

## Request limit

The TMS allows 30 requests a minute for each key. We stop at 28 and count them in Postgres, so all copies of the site share one count. Reading the list leaves 10 requests free, so a customer's save does not have to wait for it. Failed requests are repeated with growing pauses, for up to 75 seconds.

## What we store

| Table | What is in it |
|---|---|
| `conversations` | One row per chat: parcel, language, status, and fixes that are not saved yet |
| `messages` | Every message from the customer, the agent and the staff |
| `events` | The timeline, and what each AI call cost. No phone numbers or addresses |
| `turns` | Recent use of limited things: TMS requests, logins, demo chats |
| `facts`, `notes` | Small things to remember, such as the last page we read |

A chat's status is one of: `open`, `staff` (needs a person), `human` (a person is chatting), `no_reply`, `resolved`, `returned`, `closed` or `opted_out`.

## When something breaks

| Problem | What happens |
|---|---|
| The TMS gives errors or loses a reply | Same save, same number, again. After that it waits in the database |
| The TMS refuses a fix | We ask for another day or pincode, or pass the chat to the staff |
| All AI models are down or used up | Word rules answer. They are weaker on unusual messages |
| The site stops halfway | The timer sends the waiting fixes. A chat without an answer goes to the staff |
| Two copies of the site do the same job | Locks in Postgres let only one do it |
| The practice TMS makes no new parcel | "Try the chat" uses an older demo parcel |

## Privacy and access

- The AI never gets the phone number, address or name that we found. The logs hold only the meaning of a message, never its words.
- The staff screen needs a password. The login ends after 12 hours, and wrong tries are limited.
- The webhook has a secret address, and the timer needs a secret.
- The judges' test addresses work only when `EVAL_HOOKS=1`. A judge's TMS key is kept with that chat, because later messages need it. It is never shown or logged.

## Choices and what they cost

| Choice | Why | What it costs |
|---|---|---|
| The AI labels, our code replies | No false promises, and easy to test | Replies are less free than a chatbot's |
| Word rules before the AI | Fast, free, and they work when the AI is down | Many word lists to look after in four languages |
| Web chat, not WhatsApp | No approval needed, so it could be tested right away | A customer needs the link. WhatsApp must come before a real launch |
| Vercel with a timer | Free, and every push goes live | Reminders and repeated saves can be up to half an hour late |
| Locks and counters in Postgres | One system less to run | Each busy chat holds a database connection |

## What we would build next

1. Real WhatsApp messages.
2. Phone calls to customers who don't reply.
3. Settings for each brand: tone, languages and allowed fixes.
4. The final result of each new delivery from the TMS, to measure real rescues and not only bookings.
