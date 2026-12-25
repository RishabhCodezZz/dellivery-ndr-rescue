---
name: Dellivery NDR Rescue
description: Morning sky. One soft blue, white cards. Navy to press, blue for the customer.
colors:
  low: "#f3f8fb"
  card: "#ffffff"
  raised: "#edf3f8"
  hover: "#dde9f4"
  line: "#dce6ee"
  edge: "#74889f"
  edge-soft: "#a9bccf"
  scroll: "#b9c9d8"
  ink: "#10294a"
  soft: "#50647d"
  lead: "#3d5472"
  about: "#34506f"
  go: "#1c5fc4"
  go-soft: "#dcebfb"
  on: "#ffffff"
  on-soft: "#dce9fc"
  press: "#10294a"
  press-hover: "#1d3f6d"
  press-icon: "#a9d3fb"
  bad: "#b3261e"
  sky: "#cbe3f9"
  sky-top: "#bbdbf8"
  sky-low: "#dcedfb"
  on-press: "#ffffff"
  frame: "#10294a"
  lift: "#10294a14"
typography:
  display: { fontFamily: "Desk, Nirmala UI, system-ui, sans-serif", fontSize: "clamp(40px, min(5.5vw, 9.4vh), 80px)", fontWeight: 500, lineHeight: 1.04, letterSpacing: "-0.03em" }
  headline: { fontFamily: "Desk, Nirmala UI, system-ui, sans-serif", fontSize: "clamp(32px, 3.6vw, 52px)", fontWeight: 500, lineHeight: 1.08, letterSpacing: "-0.02em" }
  title: { fontFamily: "Desk, Nirmala UI, system-ui, sans-serif", fontSize: "24px", fontWeight: 600, lineHeight: 1.15 }
  body: { fontFamily: "Desk, Nirmala UI, system-ui, sans-serif", fontSize: "18px", fontWeight: 400, lineHeight: 1.45 }
  label: { fontFamily: "Desk, Nirmala UI, system-ui, sans-serif", fontSize: "14px", fontWeight: 600, lineHeight: 1.35 }
rounded: { control: "10px", button: "12px", bubble: "16px", card: "20px", phone: "54px" }
spacing: { xs: "4px", sm: "8px", md: "12px", lg: "16px", xl: "20px", xxl: "28px" }
components:
  button-start: { backgroundColor: "{colors.press}", textColor: "{colors.on-press}", rounded: "{rounded.button}", padding: "8px 32px", height: "56px" }
  button-start-hover: { backgroundColor: "{colors.press-hover}" }
  button-answer: { backgroundColor: "{colors.card}", textColor: "{colors.ink}", rounded: "{rounded.button}", padding: "8px 16px", height: "52px" }
  button-yes: { backgroundColor: "{colors.press}", textColor: "{colors.on-press}", rounded: "{rounded.button}", padding: "8px 16px", height: "52px" }
  button-send: { backgroundColor: "{colors.press}", textColor: "{colors.on-press}", rounded: "{rounded.button}", size: "52px" }
  button-desk: { backgroundColor: "{colors.card}", textColor: "{colors.ink}", rounded: "{rounded.control}", padding: "0 16px", height: "44px" }
  input-message: { backgroundColor: "{colors.card}", textColor: "{colors.ink}", rounded: "{rounded.button}", padding: "0 16px", height: "52px" }
  bubble-customer: { backgroundColor: "{colors.go}", textColor: "{colors.on}", rounded: "{rounded.bubble}", padding: "12px 16px" }
---

# Design System: Dellivery NDR Rescue

## Overview
**Creative North Star: "Morning sky"**

White cards sit on one soft sky blue. Each screen has few words, big targets and one clear action. It should be simple enough for a beginner and still feel premium, never cartoonish.

The first page has to persuade, so it gets the full sky. The chat and staff pages are for work: the sky shrinks to the chat header and disappears on the staff page.

The logo is a small delivery box, the only themed object. It sits next to the name on the first page, the login page and the chat, and in the browser tab.

## Colors
### Primary
- **Navy** (press): main buttons and the chosen option. `press-hover` is its hover, `press-icon` the icon on it. Same value as the main text colour (ink).
- **Blue** (go): the customer's own words, icons, the booked date, and "a person is needed". `go-soft` is its pale fill.
- **Text on colour** (on, on-soft, on-press): `on` and `on-soft` go on blue, `on-press` goes on navy. `on-soft` is for message times.

### Neutral
- **Surfaces** (low, card, raised, hover): page floor, cards, our bubbles, hovered items.
- **Lines** (line, edge, edge-soft, scroll): dividers, input borders, button borders, scrollbar.
- **Text** (ink, soft, lead, about): main, secondary, first-page intro, chat header.
- **Problem** (bad): error sentences.

### Sky
- `sky-top` to `sky-low`: the first page's sky, one blue getting lighter downwards.
- `sky`: the flat chat header.
- `lift`: the soft shadow under cards.
- `frame`: the example phone on the first page.

### Dark
Every colour has a night value under the same name, in `app/pages/static/base.css`. The values listed above are the light ones.
- At night, what you press is pale with navy letters, and the customer's blue gets lighter with dark letters.
- Cards are always a little lighter than what is behind them, so they still sit on top.
- It follows the device until someone presses the moon or sun button. Then the browser remembers it.
- The whole page fades over 0.45 seconds, because every colour changes at once. Only this, the typing dots and the Listen icon while it loads last longer than 300ms. With reduced motion it is instant and the others stay still.
- Pages never write a colour code themselves, except for the browser bar. `tests/test_colours.py` checks this, and that every text can be read in both.

### Named Rules
**The Two Blues Rule.** Navy (pale at night) is pressed or chosen. Bright blue is the customer, or a person is needed. Do not swap them.

**The Words Rule.** Always write a status in words. Colour is never the only signal.

## Typography
**Font:** Desk, then "Nirmala UI", system-ui, sans-serif. Desk is our own name for three files: Instrument Sans (Latin), Noto Sans Devanagari and Noto Sans Tamil.

### Hierarchy
- **Display**: the first-page headline. The booked date on the result card goes up to 92px.
- **Headline**: the "what happens" heading.
- **Title**: chat and panel headings (17px to 32px).
- **Body**: 18px on the first page and in chat, 17px on the staff page.
- **Label**: small facts (14px to 16px).
- Numbers that line up use tabular figures.

### Named Rules
**The Three Files Rule.** The three files share one family name and must declare the same weights (400 to 700), or the browser uses only one. Don't add a second family name.

**The Rupee Rule.** The ₹ sign comes from the Tamil file.

## Layout
- First page: 1440px wide at most. Choices on the left, a phone with the example chat on the right, cut off by the bottom of the first screen. The result card rests on it and never covers a message. It stacks at 860px.
- Chat: one column, 600px at most. Full height on phones, a rounded card on bigger screens. Only the messages scroll, never the page, and their bar shows only while the mouse is on them.
- Login: one white card on the first page's sky, 400px at most, with one password box.
- Staff: two parts, the people list and the one chat that is open (720px column). One part at a time at 760px and below. Everything else is behind a named button: "Results", "Filter", "Details", "Book a new day".

## Elevation & Depth
One small, soft shadow under the choices, the language tray, the phone, the result card, the login card and the chat card. Everything else is flat, with thin lines.

## Shapes
Gently rounded: controls 10px to 12px, bubbles 16px, cards 20px. No pills. Spacing sits on a 4px grid.

## Components
- **Reason mark:** a thin blue line icon, about 21px. Icons come from static/marks.svg.
- **Problem choices:** five rows in one white card. The chosen row fills navy. It changes the example chat and the result card.
- **Result card:** the booked date in big blue numbers, or a tick when the result has no date.
- **Language choices:** one white tray; the chosen one fills navy. English is first and chosen. "Admin access" at the top is a white button, with the moon button beside it.
- **Light and dark button:** a moon or sun on the first page and in the chat header. On the staff page it is a link under "Results".
- **Buttons:** main actions fill navy. When a question has two answers, the first (yes) is filled and the second is outlined. Press shrinks slightly.
- **Bubbles:** ours are `raised` on the left; the customer's are blue on the right. Staff messages have a blue outline and the words "Dellivery team".
- **Listen button:** a speaker icon and the word "Listen" beside the time in our bubbles. While it plays it says "Stop"; if it fails, the button itself says so.
- **Status:** the list says why each customer needs a person. It is grouped: "Needs a person" (blue heading) first, then "No reply after a reminder", then "Person chatting", then "All other chats".

## Do's and Don'ts
### Do:
- **Do** serve only our own files. The page security policy blocks outside fonts, scripts and images. No data: URLs.
- **Do** keep motion under 300ms, apart from the exceptions above. On the staff page only a pressed button moves, because people use it all day.
- **Do** drop all sliding when reduced motion is on.
- **Do** keep tap targets at least 44px.

### Don't:
- **Don't** add more themed objects.
- **Don't** mix colours in a background, or add glows, big shadows or tinted icon tiles.
