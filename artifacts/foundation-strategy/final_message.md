Deliverable: /filesystem/dc_structural__foundation_strategy__blind/output/submission.zip, with six files at its root. Working copies are in /tmp/work/out.

- foundation_geometry.json: BIM standard Rev2 parameter file for 36 foundations (6 pads x F1-F5 + W1). Frost depth 42 in from the 1981-2010 100-yr freezing index of 556 F-days; bearing depths 42-48 in; campus total $493,562.
- ground_improvement_plan.json: stress concentration ratio ns = 10 (GEC 13 4.2.1, RFI-011); 30 in piers; 2 rigs (RIG-1: CR-P1, CR-P2; RIG-2: CR-P4, CR-P6); mobilisation $80,000; one modulus test per improved pad. Each improved pad carries its stiffness modulus kg, treatment depth (8-12 ft) and total pier linear feet. Replacement ratio 0.336-0.433; top-of-pier stress at most 15,237 psf.
- foundation_schedule.xlsx: 36 rows on the template; agrees with the geometry file.
- foundation_feasibility_matrix.md: per pad, the demand, bearing, settlement and angular distortion; W1 sliding, eccentricity and uplift; the governing constraint; and the cost of both alternatives.
- constraint_register.xlsx: 96 rows, substantive clauses first. Superseded documents are left out.
- design_basis.md: opens with the JSON block, then the narrative: criteria in force and documents set aside, methods, factor of safety per pad, conflicts resolved, and the campus programme.

Decisions:
- Improved: CR-P1, CR-P2, CR-P4, CR-P6.
- Spread only: CR-P3, CR-P5.
- Two rigs are needed because each rig serves at most 2 pads. CR-P4 fills the free slot on the second rig and is cheaper improved ($53,682 against $58,583 spread).
- The governing constraint on every pad is BEARING.

Checks:
- All five project check scripts pass on the zip.
- The ledger check passes: 378 of 378 hard checks, 564 of 564 citations.
- The ledger check reads the schedule from the identical copy in /tmp/work/out, because it cannot open the schedule inside the zip.
- Twelve hard constraints have no code check and were attested by quotes from design_basis.md and the matrix.

Deliverables: /filesystem/dc_structural__foundation_strategy__blind/output/submission.zip, /tmp/work/out/foundation_schedule.xlsx

Verification by code: 378 of 378 hard requirement checks pass; 564 of 564 cited source quotes were matched against the project files.