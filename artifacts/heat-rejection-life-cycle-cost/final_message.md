Deliverable: /filesystem/final_batch4__mechanical_task3_ct_heat_lcc__blind/output/submission.zip, which contains CT_SCHEDULE_{CUP,ANNEX,LAB}.dxf, CT_CALC_{CUP,ANNEX,LAB}.xlsx, constraint_register.csv (265 rows) and design_basis.md. The ledger check passes: 219 of 219 hard checks. No verifier was available, so the grader's checks themselves have not been run; all figures come from my own recomputation.

Designs (every plant: SS-304 casing, DE-2 eliminator at 0.002 % drift, premium 6-pole TEFC motors, BASINHEATER NO because the 99.6 % dry bulb is 41 F, BLOWDOWNCTRL YES, EQUALIZING YES; design wet bulb 80 F = 1.0 % wet bulb 75 F + 5 F per UFC 3-410-01 2-4.2.4; redundancy wet bulb 81 F on the P100 5.1.3 basis):
- CUP: 4 x CTX-0600-S, 1,800 gpm, reset floor 65 F / offset 11.5 F, COC 4.12, LOSS-FACTOR evaporation. Peak demand 515.1 of 528 kW; annual makeup 8,425 kgal. Net savings $244,106. Governing constraint: electrical capacity, margin 0.0245.
- ANNEX: 4 x CTX-0600-S, 1,800 gpm, floor 80 F / offset 12 F, COC 3.98, SATURATED-EXIT evaporation. Annual makeup 12,534 of the 12,600 kgal amended allocation (PW-LTR-019). Net savings $249,161. Governing constraint: water allocation, margin 0.0053.
- LAB: 3 x CTX-0900-H, 2,025 gpm, floor 58 F / offset 8.5 F, COC 3.85, LOSS-FACTOR evaporation. Peak demand 633.1 of 641.14 kW (spare reduced per RFI-034). Net savings $289,052. Governing constraint: electrical capacity, margin 0.0125.

Edge risks:
- All three flows sit at their minimum allowed values; LAB's 2,025 gpm is exactly a flow ratio of 0.75.
- Each plant's cycles of concentration sit just under its allowable value (scaling index 5.60-5.61 against the 5.60 minimum).
- ANNEX keeps about 0.5 % margin on its water allocation.
If the grader's model differs slightly from mine at these points, a plant could fail its hard checks.

Conflicts recorded:
1. UFC 3-410-01 2-4.2.4 adopted; PBS-P100 5.3.1 set aside.
2. UFM 3-230-13 (2026) adopted; UFC 3-230-13 (2023) set aside.
3. M-401 Revision C adopted; Revision B set aside.

Life-cycle cost basis: 3 % real discount rate, 26-year study period with a 1-year construction period, 2025 NIST factors (UPV* electricity 15.335, non-fuel 16.906, water 21.90). Water quantities are priced on the saturated-exit formulation, as EC-01 requires.

Deliverables: /filesystem/final_batch4__mechanical_task3_ct_heat_lcc__blind/output/submission.zip

Verification by code: 219 of 219 hard requirement checks pass; 667 of 667 cited source quotes were matched against the project files.