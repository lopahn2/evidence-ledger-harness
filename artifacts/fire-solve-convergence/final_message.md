Deliverable: /filesystem/CFDME-2025-041_transient_solve_disposition_revA.docx. It is a 7-page Word technical note on the firm letterhead, dated 10/10/2025. It is prepared by G. Selby, PE (AZ #48213) and reviewed by M. Falk, PE (AZ #42798). It closes with the seal block and the stamp boundary "CFD thermal analysis only. Fire-resistance rating certified separately by others." The signature lines are left blank for wet or digital signing.

Disposition: attempt 3 is rejected and a fourth steady attempt is not authorized. One transient LES case is authorized: 3.1-B (240°, 8 m/s).

Residual plateau: it is the plume's puffing frequency, not a numerical artefact. The standard's formula f = 1.5·D^-1/2 with D = 3.0 m gives 0.87 Hz (0.8660 Hz) and a period of 1.15 s (1.1547 s). The run showed about 1.15 s (0.87 Hz, 0.8696 Hz). The difference is 0.41 %, which is within the ±0.43 % resolution of a period stated to two decimals. No steady solution exists (Modeling Standard §4).

Non-conforming items in the delivered setup, and what each should be:
- Steady SIMPLE loop → transient PIMPLE LES.
- k-epsilon turbulence → WALE or dynamic Smagorinsky.
- Residual controls with operator overrides → removed.
- Time-control block → the authorized block below.
- Radiation at 32 rays, one grey band → 4 angular directions and 2 bands split at 2.5 µm.
- No conjugate wall-heat-transfer coupling → multi-region coupling.
- Chemistry every 5 iterations → every time step.
- The setup copied from the Dry Wash aerospace case → void.
- Inlet flow direction written as a math angle → compass convention.
- To confirm: the inlet profile is actually applied, and the roughness source is recorded.

Authorized time-control block:
- fireFoam; startFrom latestTime; startTime 0 s; stopAt endTime.
- endTime 31.10 s (8.00 s startup + 20 × 1.1547 s = 31.0940 s, rounded up).
- deltaT 0.001 s; writeControl adjustableRunTime.
- writeInterval 0.0461 s (at most 1.1547 s / 25 = 0.046188 s).
- purgeWrite 0; writeFormat ascii; writePrecision 8; writeCompression off; timeFormat general; runTimeModifiable true.
- adjustTimeStep yes; maxCo 0.9; maxDeltaT 0.01 s (from the reference dictionary).

Entries that differ from Mulshi's delivered block:
- startFrom: startTime / latestTime.
- endTime: 2000 / 31.10 s.
- deltaT: 0.01 s fixed / 0.001 s initial.
- adjustTimeStep: no / yes.
- writeControl: timeStep / adjustableRunTime.
- writeInterval: 100 steps / 0.0461 s.
- writePrecision: 6 / 8.
- maxCo: not set / 0.9.
- maxDeltaT: not set / 0.01 s.

Mesh: attempt 3 ran on the production mesh (11,214,862 cells, domain top 40 m, conjugate zones, checkMesh OK). It is logged as built from revC, but that is not shown:
- The geometry hash in the log (a4f2c8b9…) matches neither the revC file on record (2a3fca86…) nor revD.
- The meshed wall is 6.104 × 3.654 m in plan and 3.048 m high. That matches neither revC's 1830 × 305 × 2745 mm panel nor revD's 3355 mm height.
- Peer-review checklist item 7 therefore stays open, and the mesh carries forward only once its geometry is reconciled to the revC file or it is regenerated from that file.

Verification: the three-grid study ran on separate fluid-only meshes. It covers dx = 0.5 m (D*/dx = 7.52), Pope 84 % on its own fine grid, recovery of the puffing period, and no GCI. It does not cover:
- the production mesh, or the Pope test on it;
- the conjugate zones;
- the ≥4× tie refinement (the log shows a factor of 2 unless the leaf bulk is at L5);
- wall y+, the 40 m domain top, or revD.

Carry forward:
- The mesh, under the conditions above.
- The wind inlet: atmBoundaryLayerInletVelocity, Uref 8.0 m/s at Zref 6.1 m, z0 0.03 m, d 0.0 m.
- EDC combustion and the fluid thermophysics. The fuel feed must be checked: 30.1 MW needs 0.6744 kg/s with this fuel surrogate.
- The probes and the domain decomposition.

Cost, on the study fine-grid rate (40.00 s simulated in 20,700 s, i.e. 517.50 wall s per simulated s):
- One case: 4 h 28 min (16,094.25 s).
- Six-case matrix: 26 h 49 min (96,565.50 s).
The firm basis cannot be met:
- Not met: the mesh, the solver stack, and taking the rate from the production grid.
- Not demonstrable: the core count.
- Not confirmable: that cloud-burst provisioning time is excluded.
- Met: the case count of 6 (the client's 270° request is already in the signed six).
- At risk: CO-002 may put two cases on a different mesh.

The Courant margin on the study run was zero (maximum 0.90 against the 0.9 limit; mean step 2.2e-3 s), and the production mesh has 0.0625 m fluid cells. The time step can therefore only stay the same or fall. The figure is a lower bound only and should not be quoted or used for pricing. The authorized run becomes the run of record for re-projection.

Attempt 3 consumption: 6 h 41 min (24,060 s) on 64 cores, 424.3 CPU-hours and 26.73 node-hours. That is 1.49 times (149.49 %) one authorized case, 2 h 12 min (7,965.75 s) more, and 24.92 % of the matrix figure. The last 25 iterations include 4,835.5 s (1 h 20 min 36 s) the log does not explain. No fields are usable downstream. What is usable: proof that the mesh decomposes and runs, memory per process (3.14 GiB), the puffing mode as a diagnostic only, and the log as the record.