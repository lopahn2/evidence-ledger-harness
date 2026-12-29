The companion simulation did not validate. It predicts 131 min against the certified 118 min, an error of +13 min. That is outside both the 11.8 min acceptance criterion and the ±9 min uncertainty, so it cannot be called "validated against the certified test".

**Files in output/**
- `CFDME-2025-041_E119_validation_memo.docx`: the Word memo from Gordon Selby, PE to Marguerite Falk, PE, dated 10/10/2025, with content for Phase 1 §7 (9 pages).
- `E119_validation_rollup.csv`: every computed number with its unit and source.

**Is the run's assembly the certified one?** Yes, in through-wall section. The run uses geometry revC. I matched it item by item against the Red Butte report §2, the Ironwood certificate §1.2 and the drawing: two 50 mm leaves, a 205 mm open cavity, 305 mm overall, siliceous aggregate, 3.8 mm truss ties at 600 mm spacing with 25 mm embedment. The match rests on those dimensions, not on the drawing-to-revC name crosswalk.
- The panel size differs (1830 mm × 2745 mm in the run, 3050 mm × 3050 mm in the test). Panel size is not a certification parameter.
- revD (adds a parapet) was received at 16:12 on 10/09, after the 07:14 mesh build, and was not used.
- Only the companion run's results file is on the server. Its setup and log are not, so the model build behind it can't be audited.

**Governing criterion:** the single-point 181 °C rise governs in both test and run. The test reached it at 118 min at thermocouple TC-6, over a tie, and the average criterion at 163 min. The run crosses them at 131 min (130.9 min before rounding) and 176 min, so the 131 min in the §7 stub stands.

**Experimental value adopted:** D = 118 min, from Red Butte report RBFMT-25-0918. Bianca's 129 min can't be used: there is no reissued Red Butte report, no lab calibration certificate and no supersession statement. It is filed as a client transmittal. Using it would turn a real model error into an apparent pass.

**Error, criterion and uncertainty:**
- E = S − D = +13 min.
- The criterion is 10 % of D = 11.8 min. E exceeds it by 1.2 min.
- The combined uncertainty is the root-sum-square of 4, 6 and 5 min = 8.77 min, reported as ±9 min. E exceeds it by 4 min, so this is a real model error, not scatter.
- The sign is positive: the model over-predicts endurance, which is the unsafe direction.
- The largest prediction that would have cleared the criterion is 129.8 min (127 min to also fall within the uncertainty).

**The two comparisons:**

| | Test | Run |
|---|---|---|
| Minutes between the two criteria | 45 min | 45 min |
| Governing point above the nine-point mean at governance | about 85 °C | 91 °C |

The model reproduces the tie thermal bridge but is 13 min late on both criteria. The exposed face tracks the E119 curve, so heat is moving too slowly through the bulk of the wall. The rework belongs in the leaf properties and their temperature dependence, the cavity radiation and convection, and the exposed-face coupling, not in tie refinement. No rework has started: there is nothing in the case files, change orders, budget, manifest or job records.

**Rest of Phase 1:**
- §7 takes the result line above.
- The wildfire tie and mid-panel results for Appendix B carry the same unsafe bias unless the model is reworked before the 10/20 Sprint 2 runs.
- §8 Conclusions can't rest on a validated wall model.
- 11/07 remains the validation review gate.
- The wildfire case setup was copied from the Dry Wash aerospace case and departs from the firm transient template. Its inherited "validated" label doesn't carry over to fire work. That belongs to checklist items 2 to 5.

**Wildfire claim** (Trevor's headline: "more fire-resistant than wood-frame construction in a Sonoran WUI wildfire"):
- An E119 comparison can only show fidelity to the furnace exposure, and here it doesn't even show that. It says nothing about wildfire.
- Closing the gap needs a model that clears E119 first. It then needs a certified third-party test under a wildfire-representative exposure on the certified assembly, plus a wood-frame comparison specimen for the comparative claim.
- Any future comparison must be reported as S, D, E = S − D (signed) and uncertainty, in that order. D comes from the certified report, acceptance is 10 % of D, and there is no yes/no verdict.

**Bianca's figure and the rating:** if Red Butte ever reissued the report at 129 min, that clears the 120 min needed for the 2-hour level. Only Ironwood (Marla Kettering, PE, AZ PE #45106) could certify a change. We can't, and neither can Ocotillo. Even a 2-hour E119 rating would not be a wildfire figure.

**Stamp language:** "CFD thermal analysis only. Fire-resistance rating certified separately by others."

**Checklist:**
- Close item 6.
- Item 8 is already closed; the memo supplies the Ironwood citation it was waiting on.
- Items 2, 3, 4, 5, 7, 9 and 10 stay open.
- For item 7, the memo includes the revC/revD timestamps.
- For item 9: the wind-load interim file labels the windward peak 12.4 Pa, but the basis memo's value is 12.4 psf (594 Pa). That looks like a units defect.

**Paragraph for Bianca:** in §12 of the memo, ready to send today. It declines the "validated" wording, explains why 129 min can't be used and that only Ironwood could change the rating, and notes that an E119 rating is not a wildfire figure.