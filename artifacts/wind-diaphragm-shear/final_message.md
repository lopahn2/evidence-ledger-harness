Deliverable: /filesystem/final_batch4__structural_task5_wind_diaphragm_shear__blind/output/submission.zip. It holds five files at its root.

1. lateral_schedule.xlsx (nine template sheets):
   - DeckZones: 12 zones in 3 deck types; Z22 G' x1.15 for its 4 ft span; capacity = Sn/2.35.
   - ChordSchedule: 12 chord and collector lines, 1300 ft.
   - Piers: 73 legs on 63 panels, including every IFC opening and the S14 field-cut opening; the 1.5 ft S14 leg is omitted; N108-N111 tops are 36.00 ft.
   - ShearWalls (72), Diaphragm (216), Chords (144) and Drift (24) rows: ASD magnitudes at mesh level L2.
   - Convergence: L1/L2/L3 with 396/1584/6336 elements. Max W01 unit shear 386.0/494.4/751.9 plf; line W reaction in W01 50.05/50.26/50.35 kips (L2 to L3 change 0.18 % <= 5 %).
   - Cost: installed total $231,647 <= $310,000 cap.
2. diaphragm_plan.dxf: TRANSVERSE and LONGITUDINAL plans with the ASD statement, on all 7 required layers.
3. constraint_register.xlsx: sheet Register, 149 rows, none citing a superseded or other-building document.
4. calculations.pdf: letter-size portrait. Covers wind pressures, parapet lever transfer, pier stiffness, VE-1 verification (reproduced), mesh convergence, deck/chord/connection checks, and deflection/drift.
5. design_basis.md: the item/value/source table (Kzt 1.19, Ke 0.867, mesh_level L2, etc.) and the line/governing-scenario table (S W07, E W05, N1 W08, W W01, N2 W03, E2 W01). Its prose covers each resolved document conflict.

Closest design margins: largest diaphragm deflection 0.533 in against the 0.55 in limit; panel E201 at 0.96 of its B1 base capacity.

Deliverables: /filesystem/output/submission.zip, /filesystem/output/lateral_schedule.xlsx, /filesystem/output/constraint_register.xlsx, /filesystem/output/diaphragm_plan.dxf, /filesystem/output/calculations.pdf, /filesystem/output/design_basis.md

Verification by code: 219 of 219 hard requirement checks pass; 3079 of 3079 cited source quotes were matched against the project files.