# Favorite matchup laboratory (NFL, research only)

## Question and protocol
Can a materially different data source and model identify both winners and failed favorites, not just lower coverage? The production forecast remains unchanged. This branch reconstructs the baseline probabilities from its annual out-of-season component forecasts and builds chronological team profiles from nflverse play-by-play. The candidate uses the last eight eligible team games, shrinkage, raw and opponent-adjusted offense/defense indicators, and pressure/turnover matchup interactions. A single fixed set of model settings was applied (ridge logistic, baseline + ridge logistic, baseline + histogram-gradient-boosted trees). Training uses earlier seasons only. No target week's plays or outcomes enter its prediction. Historical records are revised data, not vintage as-of snapshots. 2019–2025 has been examined in earlier studies, so this is exploratory, not a pristine holdout. 2026 Week 15 is a retrospective reconstruction of public frozen picks plus newly computed hypotheses, not a live challenger archive. Android private choices are excluded.

## Results (first runner execution, commit e223ffc28e4d48ac0ed3a1b14130cb12c8224c3b)
All 20 unit tests and historical CI succeeded. 28 annual PBP files; 1,871 comparison games (6 ties). Postgame diagnostic coverage: 1,849 of 1,865 decisive games. Models are compared on the identical games.

| Model | Hits | Losses | Accuracy excluding ties | Brier |
|---|---:|---:|---:|---:|
| Baseline | 1183 | 682 | 63.43% | .222365 |
| PBP logistic | 1147 | 718 | 61.50% | .228541 |
| Hybrid logistic | 1186 | 679 | 63.59% | .221875 |
| Hybrid tree | 1166 | 699 | 62.52% | .225446 |

Week 15 2026: 8/14, 12/14, 11/14, and 10/14 respectively (one tie and one pending excluded). Independent PBP reverses the erroneous ARI, CIN, IND, MIN choices while maintaining eight correct choices; TB and WAS remain errors. No one-week selection or production promotion. In history, hybrid logistic corrections (91) were mostly canceled by spoiled original correct picks (88); at baseline confidence >=70%, no hybrid model reversed any of the 128 erroneous picks, nor any correct picks. The independent PBP reversed 2 erroneous and 5 correct picks in that group. Baseline 80%+ cohort: all four models have 117 correct, 31 wrong and one tie.

## Mechanisms: pregame vs postgame
In 2026 W15 the pregame pass-EPA/play advantage averaged +.061 among winning favorites and -.054 among losing favorites; offensive hit/sack rate advantages were -1.57 and +2.44 percentage points. The levels of baseline confidence differ across the two groups (70.86% and 60.42%); these are descriptive, not universal predictive effects.

In history, postgame favorite minus opponent pass EPA/play averaged +.291 for hits vs -.230 for misses; net scrimmage turnover count averaged -.83 vs +.95. Postgame stats are outcome mechanisms, not features of that same game. Sacks or hits per pass are not all pressures. Realized values may be affected by game state; no causal claim.

## Alternative sources and experiments
- Next Gen Stats weekly: quarterback completion percentage above expectation and time to throw, runner efficiency; https://nflreadr.nflverse.com/reference/load_nextgen_stats.html
- FTN charting: available from 2022 and typically charted within 48h; number of rushers/blitzers, quarterback-fault sacks, drops. Must validate impossible values, availability, timestamp and license. https://nflreadr.nflverse.com/reference/load_ftn_charting.html ; https://nflreadr.nflverse.com/articles/dictionary_ftn_charting.html
- Dated depth charts/injury and inactives: QB and OL scenarios; current depth charts have timestamps from 2025 onward. Need historical availability audit, never use actual postgame starters as pregame features. https://nflreadr.nflverse.com/articles/nflverse_data_schedule.html
- Participation tracking 2023+ is season-end only, unsuited to live use as such. https://nflreadr.nflverse.com/reference/load_participation.html

Next: quantify a loss-risk ranking at identical alert coverage (avoid apparent gains from reducing sample size); use the resulting research artifacts to decide which paths to pursue. Train on past data and monitor immutable prospective forecasts; compare calibration, winners and false alarms separately.

## Follow-up equal-coverage risk ranking (run 50780571399; 21 unit tests, full CI successful)
The baseline had 512 decisive games with confidence >=70% and 128 losses. At an identical 20% alert budget (103 matches), baseline confidence caught 31 losses (72 false alarms), independent PBP 33 (70 false alarms), hybrid logistic 34 (69 false alarms), and tree 31 (72 false alarms). At 80%+ there is no alert advantage. In the 60–70% subgroup, hybrid logistic detected 56 losses (62 false alarms) versus baseline 46 (72 false alarms) at the same 118 alerts. These results are exploratory and do not justify a production filter. At 70–80% the pregame pass-EPA/play advantage was almost identical among baseline hits (+.1028) and misses (+.1033), although the realized advantage diverged strongly (+.3556 vs -.1885). Thus better realized passing is explanatory, but this rolling pregame feature does not discriminate that subgroup adequately.

The second run reproduced all baseline, independent PBP and hybrid logistic hit counts. The tree changed from 1,166 to 1,169 hits amid slight changes in reconstructed baseline probabilities; source revisions or numerical differences need provenance review. This strengthens the need for frozen versioned snapshots, not promotion of the tree. Latest machine-readable digest: favorite-matchup-validation-2019-2025.json.
