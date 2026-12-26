# MeowLauncher — exact current candidate acceptance, run #26

- Product commit: `84d7887846d6794e6198e4f1f55e842d14ca533c`
- [GitHub Actions run #26 / 51959583638](https://github.com/ETC233233/MeowLauncher/actions/runs/51959583638), December 26, 2026.
- Actual public Beta candidate `1.0.0-01226-26`; unpromoted and locally published in CI. **5/5 required jobs passed.** Optional startup probe skipped. Windows regression log records 115 Python unittest cases, OK with no skips. Run #25's two Java failures are cleared in this run.
- **201 defined UI route instances: 187 captured, 14 prerequisite-absent, 0 failed.** All three original artifact ZIP checksums, all 187 captured images' report SHA-256 values and dimensions, and the 12 new screenshots across the three surfaces were verified. Four public Beta originals are embedded here. The complete previous-candidate gallery is preserved as [historical run #25 evidence](../4c90cb8/gallery.md); do not confuse that older build with this green run.

| Matrix surface | Result | Captured / defined | Raw evidence |
|---|---|---:|---|
| Windows 2025 public Beta | passed | 64 / 67 | [Report](beta-public/report.json) · [Source index](beta-public/source-index.json) · [Complete original artifact](https://github.com/ETC233233/MeowLauncher/actions/runs/51959583638/artifacts/17917010797) |
| Windows 2025 public catalogue Review | passed | 64 / 67 | [Report](review-public/report.json) · [Source index](review-public/source-index.json) · [Complete original artifact](https://github.com/ETC233233/MeowLauncher/actions/runs/51959583638/artifacts/17917260478) |
| Windows 2022 offline Review | passed | 59 / 67 | [Report](review-offline/report.json) · [Source index](review-offline/source-index.json) · [Complete original artifact](https://github.com/ETC233233/MeowLauncher/actions/runs/51959583638/artifacts/17916563886) |
| Windows regression | passed | 115 / 115 Python unittest cases | [Job](https://github.com/ETC233233/MeowLauncher/actions/runs/51959583638/job/160649552336) |
| Portable rehearsal | passed | — | [Job](https://github.com/ETC233233/MeowLauncher/actions/runs/51959583638/job/160649551963) |
| Optional startup probe | skipped | — | not required |

[Full status and backend log excerpts](run-summary.json) · [SHA-256 manifest](SHA256SUMS.txt).

## Exact-build public Beta: four new observed routes

### Nested instance: warning row

![Invalid nested instance row with red triangle and label](beta-public/images/fixture-nested-row.png)

### Nested instance: blocked opening and movement instruction

![Valid relocation and add-game-directory instruction](beta-public/images/fixture-nested-hint.png)

### Java 17 installation: system destination

![Default Program Files vendor destination requires administrator permission](beta-public/images/java-install-system-choice.png)

### Java 17 installation: custom destination

![Custom destination changes primary button to Choose folder](beta-public/images/java-install-custom-choice.png)

All four states were reproduced through real application controls across all three matrix jobs. The inner nested profile was not imported, instance details were not opened, and both destination choices were captured without starting the download/elevation. Checksums and raw reports are preserved unchanged.

**Limits:** The current tests do not certify public JRE vendor CDN availability, real UAC acceptance, actual Microsoft premium OAuth, network game install, a running Minecraft client, actual gameplay/valid world, paired signed online rooms, production installed upgrade/installer signing, or full consumer GPU/DPI/accessibility combinations. This run's local Java custom-destination regression passed, including actual Windows JDK 17 smoke coverage; it is not an externally downloaded JRE or a real elevated install. Offline catalogue/detail prerequisites, the empty-instance Mod filters, and hosted work-area resize limits remain explicit in the reports. No publication or production release was performed.
