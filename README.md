# Balagh

Balagh is a municipal reporting pilot. Citizens submit reports through Telegram using text or a confirmed Arabic voice transcript, a map pin or written location, and up to three photos in the pilot workflow. The selected category determines provisional queue placement. Staff review and assign reports, request information, and verify resolutions. The worker records AI recommendations with supporting evidence. Authorized staff decide official priority, routing, and duplicate links.

## Try Balagh

- Open the [Telegram bot — @balagh_bot_bot](https://t.me/balagh_bot_bot) and send `/start` in a private chat to submit or track a report, or ask about approved municipal information.
- Sign in to the [staff dashboard](https://balagh-kh1c.onrender.com/staff) with an authorized staff account.
- The [API health endpoint](https://balagh-kh1c.onrender.com/health) returns HTTP 200 when the API can reach PostgreSQL.
- Citizen website access is available through **فتح الموقع** in Telegram, which issues a single-use sign-in link.

<h1 align="center">Balagh &nbsp;·&nbsp; بلاغ</h1>

<p align="center">
  Report a problem on Telegram. Track the fix online. Ask the municipality a question.
</p>

<p align="center">
  <strong><a href="https://balagh-kh1c.onrender.com/staff">balagh-web.onrender.com</a></strong>
</p>

Balagh connects residents with municipal teams in **Jenin, Palestine**. It supports Arabic and English and covers roads, water, waste and street lighting.

[![How Telegram, the website and Balagh services work together](docs/balagh-architecture.svg)](docs/balagh-architecture.svg)

## For residents

- **Report a problem.** Send text or an Arabic voice note, review the transcript, add up to three photos and share a map pin or written location.
- **Follow the repair.** Get a reference number, receive Telegram updates and view your timeline through a private link.
- **Give feedback.** Rate the service or request reopening if the problem returns.
- **Ask a question.** Get answers that cite approved public sources without losing your report draft.

## For municipal teams

| Task | What you can do |
| --- | --- |
| Review reports | Filter the queue, check photos and locations, and compare possible duplicates. |
| Coordinate repairs | Assign work, add internal notes, record repairs and verify the result before closing a report. |
| Find guidance | Ask the employee assistant for answers that cite documents you have permission to read. |
| Measure performance | Map hotspots, compare response times, find overdue reports and export results as CSV. |
| Administration | Manage staff access, departments, report categories and knowledge documents. |
