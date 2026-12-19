from __future__ import annotations

from datetime import datetime, timezone

from app.models import PrivacyConfig, WorkspaceMode, WorkspaceState
from app.parsers import parse_source_content


MAYA_JOURNAL_MD = """## 2026-01-12 — Fresh slate, familiar calendar
Starting the year determined to protect Tuesday and Thursday mornings for writing. Energy feels crisp after the holiday break. I kept evenings mostly quiet and cooked four nights in a row.

## 2026-01-24 — Subtle drift already
Two client check-ins slipped into my Tuesday writing block. Said yes because it felt awkward to push back. Still feeling energized overall, just noticing how easily "quick sync" multiplies.

## 2026-02-09 — Momentum on the essay series
Finished Draft 1 of the systems essay during a rainy Sunday morning. Zero Slack, phone in another room. Reminded myself this is what real progress feels like.

## 2026-02-21 — Tax prep and creeping anxiety
Spent the week wrestling with invoices and contractor paperwork. Nothing dramatic happened, just felt scattered and behind on the writing goal I promised myself.

## 2026-03-04 — Back-to-back calls all week
Every single afternoon disappeared into status calls and Slack triage. Finished Wednesday exhausted, ordered late-night takeout again, and opened my laptop at 10pm. I keep telling myself it's just a busy sprint.

## 2026-03-16 — Burnout warning light
[PRIVATE] Had a hard therapy session with Dr. Patel about why I tie self-worth to saying yes to every client request. Felt raw and drained afterward, still unpacking family expectations around stability.

## 2026-03-23 — Exhausted and resentful
Cancelled my morning run three times this week. The March consulting push plus five recurring syncs completely drained me. Haven't touched the essay draft in 31 days. Spending on convenience food doubled this month.

## 2026-04-08 — Decided to say no
Finally told the Meridian account lead I'm dropping the weekly status call and switching to async Loom updates. My hands were literally shaking before hitting send, then huge relief afterward.

## 2026-04-19 — Small win, calmer head
First full week under 12 hours of meetings since January. Slept 7.5 hours five nights straight. Sketched the outline for Essay #2 in a notebook at the coffee shop.

## 2026-05-06 — Best deep-work streak of the year
Protected 9am–12pm four days in a row. Shipped Essay #2 and got thoughtful replies from twelve readers. Morning walks feel grounding and effortless when I'm not starting the day in my inbox.

## 2026-05-22 — Energy compounding
Notice a clear link: when I cook at home and close my laptop by 6:30pm, the next morning feels light and creative. Cancelled two unused subscriptions and moved money into the sabbatical fund.

## 2026-06-11 — Quiet confidence
Completed the client migration two days early with zero late-night emergencies. Feels almost suspicious how steady life gets when the calendar isn't jammed wall-to-wall.

## 2026-06-28 — Heading into summer pause
Taking a lighter schedule in July to travel and rest. Proud of the May–June rhythm; hoping I don't lose the habit when things pick back up.

## 2026-07-18 — Brief postcard note
Barely opened the journal this month. Mostly offline with friends and resetting my head.

## 2026-08-14 — Returning to a crowded inbox
Came back to three overlapping deadlines and an urgent stakeholder redesign request. Felt foggy and rushed trying to jump straight back into full speed.

## 2026-08-29 — Quiet irritation over scope creep
Agreed to lead the fall workshop even though I said I'd protect Q3 for writing. Starting to notice a pattern where I say yes in the moment and resent it three weeks later.

## 2026-09-10 — Rebuilding morning routine
Managed three solid writing mornings this week. Still behind on Essay #3, but the dread eased once I wrote just 300 messy words a day.

## 2026-09-25 — Mixed energy
Loved collaborating with Priya on the workshop curriculum, energized by teaching. Less thrilled about the administrative churn surrounding it.

## 2026-10-05 — Red zone again
Oct crunch hit hard. 22+ hours of meetings, two late-night bug bashes, and a Saturday workshop prep marathon. Felt completely depleted and slept poorly all week.

## 2026-10-14 — Financial stress note
[PRIVATE] Salary negotiation with Apex Studio stalled at $92,000 base instead of the $105,000 I requested. Feeling frustrated and quietly tempted to look elsewhere before Q1.

## 2026-10-19 — Dreading the calendar
Looked at Monday's schedule and felt a knot in my stomach. Five recurring meetings with no agenda, constant context switching, takeout four nights in a row. Hardest stretch since March.

## 2026-11-04 — Course correction part two
Took a hard look at October and trimmed three recurring meetings immediately. Re-established async Friday updates and blocked recovery mornings. Energy bounced back within ten days.

## 2026-11-18 — Shipped Essay #3 finally
Published the piece on sustainable pacing. Got the strongest response of the entire year. Funny how the months where I protect less volume produce the work I'm actually proud of.

## 2026-12-03 — Winding down
Very quiet start to December, wrapping client handoffs cleanly. Haven't logged much else yet this month—still need to do a proper year-end accounting.
"""

MAYA_RETRO_MD = """## 2026-01-31 — January Monthly Check-in
Strong start! Energy stayed high (4/5), stuck to morning walks 14 times, and drafted Essay #1. Slight warning: calendar creep started during week 4.

## 2026-03-31 — Q1 Retrospective
What went well: Hit consulting revenue targets and finished Essay #1.
What hurt: March completely broke my pacing. Too many recurring calls, zero creative progress in weeks 10–13, takeout spend spiked.
Lesson I keep ignoring: I treat empty morning blocks as available for other people's emergencies.

## 2026-06-30 — Q2 Retrospective
What went well: Best quarter in two years. Dropping the Meridian weekly sync in April unlocked May–June flow. Shipped Essay #2, saved steadily toward sabbatical, slept consistently better.
Evidence note: Async updates actually made client satisfaction go UP, not down.

## 2026-10-31 — Late Q3/October Note
Skipped a proper Q3 retro—only writing this now after surviving October. October felt like a repeat of March with the exact same triggers: workshop crunch, late-night laptop sessions, and saying yes to five extra recurring syncs.

## 2026-11-30 — November Retrospective
Cutting meetings in early November restored energy surprisingly fast. Published Essay #3 and regained calm evenings. Sabbatical savings finished roughly $1,400 short of the $6k target due to the March/October convenience spikes and the laptop replacement.
"""

MAYA_EXPENSES_CSV = """date,merchant,category,amount,notes,private
2026-01-08,Whole Foods Market,Groceries,118.40,Weekly cooking reset,false
2026-01-19,Blue Bottle & Notebook,Creative,34.50,Writing cafe session,false
2026-01-28,Vanguard Transfer,Sabbatical Savings,550.00,Automated Q1 savings,false
2026-02-06,Whole Foods Market,Groceries,126.20,Steady home cooking,false
2026-02-14,Local Bookshop,Learning,48.00,Systems thinking books,false
2026-02-26,Vanguard Transfer,Sabbatical Savings,550.00,Automated Q1 savings,false
2026-03-03,DoorDash Late Night,Takeout,46.80,Ordered after 9pm call,false
2026-03-07,UberEats Thai,Takeout,52.40,Too exhausted to cook,false
2026-03-11,DoorDash Burgers,Takeout,39.90,Back-to-back afternoon calls,false
2026-03-16,Dr. Patel Therapy,Health,185.00,Out-of-pocket therapy session,true
2026-03-19,UberEats Sushi,Takeout,68.20,Skipped groceries all week,false
2026-03-24,DoorDash Ramen,Takeout,41.60,Burnout week convenience dinner,false
2026-03-29,Vanguard Transfer,Sabbatical Savings,200.00,Reduced due to takeout overrun,false
2026-04-06,Trader Joe's,Groceries,94.30,Back to cooking rhythm,false
2026-04-18,Running Shoes,Health,135.00,Morning walk and run habit,false
2026-04-28,Vanguard Transfer,Sabbatical Savings,600.00,Back on track,false
2026-05-09,Trader Joe's,Groceries,88.60,Simple weeknight meals,false
2026-05-17,Indie Cafe & Brunch,Creative,29.00,Essay #2 finishing morning,false
2026-05-24,Apple Store Laptop Battery,Equipment,680.00,One-off workstation repair,false
2026-05-28,Vanguard Transfer,Sabbatical Savings,500.00,Consistent deposit,false
2026-06-05,Farmers Market,Groceries,76.40,Summer produce,false
2026-06-14,Train Tickets Weekend,Rest,142.00,Restorative getaway,false
2026-06-28,Vanguard Transfer,Sabbatical Savings,600.00,Strong Q2 close,false
2026-07-12,Amtrak Summer Trip,Rest,215.00,Mostly offline month,false
2026-08-18,DoorDash Tacos,Takeout,43.20,Return from trip crunch,false
2026-08-27,Workstation Monitor,Equipment,320.00,Home office upgrade,false
2026-09-12,Farmers Market,Groceries,92.10,Rebuilding rhythm,false
2026-09-24,Workshop Supplies,Work,110.00,Reimbursed later in Oct,false
2026-09-29,Vanguard Transfer,Sabbatical Savings,450.00,Solid deposit,false
2026-10-04,DoorDash Late Night,Takeout,54.90,Post bug-bash dinner,false
2026-10-09,UberEats Pizza,Takeout,48.30,Late prep marathon,false
2026-10-14,UberEats Indian,Takeout,61.50,Exhausted after 5 calls,false
2026-10-18,DoorDash Noodles,Takeout,38.70,Skipped meal prep,false
2026-10-22,UberEats Salad & Soup,Takeout,44.20,Too tired to leave desk,false
2026-10-27,Vanguard Transfer,Sabbatical Savings,150.00,Cash dipped during crunch,false
2026-11-06,Whole Foods Market,Groceries,102.50,Calm evening cooking returned,false
2026-11-15,Publishing Domain & Tools,Creative,64.00,Essay #3 launch,false
2026-11-28,Vanguard Transfer,Sabbatical Savings,600.00,Strong rebound,false
2026-12-02,Gift Shopping Early,Personal,120.00,Holiday start,false
"""

MAYA_CALENDAR_ICS = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
DTSTART:20260113T090000
DTEND:20260113T113000
SUMMARY:Deep Work: Essay #1 Writing Block
DESCRIPTION:Protected morning focus block, phone silenced.
END:VEVENT
BEGIN:VEVENT
DTSTART:20260120T100000
DTEND:20260120T110000
SUMMARY:Client Discovery Call
DESCRIPTION:Initial check-in.
ATTENDEE:mailto:client@meridian.example
END:VEVENT
BEGIN:VEVENT
DTSTART:20260208T090000
DTEND:20260208T120000
SUMMARY:Deep Work: Essay #1 Revision
DESCRIPTION:Rainy morning uninterrupted writing flow.
END:VEVENT
BEGIN:VEVENT
DTSTART:20260220T140000
DTEND:20260220T160000
SUMMARY:Tax & Invoice Admin Block
DESCRIPTION:Scattered admin afternoon.
END:VEVENT
BEGIN:VEVENT
DTSTART:20260303T100000
DTEND:20260303T113000
SUMMARY:Meridian Weekly Status Sync
RRULE:FREQ=WEEKLY
ATTENDEE:mailto:lead@meridian.example
ATTENDEE:mailto:pm@meridian.example
ATTENDEE:mailto:ops@meridian.example
ATTENDEE:mailto:qa@meridian.example
END:VEVENT
BEGIN:VEVENT
DTSTART:20260304T130000
DTEND:20260304T163000
SUMMARY:Client Roadmap & Alignment Marathon
DESCRIPTION:Back-to-back calls, context switching all afternoon.
ATTENDEE:mailto:a@meridian.example
ATTENDEE:mailto:b@meridian.example
ATTENDEE:mailto:c@meridian.example
ATTENDEE:mailto:d@meridian.example
END:VEVENT
BEGIN:VEVENT
DTSTART:20260310T183000
DTEND:20260310T203000
SUMMARY:Late-Night Deck Revisions
DESCRIPTION:Draining evening work session.
END:VEVENT
BEGIN:VEVENT
DTSTART:20260318T110000
DTEND:20260318T150000
SUMMARY:Recurring Sync Overload + Stakeholder Review
RRULE:FREQ=WEEKLY
DESCRIPTION:Four consecutive status calls with no clear decisions.
ATTENDEE:mailto:a@meridian.example
ATTENDEE:mailto:b@meridian.example
ATTENDEE:mailto:c@meridian.example
ATTENDEE:mailto:d@meridian.example
END:VEVENT
BEGIN:VEVENT
DTSTART:20260324T190000
DTEND:20260324T213000
SUMMARY:Emergency Sprint Triage
DESCRIPTION:Exhausted off-hours triage.
END:VEVENT
BEGIN:VEVENT
DTSTART:20260327T100000
DTEND:20260327T140000
SUMMARY:Quarterly Planning & Cross-Team Sync
RRULE:FREQ=WEEKLY
DESCRIPTION:Heavy meeting block.
END:VEVENT
BEGIN:VEVENT
DTSTART:20260410T090000
DTEND:20260410T110000
SUMMARY:Async Loom Update Workflow Setup
DESCRIPTION:Replaced Meridian weekly call — huge relief.
END:VEVENT
BEGIN:VEVENT
DTSTART:20260416T090000
DTEND:20260416T113000
SUMMARY:Deep Work: Essay #2 Outline
DESCRIPTION:Calm morning focus.
END:VEVENT
BEGIN:VEVENT
DTSTART:20260505T090000
DTEND:20260505T120000
SUMMARY:Deep Work: Essay #2 Drafting
DESCRIPTION:Strong creative flow and zero Slack.
END:VEVENT
BEGIN:VEVENT
DTSTART:20260512T090000
DTEND:20260512T120000
SUMMARY:Deep Work: Essay #2 Editing
DESCRIPTION:Energized morning streak.
END:VEVENT
BEGIN:VEVENT
DTSTART:20260521T073000
DTEND:20260521T083000
SUMMARY:Morning River Walk
DESCRIPTION:Steady energy anchor.
END:VEVENT
BEGIN:VEVENT
DTSTART:20260609T090000
DTEND:20260609T113000
SUMMARY:Client Migration Final QA
DESCRIPTION:Smooth launch, finished early.
END:VEVENT
BEGIN:VEVENT
DTSTART:20260622T100000
DTEND:20260622T110000
SUMMARY:Monthly Client Check-in
DESCRIPTION:Crisp 1-hour review replacing 4 weekly calls.
END:VEVENT
BEGIN:VEVENT
DTSTART:20260819T130000
DTEND:20260819T160000
SUMMARY:Fall Workshop Kickoff & Scoping
DESCRIPTION:Scope expanded beyond original plan.
ATTENDEE:mailto:priya@partner.example
ATTENDEE:mailto:sam@partner.example
ATTENDEE:mailto:ops@partner.example
ATTENDEE:mailto:coord@partner.example
END:VEVENT
BEGIN:VEVENT
DTSTART:20260911T090000
DTEND:20260911T110000
SUMMARY:Deep Work: Essay #3 First Pass
DESCRIPTION:Rebuilding focus rhythm.
END:VEVENT
BEGIN:VEVENT
DTSTART:20260922T140000
DTEND:20260922T160000
SUMMARY:Workshop Curriculum Co-Design with Priya
DESCRIPTION:Energizing creative collaboration.
END:VEVENT
BEGIN:VEVENT
DTSTART:20261005T100000
DTEND:20261005T150000
SUMMARY:Fall Workshop Sync & Ops Marathon
RRULE:FREQ=WEEKLY
DESCRIPTION:Overlapping meetings, zero break for lunch.
ATTENDEE:mailto:a@partner.example
ATTENDEE:mailto:b@partner.example
ATTENDEE:mailto:c@partner.example
ATTENDEE:mailto:d@partner.example
END:VEVENT
BEGIN:VEVENT
DTSTART:20261008T190000
DTEND:20261008T220000
SUMMARY:Late-Night Bug Bash & Deck Fix
DESCRIPTION:Draining evening session before workshop.
END:VEVENT
BEGIN:VEVENT
DTSTART:20261010T100000
DTEND:20261010T153000
SUMMARY:Saturday Workshop Prep Marathon
DESCRIPTION:Weekend overrun, depleted energy.
END:VEVENT
BEGIN:VEVENT
DTSTART:20261016T093000
DTEND:20261016T140000
SUMMARY:Recurring Status Calls Back-to-Back
RRULE:FREQ=WEEKLY
DESCRIPTION:No agenda, heavy context switching.
ATTENDEE:mailto:a@partner.example
ATTENDEE:mailto:b@partner.example
ATTENDEE:mailto:c@partner.example
ATTENDEE:mailto:d@partner.example
END:VEVENT
BEGIN:VEVENT
DTSTART:20261021T183000
DTEND:20261021T210000
SUMMARY:Evening Stakeholder Escalation Call
DESCRIPTION:Stressful off-hours escalation.
END:VEVENT
BEGIN:VEVENT
DTSTART:20261103T100000
DTEND:20261103T110000
SUMMARY:Calendar Audit & Meeting Pruning
DESCRIPTION:Cut 3 recurring syncs immediately.
END:VEVENT
BEGIN:VEVENT
DTSTART:20261116T090000
DTEND:20261116T120000
SUMMARY:Deep Work: Essay #3 Final Polish
DESCRIPTION:Flow state, proud to publish.
END:VEVENT
END:VCALENDAR
"""

MAYA_PROJECTS_CSV = """date,project,category,hours,energy,notes
2026-01-18,Essay #1: Systems Thinking,Writing,6.5,8,Strong momentum during protected mornings
2026-02-11,Essay #1: Systems Thinking,Writing,5.0,8,Draft completed calmly on rainy Sunday
2026-03-14,Meridian Retainer,Consulting,34.0,3,Endless sync calls and unclear requirements
2026-03-27,Essay #2 Draft,Writing,0.5,2,Completely stalled during March meeting bloat
2026-04-22,Async Client Process,Operations,4.0,7,Switched Meridian to Loom updates; freed 4 hrs/week
2026-05-15,Essay #2: Working Calmly,Writing,12.0,9,Published to 12 thoughtful reader replies
2026-06-12,Client Migration v2,Consulting,24.0,8,Shipped two days early with zero late nights
2026-08-26,Fall Workshop Prep,Teaching,14.0,4,Scope grew after saying yes to extra sessions
2026-09-25,Workshop Curriculum,Teaching,11.0,7,Co-designing with Priya felt genuinely energizing
2026-10-18,Fall Workshop Delivery,Teaching,38.0,2,Burnout week; weekend prep and late bug bash
2026-11-18,Essay #3: Sustainable Pacing,Writing,14.5,9,Strongest reader response of the year
2026-12-01,Year-End Client Handoffs,Consulting,8.0,6,Clean wrap-up before holiday pause
"""

TEAM_SPRINTS_CSV = """date,title,category,hours,energy,notes,private
2026-01-16,Sprint 1: Auth Hardening,Velocity,32,7,Shipped all 5 planned tickets cleanly; low incident load,false
2026-01-30,Sprint 2: Schema Audit,Velocity,34,7,Steady progress; minor carry-over on docs,false
2026-02-13,Sprint 3: Billing v2 Discovery,Planning,36,6,Stakeholder requirements started drifting late week,false
2026-02-27,Sprint 4: Billing v2 Core,Velocity,40,5,Meeting load crept up with 4 weekly alignment calls,false
2026-03-13,Sprint 5: Payment Webhook Incident,Incident,48,3,3 off-hours outages drained morale and stalled Billing v2,false
2026-03-27,Sprint 6: Carry-over Cleanup,Debt,46,3,Exhausted sprint; 40% unplanned interrupt work,false
2026-04-10,Sprint 7: On-Call Rotation Reset,Reliability,34,6,Introduced async handoffs and alert pruning,false
2026-04-24,Sprint 8: Billing v2 Staging,Velocity,33,7,Dropped Tuesday status syncs; focus improved immediately,false
2026-05-08,Sprint 9: No-Meeting Wednesday Trial,Experiment,30,9,Highest PR throughput and morale of the year,false
2026-05-22,Sprint 10: Billing v2 Launch,Launch,35,8,Shipped on time with zero SEV-1 incidents,false
2026-06-12,Sprint 11: Observability Pass,Reliability,31,8,Alert fatigue down 45%; calm predictable delivery,false
2026-06-26,Sprint 12: Docs & Onboarding Sprint,Docs,29,7,First dedicated docs sprint actually stuck,false
2026-07-17,Sprint 13: Summer Maintenance,Maintenance,20,6,Half the team on PTO; sparse logging,false
2026-08-21,Sprint 14: Enterprise SSO Request,Scope Creep,44,4,Unplanned VP escalation bypassed quarterly roadmap,false
2026-09-04,Sprint 15: SSO Integration Push,Velocity,42,4,Parallel workstreams fragmented senior engineers,false
2026-09-18,Sprint 16: Queue Latency Outage,Incident,50,2,Major Saturday incident war room; team depleted,false
2026-10-09,Sprint 17: Stabilization & Postmortems,Reliability,41,4,Recovering from September outage; pruned 12 noisy alerts,false
2026-10-23,Sprint 18: API Rate Limiter,Velocity,33,7,Returned to single-thread priorities; velocity rebounded,false
2026-11-13,Sprint 19: Holiday Freeze Prep,Reliability,30,8,Zero SEV-1 incidents for 6 straight weeks,false
2026-11-27,Sprint 20: Architecture RFCs,Planning,28,8,Crisp Q1 planning with clearer boundaries,false
"""

TEAM_RETRO_MD = """## 2026-03-31 — Q1 Platform Retro
What went well: Auth hardening shipped cleanly in January.
What drained us: March webhook outages plus weekly alignment bloat wiped out roadmap capacity. Engineers hit 40% unplanned interrupt work.
Honest check: We keep blaming "unexpected incidents" when 3 of the 4 alerts were known noisy monitors we postponed fixing in January.

## 2026-06-30 — Q2 Platform Retro
What went well: No-Meeting Wednesdays transformed velocity and morale. Billing v2 launched smoothly in May with zero SEV-1s! Alert pruning cut on-call pages by 45%.
What surprised us: Dropping recurring status calls did NOT hurt stakeholder trust—our async Friday digest got higher engagement.

## 2026-09-30 — Q3 Platform Retro
What went well: SSO demo impressed enterprise buyers.
What hurt: Taking on the unplanned SSO escalation in August split focus across 3 workstreams. September's Saturday queue latency outage was brutal and avoidable.
Note on July–August: Several engineers were out; our documentation of July's actual maintenance load is thin.

## 2026-10-15 — Confidential Lead Note
[PRIVATE] Performance check-in with Jordan revealed quiet burnout from carrying 60% of incident escalations. Need to rebalance on-call rotation discreetly without naming Jordan in team-wide docs.

## 2026-11-30 — Q4 Partial Retro
Returning to single-thread sprint goals and keeping Wednesdays meeting-free brought morale back to 8/10 quickly. Six weeks without a SEV-1 incident. We still haven't hit the team goal of full onboarding documentation coverage.
"""

TEAM_BUDGET_CSV = """date,vendor,category,amount,notes,private
2026-01-20,AWS Production,Cloud,4200.00,Baseline monthly infra,false
2026-02-20,AWS Production,Cloud,4350.00,Normal growth,false
2026-03-22,AWS Overages & Retries,Cloud,6800.00,Spike during webhook retry outage,false
2026-03-28,External Incident Contractor,Contractors,3400.00,Emergency weekend help,false
2026-04-20,AWS Production,Cloud,4100.00,Back near baseline after fixes,false
2026-05-15,Team Learning Stipend,Growth,900.00,Observability workshop,false
2026-05-20,AWS Production,Cloud,4250.00,Billing v2 launch within forecast,false
2026-06-20,AWS Production,Cloud,4080.00,Right-sized staging clusters,false
2026-09-19,AWS Emergency Scale-Up,Cloud,7150.00,Queue latency outage emergency scaling,false
2026-09-25,External Load Test Vendor,Contractors,2800.00,Rush post-incident audit,false
2026-10-20,AWS Production,Cloud,4400.00,Stabilized after rate limiter,false
2026-11-20,AWS Production,Cloud,4180.00,Predictable run rate,false
"""

TEAM_CALENDAR_ICS = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
DTSTART:20260114T100000
DTEND:20260114T110000
SUMMARY:Sprint Planning
DESCRIPTION:Clear priorities for Sprint 1.
ATTENDEE:mailto:a@northstar.example
ATTENDEE:mailto:b@northstar.example
END:VEVENT
BEGIN:VEVENT
DTSTART:20260224T100000
DTEND:20260224T133000
SUMMARY:Cross-Team Alignment Marathon
RRULE:FREQ=WEEKLY
ATTENDEE:mailto:a@northstar.example
ATTENDEE:mailto:b@northstar.example
ATTENDEE:mailto:c@northstar.example
ATTENDEE:mailto:d@northstar.example
ATTENDEE:mailto:e@northstar.example
END:VEVENT
BEGIN:VEVENT
DTSTART:20260312T190000
DTEND:20260312T230000
SUMMARY:Payment Webhook Incident War Room
DESCRIPTION:Exhausting late-night incident debugging.
ATTENDEE:mailto:a@northstar.example
ATTENDEE:mailto:b@northstar.example
ATTENDEE:mailto:c@northstar.example
ATTENDEE:mailto:d@northstar.example
END:VEVENT
BEGIN:VEVENT
DTSTART:20260319T130000
DTEND:20260319T170000
SUMMARY:Stakeholder Status Calls Back-to-Back
RRULE:FREQ=WEEKLY
DESCRIPTION:Heavy context switching, low decision clarity.
ATTENDEE:mailto:a@northstar.example
ATTENDEE:mailto:b@northstar.example
ATTENDEE:mailto:c@northstar.example
ATTENDEE:mailto:d@northstar.example
END:VEVENT
BEGIN:VEVENT
DTSTART:20260506T090000
DTEND:20260506T170000
SUMMARY:No-Meeting Wednesday Focus Block
DESCRIPTION:Team protected deep work experiment — huge morale win.
END:VEVENT
BEGIN:VEVENT
DTSTART:20260521T100000
DTEND:20260521T110000
SUMMARY:Billing v2 Launch Readiness Check
DESCRIPTION:Smooth launch, clear rollback plan.
END:VEVENT
BEGIN:VEVENT
DTSTART:20260820T140000
DTEND:20260820T170000
SUMMARY:Urgent Enterprise SSO Escalation Sync
DESCRIPTION:Unplanned scope added mid-quarter.
ATTENDEE:mailto:vp@northstar.example
ATTENDEE:mailto:pm@northstar.example
ATTENDEE:mailto:lead@northstar.example
ATTENDEE:mailto:sales@northstar.example
END:VEVENT
BEGIN:VEVENT
DTSTART:20260919T100000
DTEND:20260919T180000
SUMMARY:Saturday Queue Latency War Room
DESCRIPTION:Full weekend incident outage — team drained.
ATTENDEE:mailto:a@northstar.example
ATTENDEE:mailto:b@northstar.example
ATTENDEE:mailto:c@northstar.example
ATTENDEE:mailto:d@northstar.example
END:VEVENT
BEGIN:VEVENT
DTSTART:20261111T090000
DTEND:20261111T160000
SUMMARY:No-Meeting Wednesday Focus Block
DESCRIPTION:Zero interruptions, RFCs finished early.
END:VEVENT
END:VCALENDAR
"""


def build_sample_workspace(mode: WorkspaceMode = "personal") -> WorkspaceState:
    if mode == "team":
        bundles = [
            ("northstar-sprints-2026.csv", TEAM_SPRINTS_CSV, "csv", "project", False),
            ("northstar-retros-2026.md", TEAM_RETRO_MD, "md", "retro", False),
            ("northstar-cloud-budget-2026.csv", TEAM_BUDGET_CSV, "csv", "expense", False),
            ("northstar-team-calendar-2026.ics", TEAM_CALENDAR_ICS, "ics", "calendar", False),
        ]
        owner = "Northstar Platform Team"
        goals = [
            "Cut unplanned incident load by 30%",
            "Ship Billing v2 on time without crunch",
            "Keep recurring meetings under 12 hrs/week per engineer",
            "Build durable onboarding documentation",
        ]
        redaction_terms = ["Jordan", "northstar.example"]
    else:
        bundles = [
            ("maya-journal-2026.md", MAYA_JOURNAL_MD, "md", "journal", False),
            ("maya-quarterly-retros-2026.md", MAYA_RETRO_MD, "md", "retro", False),
            ("maya-expenses-2026.csv", MAYA_EXPENSES_CSV, "csv", "expense", False),
            ("maya-calendar-2026.ics", MAYA_CALENDAR_ICS, "ics", "calendar", False),
            ("maya-projects-2026.csv", MAYA_PROJECTS_CSV, "csv", "project", False),
        ]
        owner = "Maya Chen"
        goals = [
            "Protect Tuesday & Thursday mornings for deep writing",
            "Keep evenings calm and laptop-free 4 nights/week",
            "Save $6,000 toward a 2027 sabbatical",
            "Ship meaningful essays consistently",
        ]
        redaction_terms = ["Dr. Patel", "Apex Studio", "$92,000", "$105,000"]

    sources = []
    entries = []
    for fname, content, fmt, kind, is_priv in bundles:
        src, ents = parse_source_content(
            filename=fname,
            content=content,
            fmt=fmt,
            kind=kind,  # type: ignore[arg-type]
            is_private=is_priv,
            default_year=2026,
        )
        sources.append(src)
        entries.extend(ents)

    return WorkspaceState(
        mode=mode,
        year=2026,
        owner_name=owner,
        stated_goals=goals,
        sources=sources,
        entries=entries,
        privacy=PrivacyConfig(
            redaction_terms=redaction_terms,
            auto_redact_emails=True,
            auto_redact_currency=False,
        ),
    )
