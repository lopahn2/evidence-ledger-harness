Deliverables (all in /app/files/dc_model__hall_seed005_d100__mep_routing/output/):
- solution.py: a self-contained ifcopenshell 0.8.4 + numpy script. All drawing data is written in as literals. It runs headless in about 9 s, gives the same result every run, passes validation with express_rules=True before writing, and writes the IFC4 file to sys.argv[1] (default output/model.ifc).
- model.ifc: the model the script writes. Units are mm and placement matrices are in metres (is_si). Structure is Project > Site > Building > Storey. It contains:
  - the L-shaped access floor as 2 panels (z -35 to 0) and the perimeter walls;
  - 8 columns (C3 left out because it falls in the north-east cut-out), running 0 to 3050;
  - 94 racks (IfcFurniture, USERDEFINED, "Rack"), laid out bay by bay from x 1800, with the cross-aisle east edge at 12600. South-facing items sit at 0° and north-facing at 180°, turned about the footprint centre;
  - 12 in-row CRAHs (CRAH-A01 to D03) and 4 perimeter CRAHs (CRAH-01 to 04);
  - PDU-01 to 04, each with its front flush with the front of its row;
  - the CAC-BC containment: 4 roof panels split at columns A1/B1/C1 and at the cross aisle, plus 4 doors;
  - 104 sprinkler heads: 94 on the ceiling with deflectors at +3025 and 10 in the aisle at +1890.
  Racks, CRAHs, PDUs and every service element carry Pset_DCM_* property sets.
- reconciliation.json: lists each drawing note with how it was applied, plus the computed design values.

Routing decision: A-602 sets the deflector at +3025 and its schedule governs. With the 460 mm standoff, nothing can sit above +2565 under a head, which is below the 2600 minimum clear height, so there is no overhead zone. All three services therefore run under the floor:
- Telecom tray CT-1 (683 × 127), z -598 to -471. It runs from the entry at y 12150 down a west spine at x 1450, with runs at y 8860 (rows C and D) and y 4760 (rows A and B).
- Chilled water CHW-1 (outside diameter 114.3 mm, checked for clashes at 168.3 mm with insulation), centreline z -290. It runs from the entry at y 12470 down a spine at x 1740. Headers at y 9870 (rows C and D) and y 3870 (rows A, B and the perimeter units) feed branches to CRAH-02, 03 and 04.
- Busway BW-1 (128 × 147), z -200 to -53. It enters at y 12860, drops at x 2160, runs east at y 9570, links down at x 18528, and runs back west at y 5470. This wraps around the end of the tray so the two never cross.
- 32 busway hangers (z -53 to -35) at no more than 1375 mm centres, against the 1500 mm limit.

Key results:
- Every row is covered for at least 16,360 mm of its 20,400 mm length by each service (80.2 %).
- The farthest CRAH is 2449.5 mm from chilled water, under the 2500 mm limit.
- Tray and busway are at least 304 mm apart in plan.
- The largest overlap between solids is 0 mm.
- Route lengths are tray 41,915.5 mm, busway 42,243.0 mm and chilled water 55,217.4 mm, all under the floor; nothing runs overhead.
- All five check scripts pass (contract, fit-out, clash, routes, code), and the ledger check passes all 83 hard checks.
- Explicit drops were not modelled: any drop would have to enter the 0 to 2600 band, which must stay empty.

Deliverables: /app/files/dc_model__hall_seed005_d100__mep_routing/output/solution.py, /app/files/dc_model__hall_seed005_d100__mep_routing/output/model.ifc, /app/files/dc_model__hall_seed005_d100__mep_routing/output/reconciliation.json

Verification by code: 83 of 83 hard requirement checks pass; 45 of 45 cited source quotes were matched against the project files.