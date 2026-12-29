The model is at `submission/model.ifc`. I couldn't run it through the official verifier (no oracle in this blind run), so all results are from my own script. My checks pass every binding requirement for Phase 1 on its own and for the full build-out. The ledger check also passes, 72/72 hard checks.

**Model file.** It is IFC4 text in metres with one project and one site. The site holds 7 buildings, each modelled as a footprint extruded upward, with the required identity properties (LayoutId, LayoutType, Phase, HeightM). Each data hall has two storeys at 0 m and 4.5 m and a gross floor area of 9,100 m². The retention basin is extruded below ground, from −0.5 m to 0 m. Roads, MV lines and the connection graph are stored as JSON on the site in `DCD_Networks`.

**Layout (all phase 1 except DH_P2):**

| Building | Phase | Footprint (m) | Area | Height |
|---|---|---|---|---|
| DH_P1 | 1 | x 105–170, y 191.5–261.5 | 4,550 m² | 9 m |
| DH_P2 | 2 | x 30–95, y 191.5–261.5 | 4,550 m² | 9 m |
| SUB | 1 | x 190–230, y 172–197.4 | 1,016 m² | 5 m |
| GEN | 1 | x 274–300, y 218–240 | 572 m² | 3.5 m |
| CTP | 1 | x 204–244, y 219–240 | 840 m² | 4.5 m |
| BRM | 1 | L-shaped wall south and west of GEN and CTP | 560 m² | 8 m |
| RET | 1 | x 120–170, y 20–70 | 2,500 m² | below ground |

- Both data halls are in the northern area. DH_P2 is the second hall, so DH_P2's program count of 2 is read as two halls in total.
- The berm screens the generator yard and cooling plant from both nearby homes using Phase 1 structures only.

**Roads and power lines (6 m wide roads):**
- RD_P1 (phase 1) is 362 m: the entrance is at (180, 0) on the south frontage, the road runs north up the corridor between the wetlands, then east along y = 252.
- RD_P2 (phase 2) is 108 m: it branches off RD_P1 at (180, 252), runs north to y = 270, then west to x = 90.
- MV_P1_UTIL (phase 1) runs from the power entry to the substation; MV_P1_DH1 (phase 1) feeds DH_P1; MV_P2_DH2 (phase 2) feeds DH_P2.
- Each MV line ends 1 m from the substation, so they connect there. No line passes under any building.

**Key results:**

| Check | Result | Limit |
|---|---|---|
| Cost, full build-out (273.8 m MV + 0.3 × 470 m road) | 414.8 | ≤ 473 |
| Cost, Phase 1 (147.1 m MV + 0.3 × 362 m road) | 255.7 | ≤ 314 |
| Worst noise at a home (R2, full build-out) | 37.3 dB | ≤ 42.35 dB |
| Generator yard visible from R1 or R2 | No | must be hidden |
| Building footprint | 11,528 m² | ≤ 13,529.6 m² |
| Retention area vs. required (full build-out) | 2,500 m² vs. 1,693 m² | at least required |
| Retention area vs. required (Phase 1) | 2,500 m² vs. 1,080 m² | at least required |
| Generator yard to nearest occupied building | 30 m | ≥ 28 m |
| Data-hall setback from lot lines | 18.5 m | ≥ 18 m |
| Nearest building to a wetland | 11.8 m | ≥ 8 m |
| Furthest building from a road | 12 m | ≤ 18 m |
| Total MV length vs. longest straight-line distance it serves | 273.8 m vs. 153.3 m | at least that distance |

**Where the verifier might differ from my checks:**
- I reported the noise with DH_P1's roof unblocked in the worst case. Even if the cooling plant also got no screening credit, the levels stay under 42.35 dB. The generator yard's screening is required and is provided by the berm.
- I followed the example file in using text labels (IFCLABEL) for the property values, although the contract names IfcText. I assumed the example is the safer guide, since it's described as demonstrating every convention.
- I named the power-entry node "POI" in the graph; the schema doesn't fix that name.
- Only the halls and the basin have storeys and a gross floor area entry, as in the example.

**Other files:**
- `calcs/design_calcs.txt` holds the calculation record that the ledger cites.
- `/tmp/work/gen.py` is the script that generated the model and ran all the checks.

Deliverables: /app/files/frontier__DCBim__p6_002/submission/model.ifc

Verification by code: 72 of 72 hard requirement checks pass; 113 of 113 cited source quotes were matched against the project files.