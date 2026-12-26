# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users
- **Customers** in India whose cash-on-delivery parcel failed, on a phone, often mid-task, writing English, Hinglish, Hindi or Tamil. Some are older, some are angry.
- **NDR desk staff** (40 people in Gurugram). They look through many chats, find the ones that need a person, and step in.
- **Head of operations**, who wants to know how many parcels were rescued, how fast and at what cost.
- **Reviewers**, who open the first page and want to understand and try the product quickly.

## Product Purpose
When a delivery fails, message the customer, agree on one fix (new day and time, corrected address, online payment, or return) and save it in Dellivery's TMS before the courier's next run.

## Positioning
The AI only works out what the customer means. Our code decides what is allowed, asks for one "yes" and saves. We wrote every automatic sentence in advance.

## Operating Context
- Three pages and a login: `/` (explain and try it), `/chat/{id}` (customer), `/ops` (Admin access, behind the `/login` page).
- For Fatima's team, this replaces a spreadsheet and phone calls. Cases differ by failure reason, attempt number and what must happen next.

## Capabilities and Constraints
- Plain HTML, CSS and JavaScript served by FastAPI. No build step.
- The page security policy allows only our own files: no outside fonts, scripts or images.
- Re-attempts: today to 3 days ahead, never Sunday, morning, afternoon or evening. No exact hour.
- Never offer discounts, refunds or free delivery. Never message after STOP.
- Customer pages must not show phone, address or name from our records.
- Works in Latin, Devanagari and Tamil scripts.

## Brand Commitments
Name: Dellivery (spelled this way in the brief). No logo was supplied.

## Evidence on Hand
- 300 sample chats in `pilot-pack/extracted/`. The same pack had 2,000 sample NDR events; that file is not in this repository.
- Client-stated figures: 18% of COD parcels fail first time; the desk reaches about 35%; a return costs INR 150 to 200; RTO goal 31% to below 24%.
- We have no testimonials or real rescue results yet: the sandbox has no real deliveries.

## Product Principles
1. Ask one clear question at a time.
2. Say plainly what is saved and what is not.
3. A person can always step in.
4. Always use the customer's language.

## Accessibility & Inclusion
Readable by older customers; full keyboard use; reduced motion respected; tap targets at least 44px; colour never the only signal.
