The method package for the three-lift frame extension is built and zipped at /filesystem/field_eng__constructability_4d__blind/output/submission.zip, which holds the six files. No verifier was available in this blind run. The checks that did pass are the ledger check (4,891 of 4,891 hard checks, all 2,912 citations found in their sources) and my own four check scripts, each run against the zip.

**What is in the zip**
- **construction_sequence.csv**: all 294 issued activities (42 zone-lifts × 7 activity types). It keeps the issued IDs, durations, crews, crane hours and dependencies, with finish_day = start_day + duration. Workspace volumes are worked out from the zone and scaffold geometry. The last activity finishes on day 197, against the day-250 deadline in TWP-09 rev C clause 3.3.
- **stability_check.csv**: one row per zone-lift. The lateral demand is the greater of 12 psf wind on the exposed area and 2% of the vertical load. 30 zone-lifts lean on the slab of an adjacent zone that has reached its early-strike age; the other 12 use XB-1 bracing at 4,000 lb per braced bay. Every row is a pass.
- **occupancy_report.csv**: one row per zone-lift. The occupied and shored days are taken from the programme itself. Crane hours are the issued totals and laydown units come from the zone work schedule.
- **temporary_works.json**:
  - **Shoring:** SP-16 posts at a grid from the catalogue options, with the load per post within the post's rating and enough extension to reach the soffit.
  - **Reshoring:** every zone-lift is reshored to RS-16 at 8 ft centres. Forms are struck at the mix's early-strike age (7 days for M40-PUMP, 4 for M50-HE), and the reshores stay until 28 days after the pour.
  - **Scaffold:** SF-3 in bands A–D and SF-5 in bands E–G. Duty class is medium where the floor below is occupied and heavy for the crane-and-bucket bands E–G. Platforms are fully planked, guardrails sit between 38 and 45 in, and ties are set where height exceeds 4 × base width, at the levels 1926.451(c)(1)(ii) gives. Mud sills keep bearing under 2,000 psf.
  - **Crane:** for each zone, the radius from the standing position to the zone centre and the chart capacity there are at least the heaviest pick. Option 3 is used for the 34.5 kV line, with a 10 ft minimum approach and a marked-off radius no more than 145 ft.
- **constraint_register.csv**: 497 rows. It cites only the documents in force: TWP-09 rev C and 29 CFR 1926.451, .703, .250, .34 and .1408. Rows carry the values the design applied.
- **method_note.md**: prose of well over 200 words. It says TWP-09 rev C governs over the superseded rev B and the issued activity list governs over the rev A baseline; MS-14 is outside this package. It also covers the striking and reshoring method, what governs each zone, the margins, and the LivingBIM dataset credit under CC BY 4.0.

**Site-wide peaks against the limits**

| Limit | Peak in the programme | Allowed |
|---|---|---|
| Shoring yard (governs) | 3,595.8 sf | 3,600 sf |
| Crane hours per day | 9.88 h | 10 h |
| Gangs at work | 7 | 8 |
| Scaffold face in the yard | 111.1 ft | 120 ft |
| Laydown units | 16 | 16 |
| Stair-core zones shored at once | 1 | 1 |

The yard and laydown run at or within 4.2 sf of their limits, so any change to the programme dates will probably need these peaks rechecked. The mean zone-lift price is 935.7. The figures are also in /tmp/work/summary.json.

Deliverables: /filesystem/field_eng__constructability_4d__blind/output/method_note.md, /filesystem/field_eng__constructability_4d__blind/output/submission.zip, /filesystem/field_eng__constructability_4d__blind/output/construction_sequence.csv, /filesystem/field_eng__constructability_4d__blind/output/stability_check.csv, /filesystem/field_eng__constructability_4d__blind/output/occupancy_report.csv, /filesystem/field_eng__constructability_4d__blind/output/constraint_register.csv, /filesystem/field_eng__constructability_4d__blind/output/temporary_works.json, /tmp/work/aux_zone_lift.csv, /tmp/work/aux_activity.csv

Verification by code: 4891 of 4891 hard requirement checks pass; 2912 of 2912 cited source quotes were matched against the project files.