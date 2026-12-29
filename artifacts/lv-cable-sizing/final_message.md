Deliverable: /filesystem/electrical__lv_cable_sizing__blind/output/submission.zip (copy at /filesystem/output/submission.zip), five top-level files:
- wire_schedule.csv – 32 circuits (B-01..B-18, F-01..F-13, SE-1), all columns as specified.
- E-621_wire_schedule.dxf – sheet E-621, project P-4210, one TEXT line per circuit in CSV column order with abbreviation list.
- calc_book.xlsx – front_sheet (42 C dry-bulb, 46 C roof, 27.45 C earth, rho 0.60 used / 0.95 native rejected, concrete 0.55, 1030 W/m2, LF 100 %, 8 ft allowance, VD start T-1 secondary lugs, 3/3/5 % limits, mutual heating 31.09 K max (D6), tray sum OD 12.21 in, 4 large size designations, ampacity basis NFPA 70 310.14(B) engineering supervision, total $150,830.63), duct_assignment, cost_ledger.
- design_basis.md – JSON block + narrative: NFPA 70 2023 / IBC 2024 adopted by UFC 1-200-01, most restrictive governs; no VD restart at K-13; 24 branch circuits inherit upstream budget (10 LP-1 branches across K-13); SE-1 sized to the 2000 A MSB-1 bus.
- constraint_register.xlsx – 266 rows, each requirement traced to document/clause with resolution.
Key design: SE-1 6×500 kcmil CU (D1,D2,D5,D6,D9,D10; 6×348.1 A ≥ 2000 A); F-10 2×500 AL (D4,D8); F-05 3×600 AL (E1–E3); F-07 3×500 AL; roof tray F-04/F-12 2×4/0 AL, F-08/F-13 1×4/0 AL (18 CCC). Worst feeder cumulative VD 2.777 % (F-10); worst load total 4.928 % (B-17). Installed cost $150,830.63 = material $97,041.29 + labour $53,789.34, including the 6 % campus break (40,888 conductor-ft ≥ 38,000). All pre-written checks (ampacity, VD, selection, raceway, cost, schedule, declared) pass.

Deliverables: /filesystem/output/submission.zip, /filesystem/output/wire_schedule.csv, /filesystem/output/calc_book.xlsx, /filesystem/output/constraint_register.xlsx

Verification by code: 491 of 491 hard requirement checks pass; 1603 of 1603 cited source quotes were matched against the project files.