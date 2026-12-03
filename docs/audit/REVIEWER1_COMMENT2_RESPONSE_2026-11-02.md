# Reviewer 1 comment 2: incremental value of climate vulnerability in paving priority

> 历史审计记录：状态和代码定位以记录日期为准。本文不构成当前执行指令；当前方法与代码对应关系见 [方法核对](../METHODS_CODE_AUDIT.md)。

## Decision from the current rerun

The NI-only strategy obtains most of the recovery achieved by the NI×CV score **within the shared CV>0.02 eligible pool**. Thus “NI-only” means NI-only *ranking after CV eligibility screening*; it is not an intervention over all unpaved roads without CV information. Adding CV to the ranking gives a measurable but modest gain at the smallest budget and little gain at larger budgets. The revised mechanism should emphasize CV as an eligibility filter and NI as the dominant ranking signal among eligible roads, with CV providing a secondary reranking signal. The score product is not proof of equal or independent contributions from NI and CV.

All deterministic strategies use the same 1,455,643 eligible **physical roads with CV>0.02** on a continental largest connected component spanning **17 countries**, with 1,817 sampled WorldPop demand nodes. `fraction` is the fraction of this candidate pool, not of all unpaved roads in 49 countries. The objective is recovery of the paper's population-gravity accessibility index \(A\), not ordinary unweighted graph efficiency. The 49-country source inventory is broader than this intervention graph.

| Eligible-road budget | Physical roads selected | NI×CV recovery | NI-only recovery | CV-only recovery | NI×CV minus NI | Same-K NI×CV / NI selection overlap |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 0.1% | 1,456 | 57.1506% | 54.3530% | 0.05365% | **+2.7976 percentage points** | 1,128/1,456 = **77.47%**; 328 substitutions on each list |
| 1% | 14,556 | 94.7204% | 94.2689% | 1.5514% | **+0.4515 percentage points** | 13,255/14,556 = **91.06%**; 1,301 substitutions on each list |

At 2%, combined and NI are 97.1417% and 97.1399% (difference 0.00179 percentage points); at 5%, they are identical at 97.1596%. This reinforces that CV's incremental value is concentrated at the very smallest budget. Selection overlap is a description of changes in ranking, not a causal allocation of recovery to individual roads.

The 0.1% random mean in the original 200-trial Fig. 5b data is 0.09581%. A later, more precise 1,500-trial run gives **0.10026%**; if the figure includes random at 0.1%, use that later result and specify 1,500 repetitions. The 1% random mean in the available 200-trial table is 1.00665%. Avoid a fold comparison to the near-zero random mean.

Primary sources under `africa pavement/06_统计检验与结果数据/`:

- `recalc_20261030_scope49_complete/strategy_recovery_comparison_49.csv`: four strategy recoveries and percentage-point differences.
- `recalc_20261030_scope49_complete/combined_vs_NI_selection_overlap_49.csv`: exact same-K selected-road overlap.
- `recalc_20261030_scope49_complete/combined_vs_NI_difference_roads_49.csv`: physical road IDs selected only by one of the two strategies.
- `recalc_20261030_scope49_complete/intervention_all_trials_49.csv`: selected counts, shared denominator and gravity-accessibility objective.
- `recalc_20261030_scope49_complete/intervention_scope_and_units49.json`: 17-country LCC, 1,817 demand nodes and metric definitions.
- `recalc_20261030_scope49_random1500/random_0p1pct_precision_progression_49.csv`: newest random mean.
- `recalc_20261101_result3_robustness49/result3_primary_recovery_independent_replay_49.csv`: independent replay agrees exactly with primary combined-strategy values.
- `recalc_20261101_result3_robustness49/result3_score_variant_recovery_both_objectives_49.csv`: score-form sensitivity; product-family choices remain near the primary result, but additive and rank-sum alternatives at 0.1% are much weaker. Thus do not claim universal robustness to all composite score definitions.
- `recalc_20261101_result3_robustness49/result3_zero_NI_and_threshold_interpretation_49.csv`: 97.82% of eligible roads have NI=0; an inclusive median NI threshold is zero and does not define a meaningful “high-NI” set. A strict threshold and explicit denominator are essential for any bottleneck-count statement.

## Manuscript and figures

**Original Abstract:** “...paving just 0.1% of unpaved roads restored 71.7% of lost network efficiency, outperforming random paving by roughly 1,200-fold.” Replace with the candidate-pool scope, the correct accessibility objective, and 57.15% recovery; omit the unstable fold ratio.

**Original Results (Fig. 5b paragraph):** “Paving just 0.1% of unpaved roads, approximately 767 edges, restored 71.7% of the lost network efficiency, compared with only 0.06% under random selection. The recovery curve rose sharply thereafter: targeted paving of 1.0%, 2.0% and 5.0% of unpaved roads restored 91.2%, 96.1% and 99.5% of lost efficiency, respectively.” Replace 767 with 1,456 **eligible physical road segments**; replace the combined curve labels with 57.15%, 94.72%, 97.14% and 97.16%. Add NI-only 54.35% and 94.27% at 0.1% and 1%, and the two incremental differences. Random at 0.1% is 0.100% from 1,500 trials. The paragraph's final claim that “highest-return segments are those where climate sensitivity intersects with disproportionate structural control” should become “network importance primarily identifies the highest-return segments, while CV modestly improves selection at the smallest budget.”

**Original Discussion:** “Structural bottlenecks defined by the intersection of climate vulnerability and network importance, however, account for only 4.9%. Targeted paving guided by network importance restores 71.7% of lost network efficiency by upgrading only 0.1% of unpaved roads, and more than 90% by upgrading 1.0%.” The 4.9% count cannot be transferred directly to the new 17-country candidate pool. Moreover, 97.82% of eligible roads have NI=0, so a non-strict median NI cutoff is degenerate. Recalculate any bottleneck share with a strict threshold and explicit denominator or remove it. Replace the intervention percentages and metric/scope as above; explicitly state NI-only almost matches combined at 1%.

**Methods:** The old sentence says intervention fractions are relative to “the total number of unpaved graph segments in the network.” Current code selects `round(fraction × 1,455,643)` from physical candidates with `CV>0.02`, excluding synthetic links. State this denominator, note that **all four strategies share this CV-screened candidate pool**, and that restoration sets the selected physical road's stressed time to its own baseline time. Define NI, CV and normalized-product score, and label the restored outcome as the gravity-weighted accessibility recovery fraction, `(A_restored-A_stressed)/(A_baseline-A_stressed)`.

**Fig. 5b:** The original image labels 0.1%=71.7%, 1%=91.2%, 2%=96.1%, 5%=99.5%, and random 0.1%=0.06%. Redraw using `06_统计检验与结果数据/recalc_20261030_scope49_complete/strategy_recovery_comparison_49.csv` (authoritative deterministic result), the current plot copy `07_可视化数据/Fig05_干预效果与未来稳定性/b_铺装恢复曲线/fig05b_paving_recovery_curves.csv`, and the later 1,500-trial random CSV for the 0.1% random point. Show all four curves and annotate NI×CV minus NI at 0.1% and 1%. Y-axis should say recovery of gravity-weighted accessibility loss, not network efficiency. X-axis denominator should say eligible CV>0.02 physical roads in the 17-country LCC.

**Fig. 5c:** The current map GPKG is `07_可视化数据/Fig05_干预效果与未来稳定性/c_优先道路地图/fig05c_bottlenecks_top10_and_future_ranks.gpkg`. It contains only the top-10% union, not the original whole-Africa 0–100% priority-tier map. If using it, restrict geographic claims to the 17-country intervention LCC and do not label all 49 countries as mapped interventions. For direct evidence of CV reranking, a supplementary overlay can join the 328 0.1%-budget substitutions from `combined_vs_NI_difference_roads_49.csv` by `road_id`.

**Fig. 5d:** It is not a NI-only versus combined comparison. The replacement GPKG uses an explicit gravity-accessibility loss/recovery definition and covers the same 17-country LCC; revise the old 49-country-looking map/caption separately.

**SI:** Supplementary Methods S7 and Table S10 currently report 0.1%: 767 roads, 71.7/71.2/0.01/0.06%; and 1%: 7,669 roads, 91.2/91.2/0.16/1.55% for combined/NI/CV/random. Replace Table S10 using the new values and counts above, with both the percentage-point difference and selection overlap. Existing S11/S12 sensitivity claims are on the old graph and need to be reconciled with the new `result3_score_variant_recovery_both_objectives_49.csv`; they cannot simply inherit the new baseline values.

## Draft response to Reviewer 1

We agree that the original results overstated the distinct contribution of climate vulnerability (CV). We reran the intervention using the same eligible physical-road pool, budget and gravity-weighted accessibility objective for the combined NI×CV, NI-only and CV-only rankings. All strategies first restrict candidates to roads with CV>0.02; thus NI-only refers to ranking by NI within this CV-screened pool, and the combined-minus-NI difference measures the added value of CV in ranking rather than its total role in selecting eligible roads. At the 0.1% budget (1,456 roads), the combined ranking recovered 57.15% of the modeled accessibility loss, compared with 54.35% for NI-only and 0.054% for CV-only. The incremental gain over NI-only was 2.80 percentage points. At 1% (14,556 roads), the respective combined and NI-only recoveries were 94.72% and 94.27%, a 0.45-point difference. The two rankings selected 77.47% of the same roads at 0.1% and 91.06% at 1%. CV therefore provides additional information by reranking a subset of high-NI roads according to their recoverable climate-related deterioration, with a measurable gain at the most constrained budget. NI is the main discriminating ranking signal among eligible roads. We have revised the Results, Discussion, Fig. 5b and Supplementary Table S10 to state this explicitly and clarified the 17-country continental largest-connected-component scope and gravity-weighted accessibility outcome.