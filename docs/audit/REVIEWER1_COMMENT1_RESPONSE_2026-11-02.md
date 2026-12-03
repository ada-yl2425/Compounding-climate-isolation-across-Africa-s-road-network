# Reviewer 1 comment 1: road loss, path exposure and rerouting

> 历史审计记录：状态和代码定位以记录日期为准。本文不构成当前执行指令；当前方法与代码对应关系见 [方法核对](../METHODS_CODE_AUDIT.md)。

## Judgment

The original 3.67–4.47 ratio divides a network OD time statistic by an all-road mean speed statistic. Their road samples, weights, and nonlinear speed-to-time conversion differ. It does not identify a causal network amplification component. The completed 49-country rerun supplies a matched-OD fixed-path comparison, so the original ratio and its mechanistic interpretation should be removed.

For OD pair \(i\), define \(t_{0i}\) as its baseline shortest-path time, \(t_{Fi}\) as the extreme-weather cost on that **same physical baseline path**, and \(t_{Ri}\) as the new shortest-path time in the extreme-weather graph. The fixed-path increment \(t_F-t_0\) measures degradation along the path selected at baseline; \(t_F-t_R\) measures rerouting relief. These quantities use the same OD set and aggregation weights. They are a path-cost decomposition, not a full causal topology counterfactual. With nondecreasing edge costs and common connectivity, \(t_0\leq t_R\leq t_F\).

## New verified results to use for this comment

Equal-weight mean of per-OD percentage changes, using identical connected OD sets:

| Scope | Connected / all pairs | Baseline path under stress | Rerouted path under stress | Mean relief | Mean baseline-path speed reduction |
| --- | ---: | ---: | ---: | ---: | ---: |
| International regional graph | 514 / 3,294 | +2.423% | +1.978% | 0.115 h per OD | 2.159% length weighted |
| Domestic OD on national graphs | 7,579 connected, 49 countries in source, 48 with connected nontrivial OD | +12.694% | +12.667% | 0.00123 h per OD | 10.637% length weighted |

For the international regional OD, population-product weighting yields +2.313% fixed path, +1.898% rerouted path, and 0.120 h mean relief. For domestic OD, population-product weighting yields +14.839% fixed path and +14.826% rerouted path. The two scales use different graphs and OD populations and should not be pooled into one mechanism estimate. The regional graph has 2,780 unreachable international pairs in the 49-country source set; the reported percentages condition on the 514 connected pairs.

Sources: `regional_matched_path_comparison_49.csv`, `regional_route_summary_49.csv`, `country_OD_path_exposure_details_49.csv`, `country_matched_path_amplification_49.csv` under the iCloud `06_统计检验与结果数据/recalc_20261030_scope49_complete/` directory. National pooled numbers in this note were recalculated directly from the 7,579 `connected` rows of the country OD detail CSV. The 49-country release README says these results combine a verified 44-country batch, a repaired 5-country batch, and a subsequently rerun regional aggregate.

## Draft response to reviewer

We agree that the original 3.67–4.47 ratio compared differently weighted road- and OD-level statistics and therefore could not distinguish path exposure from an additional network-mediated effect. We have removed its interpretation as a measure of causal network amplification. Using the same connected OD pairs and equal OD weights, we now compare the stressed travel time along each baseline shortest path with the shortest time after rerouting on the stressed graph. For the 514 connected international pairs, mean travel-time increases are 2.423% with routes fixed and 1.978% after rerouting; the mean rerouting relief is 0.115 h per pair. For 7,579 connected domestic pairs, the corresponding increases are 12.694% and 12.667%, with 0.00123 h mean relief. Thus rerouting buffers part of the direct path-cost increase; the fixed-versus-rerouted difference does not support assigning the original ratio to a positive topology-driven amplification. We have revised the Abstract, Results and Methods to define the three travel times, state the OD sample and weights, and distinguish all-road speed loss, baseline-path exposure, and rerouting relief. We have also revised Fig. 2 and its caption, and added the matched-path comparison and aggregation definitions to the Supplementary Information.

## Manuscript locations and replacement text

1. **Abstract, paragraph beginning “African road systems...”** Remove 9.2–9.9%, 36.3%, 41.0%, and 3.67–4.47-fold as a linked comparison. Suggested replacement sentence: “On matched connected city pairs, travel-time increases along baseline routes were partly offset by rerouting: mean increases were 2.42% before and 1.98% after rerouting for international pairs, and 12.69% and 12.67%, respectively, for domestic pairs.” The rest of the abstract has other stale rerun values and needs separate comment-by-comment reconciliation.
2. **Introduction, final paragraph; Analytical framework; Results heading and first two paragraphs.** Remove “nearly fourfold”, “network amplifies” as quantified by the all-road ratio, “strongly nonlinear” as a conclusion from that ratio, and the old 36.3%/41.0%/27.1% narrative. Explain heterogeneous baseline-path exposure and measured rerouting relief. The revised domestic OD detail has only one connected pair above a 50% time increase (1/7,579), so the old Fig. 2c annotation is invalid.
3. **Methods, Network efficiency analysis, Eq. 11 and its interpretation.** Rename any efficiency-loss-to-speed-loss quotient as a descriptive cross-metric ratio, if retained, and remove the assertion that a value above one proves nonlinear network amplification. Add the \(t_0,t_F,t_R\) matched-OD decomposition and specify equal OD versus population-product weights, connected-pair denominator, and mean-of-percentages versus percent-change-of-mean-time.
4. **Discussion and Fig. 1 conceptual caption.** Qualify “network amplification” and “cascading” claims that rely on the deleted ratio. Path location and limited alternatives can still be discussed as hypotheses or as separately supported findings, with the fixed-path/rerouted comparison described accurately.

## Figure 2 and SI decisions

| Item | Required action |
| --- | --- |
| Fig. 2a | Redraw from the new 83-city regional OD table, showing only connected international pairs; update scale and caption. The current map image reflects the old data. |
| Fig. 2b | Replace the original district “amplification ratio” choropleth with a matched-path quantity such as country mean rerouted OD increase or rerouting relief. The current data package has a country efficiency table and a district ratio layer, neither of which is automatically the matched-path effect. The figure currently maps districts while its caption says countries. |
| Fig. 2c | Replot the domestic ECDF from current connected OD; remove the old “27.1% > 50%” annotation. |
| Fig. 2d | Replace the all-road speed-loss x-axis with same-OD fixed-path increase and the y-axis with rerouted increase. A 1:1 line then displays rerouting relief; points should lie on or below it apart from numerical tolerance. Label whether dots are OD or country aggregates. |
| Fig. 2e | Do not reuse the old 93.4% normalized percolation claim: its original normalization formula was not recovered. The current figure data README says the 49-country map is still missing. This panel needs a separate reconstruction/decision. |
| Supplementary Methods S4, Table S4, and S5/Table S6 | Their “amplification factor” text and values use the old metric and must be recalculated with a defined replacement or removed. Add a compact supplementary table for the fixed/rerouted comparison, including both weightings and connected/unreachable counts. Explain physical baseline road IDs and unchanged synthetic connectors for the regional graph. |

The existing Fig. 2 image is embedded as `word/media/image2.png` in the supplied manuscript. Its Fig. 2b legend reads “Amplification ratio (x)”, Fig. 2c annotates 27.1% >50%, and Fig. 2d compares travel-time increase against mean road loss. These visual claims must change with the revised text.

## Scope caveat

This note handles Reviewer 1 comment 1. Other headline numbers in the Abstract and Fig. 2 have changed or lack new plotting data, but their final replacements should be coordinated with the remaining reviewer comments rather than inferred from this comparison alone.