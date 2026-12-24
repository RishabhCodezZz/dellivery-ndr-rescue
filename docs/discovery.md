# Discovery note: Dellivery NDR Rescue

Customers are reached too late, so parcels that could still be delivered are sent back. We message them soon after the failed delivery (NDR), agree on one fix, and save it in the TMS before the courier's next run.

Sources: Ritu's brief, the kick-off call, the 2,000 NDRs and 300 sample chats in the pilot pack, and our own tests of the TMS sandbox.

## Who it is for

| Person | What they need |
|---|---|
| **Customer** | To fix the delivery in a few messages, in their own language |
| **NDR desk** (Fatima, 40 people) | One screen with every chat, and a way to step in |
| **Head of operations** (Ritu) | How many were rescued, how fast, and the cost of each |
| **TMS team** (Karan) | No double bookings, and no more than 30 requests a minute |
| **Courier and brand** (indirect) | A correct day and address; no promises about discounts or refunds |

## What happens today

About 18% of cash-on-delivery parcels fail on the first attempt. The desk calls those customers from a spreadsheet and reaches about 35% of them, usually after the courier has marked the parcel for return. Each return costs the brand ₹150 to ₹200, and brands are leaving.

| Why the 2,000 cases failed | Share | What can fix it |
|---|---|---|
| Customer not reachable | 38% | A new day and time |
| Address problem | 23% | House number, landmark, pincode |
| Customer asked for later | 14% | A new day and time |
| Customer refused | 13% | Ask once, then return it |
| Cash not ready | 12% | Switch to online payment |

- 87% did not start with a refusal, so a chat has a fair chance of saving them.
- 51% are already on the second attempt, so speed matters.
- 31% have no saved language. We guess from the city, then copy how the customer writes.

## How we will measure success

| Measure | Today | Target in 4 weeks | Where the number comes from |
|---|---|---|---|
| **RTO rate**, pilot brands | 31% | below 24% | Dellivery's return records |
| **Re-attempt success** | not given | above 70% | Booked re-attempts that end as delivered, from the TMS |
| **Median time to resolve** | not given | under 2 hours | Our staff screen |
| **First message sent** | not given | within 30 minutes | Failure time against our first message |
| **Cost per rescue** | not given | under ₹10 | Our staff screen (AI cost only, for now) |

The sandbox has no real deliveries, so it cannot prove the first two. Until the pilot runs, "rescued" on our screen means a new delivery is booked in the TMS, not that the parcel arrived.

If the RTO rate is counted per failed delivery, going from 31% to 24% means 70 fewer returns in every 1,000 failures. That saves brands ₹10,500 to ₹14,000. In our tests, the AI cost about ₹0.06 per message it read.

## Scope

**In the pilot:** chat in English, Hinglish, Hindi and Tamil; a new day and time, a corrected address, online payment or a return; one reminder, then the desk takes over; STOP respected for good; angry chats ended politely; a staff screen with every chat, its timeline and takeover.

**Not in the pilot:**
- Real WhatsApp or SMS. The chat is a web page for now, and **a real channel must be added before we can reach real customers**.
- Discounts, refunds or compensation of any kind.
- Exact delivery hours. The TMS only takes morning, afternoon or evening.
- Prepaid orders, which are not in the data we were given.

**Main design choice:** the AI only reads what the customer means. Our code checks the rules, asks for one "yes" and saves. We wrote every automatic reply in advance, so the AI cannot promise a discount.

## Risks

| Risk | What we do | What is left |
|---|---|---|
| **Same parcel booked twice** | Give every decision its own number and reuse it on each retry | Low; tested with lost replies |
| **TMS slow or down** | Retry, keep the unsaved fix, tell the desk | Many customers at once wait up to about a minute |
| **Private details reach the AI** | Hide phone, address and name first | An unusual address could slip through; test with real chats |
| **AI misreads a message** | Ask before saving; fall back to two more models, then simple rules | The simple rules are much weaker on hard messages |
| **Message sent after STOP** | Check for STOP before the AI; block every parcel with that phone number | Low |
| **Customers do not reply** | Remind once, then pass to the desk | Biggest unknown: the 35% reached today is by phone, not chat |

## Questions for Dellivery

1. **What exactly is the 31%?** Only 18% of parcels fail the first attempt, yet 31% are returned, so they cannot share the same base. Is 31% counted per failed delivery, or are the pilot brands much worse than average?
2. **Does ₹10 per rescue** include message fees and desk time, or only the software?
3. **Which channel comes first**, WhatsApp or SMS, and have customers agreed to be messaged there?
4. **Which brands are in the pilot**, and can we keep a similar group without the agent to compare against?
5. **Can the TMS send us the final result** of each re-attempt? Without it, we cannot check the 70% target.
