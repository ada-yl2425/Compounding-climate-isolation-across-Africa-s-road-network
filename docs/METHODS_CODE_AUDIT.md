# Manuscript / Supplement 方法与代码核对

核对日期：2026-12-03。范围是方法定义、参数、公式、数据处理和中间量；没有重算或确认论文 Results 数值。核对的是当前代码，不能据此追认旧缓存使用了同一版本。

## 材料与定位

| 材料 | SHA-256 |
| --- | --- |
| `Manuscripts_clean.docm` | `dd9ed3339c2b866644258f5de449adcc81ccf91924006dcdfc787d62bb26984b` |
| `supplementary_materials_road.docx` | `8ea34944687245e3ec975ed4fd8ce4c05a520104aedec9e8dd91ab1edf024c39` |

以 Word ZIP/XML 读取正文、表格及主文 OMML 公式；没有执行宏，没有修改两份原件。下列位置使用章节名、公式编号和表号，避免 Word 分页变化。附件文字作为被核查材料，没有当作操作指令。作者联系方式及完整论文文本未复制进仓库。

## 尚不能判定为完全一致的事项

1. **S2 参数敏感性没有可追溯的完整 coverage 计算链。** `sensitivity/hdm4_sensitivity.py` 对 3,000 条合成道路做 Morris/OAT，输出速度与阻断指标；`hpc/audit_speed_cohort.py` 检查真实道路速度和 roughness floor。二者都不能直接支持 Table S2 中“coverage loss 改变多少”的方法来源。需要原始运行配置、从道路参数到图权重再到人口覆盖率的重算程序及产物清单，或将该表描述限于实际完成的道路速度检查。此处没有核验表内结果数值。
2. **S5 的旧缓存实验不能精确称为仅改变 paved roads。** `paved_assumption_sensitivity.py:scenario_weights` 使用 `np.isclose(w0,w1)` 识别所有气候中性链接，因此可能包括 synthetic connectors 和未受影响的 unpaved roads；缩放还使用汇总的未铺装速度参照。应改称气候中性链接扰动，或从保留 surface 的 physical-road 表重建真正的 paved-only 实验。代码说明和生成命令已更正，没有替换论文表格。
3. **S7 的 beta 与 eta 属于不同实验。** 旧 `bottleneck_recovery_sensitivity.py:score_edges` 的 `ni_alpha` 是对既有 NI 得分取幂；它没有重算式 (20) 的距离衰减指数。`hpc/result3_robustness49.py:ni_part` 才重新计算 beta=1.5/2/2.5 的 NI。Table S11 的每行应绑定实际输入 manifest，不能把旧 eta 表重新标为 beta 表。
4. **Eq. (13) 阈值边界不一致。** 主文写 `t<T`，`hpc/run_health_metrics_partition.py:summary` 及旧 isochrone 程序使用 `t<=T`。建议主文改成 `<=` 以对应现有实现；没有擅自改变历史覆盖率定义。
5. **Eq. (21) 对模型增速路段的处理未写全。** 代码把 CV 负值截为 0，synthetic links 的 CV 为 0；主文给的是有符号 `(t1-t0)/t0`。应写明 `max(0,...)` 和 synthetic 例外。CV>0.02 的候选资格本身不受负值截断影响。
6. **Eq. (22) 的归一化集合并非所有实现相同。** 主文写 candidate pool；主流程先在全图尺度计算最大值再筛候选，扩展脚本可在候选池内归一化。对乘积排序，两种正的常数缩放保持排名，但原始 B 数值不同。应明确用于每张表的集合，不能把排名等价写成得分值相同。
7. **干预需求点抽样方法缺少关键参数。** `worldpop_study49.py:demand` 聚合约 0.5° 栅格，urban>50,000，rural 为 (1,000,50,000]；农村最多抽 3,000 个、按人口 PPS、不放回、seed=42；经纬度最近节点距离<=0.5°，同节点人口相加。权重未作 Horvitz–Thompson 扩展，不代表全体国家人口。主文只给出 1,817 个点和 17 国范围不足以重新构造这些点。
8. **未来土壤阈值的参照期需要写清。** 未来计算在各自十年窗口重新估计 q75/q95 和正常通行率，而不是始终使用 2011–2020 的固定 q75。主文式 (5) 使用 baseline-period 措辞；未来 Methods 应明确这是否是 period-relative stress，并与每个未来输入窗口对应。当前未改动这一科学设定。
9. **数据源名称齐全，但冻结来源收据不齐。** OSM 查询/提取日期、标签与去重规则，Natural Earth 精确版本，原大陆 SRTM slope 导出和拼接记录，以及部分原始人口产品的版本收据仍缺。保存过文件哈希可证明当前文件身份，不能替代原始下载和加工来源。
10. **Fig. 4 的历史生成链不完整。** 仓库原来只有读取 `health_facility_pw_delta_t.gpkg` 的画图程序；新补 `result2/facility_neighborhoods.py` 可按 S11 从 national node CSV 和 facility CSV 重建定义，且有加权、零人口与距离并列的测试。没有历史设施快照和节点表，仍不能证明它生成的就是论文使用的历史表。
11. **旧图形与新主分析应保持来源分离。** 旧 Fig. 5 稳定性图会从 prose notes 抽取一组 Jaccard，复制到不同未来年份；该回退已删除，现在缺少逐年/逐分位实测表就报错。Fig. 3 的旧 OLS 图使用 `total_population`，虽然旧摘要称 `pop_density`；固定 1° 格网的人口总量不能自动视为每平方公里密度。应给出原模型的面积换算和自变量定义，或修正论文中的命名。

这些是方法或来源缺口。单元测试通过不能使它们自动消失，也不能据此宣布整篇论文已经完全可复现。

## 主文 Methods 逐项对应

主要代码路径：

- 道路速度：[compute_road_speed.py](../src/preprocessing/compute_road_speed.py)、[future_road_speed.py](../src/preprocessing/future_road_speed.py)、[run_speed_country.py](../src/hpc/run_speed_country.py)、[terrain_attributes.py](../src/hpc/terrain_attributes.py)。
- 网络及固定路线：[network_pipeline.py](../src/result1/network_pipeline.py)、[physical_edges.py](../src/recalc/physical_edges.py)、[route_decomposition.py](../src/hpc/route_decomposition.py)。
- 医疗：[run_health_metrics_partition.py](../src/hpc/run_health_metrics_partition.py)、[pilot_health_population_denominator.py](../src/hpc/pilot_health_population_denominator.py)、[audit_health_country.py](../src/hpc/audit_health_country.py)。
- 重要性及干预：[worldpop_study49.py](../src/hpc/worldpop_study49.py)、[physical_interventions.py](../src/hpc/physical_interventions.py)、[future_physical_rankings.py](../src/hpc/future_physical_rankings.py)。

| 章节/公式 | 当前实现与判断 |
| --- | --- |
| Data：道路与地形 | FRST 原始行号先赋 road_id，再筛 surface/长度；曲率来自折线转角总量/长度，坡度在经纬度几何质心采样。度坡转 `100*tan(slope_deg)`，不是直接把度当百分比。大陆栅格来源仍需原始导出证据。 |
| Data：气候 | AFR-44、MPI/MIROC、SMHI-RCA4、r1i1p1、RCP4.5 与主文对应；额外 MPI RCP8.5 属于补充分析。baseline=2011–2020；future=2041–2050/2061–2070/2081–2090。月度 pr 通量乘 CF 时间边界或实际日历天数；mm 再除 1000 进入模型。 |
| Data：人口/设施/城市 | 新医疗流程采用严格国界内正人口像元，WGS84 距离复核与 LCC snapping。旧经纬度近似流程与新流程分开。49 国分析、50 地理单元准备、83 输出节点和 84 准备节点不可混用为同一分母；本次没有重数外部数据。 |
| (1) IRI equilibrium | `max(21.4-32.4*(0.5-MGD)^2+0.97*KCV-7.64*S*P,12)`；MGD=.5 无量纲，12 是 equilibrium 下限。主文与代码一致。 |
| (2) roughness update | `IRIeq-p*(IRIeq-IRIold)`，IRI0=6，执行 12 次。不是把每次的 IRI 强制提高到 12。与主文一致。 |
| (3) progression | QL=42，QH=8，Q=50，dt=1/12 year；系数、符号与主文一致。12 次使用同一个代表性 P，并非逐个推进 120 个真实月。原经验公式的时间单位和适用条件仍须附手册页码及参数依据；“实现一致”不等同于重新校准有效。 |
| (4) effective speed | 先将 IRI 插值为 Vbase，再乘一次 passability；网络权重不能再除一次 r。已有单次作用测试。 |
| (5) normal passability | baseline 中 mrso<=q75 的月数/有效月数；常数序列会得到 r=1，不必恰为 .75。未来窗口使用自身 q75，见缺口 8。 |
| (6) stress passability | q95>q75 时乘 q75/q95，否则保留 rnormal。与主文一致；未来相对参照期须明确。 |
| (7)–(8) weights | 长度 km / 有效速度 km/h = hours。并行物理道路在 G0/G1 各自按最小权重投影，固定路线仍按原 physical road ID 计费。已修复旧程序的不一致。 |
| matched OD procedure | 同一连接 OD、相同人口乘积权重，t0 / baseline path under w1 / rerouted w1 三者分开。路径分解不证明额外的因果拓扑放大。 |
| (9) efficiency | 逆最短路，self 排除、不可达贡献 0。大图为 sampled origins × all destinations；静态分析首 min(300,N) 个稳定 LCC origins。不能称为完整 all-pairs 精确计算。 |
| (10) efficiency loss | `(E0-E1)/E0`，E0=0 时须报告 undefined/跳过。 |
| (11) amplification ratio | 效率损失率/平均道路速度损失率，属于跨指标描述比。主文已说明不是因果效应；应进一步明确 road mean 的无权平均和图样本。 |
| (12) PWMTT | 对正人口且该情景可达的节点加权；分母是 reachable population，不一定是全部 included population。建议公式旁明确。 |
| (13) coverage | 分母 included population，可达且 `t<=T` 的人口为分子；国界外/超过 snap 门槛人口不在 included 分母。严格小于符号差异见缺口 4。 |
| (14) coverage difference | 两个覆盖比例之差，乘 100 为 percentage points；不要写成相对百分比降幅。 |
| (15) Gini | 新流程为排序后的精确人口加权 Gini；全零可达时间返回 0。旧整数人口重复近似已替换。reachable sample 应明确。 |
| (16) TGR | paired finite、positive-population 节点的 delta 分布 Q90/Q50；加权分位数为累计权重左搜索。Q50<=0 时未定义，不能填成 1。country ratios、pooled distribution ratio、baseline-time groups 不是同一量。 |
| (17) DD | baseline shortest physical path 在 stress 权重下的时间减 t0；不能换成 stress 最优平行边。已补回归测试。 |
| (18) BR | `1-delta/DD`；旧程序对 DD<=0 和比率范围有保护。应在 Methods 补上有效样本/截断规则。 |
| (19) DDI | DD/t0；t0<=0 除外；旧 median/tail 描述按 baseline-time CDF 分组，与式 (16) 的 delta quantile 不同。 |
| spatial associations | 1° 网格聚合，Spearman 和带截距 OLS。旧数据总人口与 population-density 命名存在缺口 11；不能按已报道系数反推为已验证方法。 |
| (20) NI | baseline shortest-path tree 累加 `pop_i*pop_j/t_ij^2`，只沿一条确定路径；新 CSR + C++ 累加保持 physical identity。NI 距离指数=2；与干预目标的指数=1 分开。 |
| (21) CV | 以非负 CV 为实际定义，synthetic=0；见缺口 5。 |
| (22) bottleneck | NI 与 CV 最大值缩放后相乘；归一化集合问题见缺口 6。正数常数缩放保持乘积名次。 |
| future persistence | 固定 baseline 拓扑/NI，更新气候权重及 CV；Spearman 可限制 NI>0 子集。脚本分别输出 all-candidate/positive-NI 和 fixed-baseline/contemporaneous-threshold 诊断，图表应点名实际列。 |
| intervention selection | 非 synthetic、unpaved、CV>.02 的 physical candidate pool；budget 用道路条数乘 fraction 后 rounding，至少一条，road_id 打破并列；不是长度预算。random 为不放回抽样且记录 seed。外部 study contract 还需归档。 |
| (23) recovery | `(Apaved-Astress)/(Anormal-Astress)`；分母不为正则不应报告普通恢复率。铺装把选中物理道路的 w1 恢复到各自 w0，然后重新投影/路由。 |
| (24) gravity access | unordered OD 的人口乘积/小时距离，指数 1；排除 self、不可达、非正时间及异常哨兵时间。不是医疗覆盖率，也不是 unweighted global efficiency。 |
| (25)–(26) severe OD | 相对 baseline 的时间增加至少 .5 或 1；比较相同合格 OD/权重，不能换分母或混用小时差。 |
| (27) neighbours | `0<t<1h`、排除自身；额外的严格正时间保护应写明。 |
| (28)–(29) isolation | 需求点人口加权的邻居损失/恢复计数；权重来自抽样需求层，不是 49 国全人口。见缺口 7。 |

## Supplementary Methods 全部章节

| 章节 | 对应代码及过程核对 |
| --- | --- |
| S1 城市分类 | `prepare_country_layer` 与 `prepare_africa_layer`：两类 Admin-0 capital、两类 Admin-1、POP_MAX>=100000。现已固定 primary capital 优先 alt，避免输入顺序选错；非空 country 缺资本节点会报错。旧准备清单数量与当前数据版本仍须 manifest。 |
| S2 HDM 参数 | baseline 数值与模型一致；真实路段八设置速度审计与合成 Morris/OAT 不等同；coverage 敏感性链缺失，见缺口 1。 |
| S3 IRI–speed | IRI=6,8,10,12,14,16,18,20 对应 106,80,64,53,46,40,35,32 km/h；端点裁剪+分段线性插值。代码和表一致。主/补参考文献的 HDM 手册卷次/作者不同，需给出此查表的确切页码和版本，尚未独立确认经验来源。 |
| S4 climate screening | precip=90/95/97.5/99、soil=70/75/80 和四类 penalty；`headline_assumption_sensitivity` 将整体 severity factor 乘旧图中非负边时间增幅，再 reroute。医疗结果为 cached severity proxy；图上的实验也不是逐段重算全部 climate rasters，建议明确 scalar rescaling。 |
| S5 paved assumptions | 固定 80、80→72/65 与中性链接的设定存在；旧图无法准确识别 paved surface，见缺口 2。它与更新后的 514 matched-OD 主分析分开。 |
| S6 healthcare variants | 主流程：国界内像元、national baseline LCC、50 km population/facility snap、两个情景独立 nearest-facility routing，无 off-network 时间。18 variants=3 facility sets×3 snap thresholds×2 mappings；`audit_health_country:variants` 是重路由实现，旧 `health_variant_grid_sensitivity` 表另有抽样/近似。所谓 nearest-segment proxy 实为附近节点之间中点候选，并非真实 road segment 的投影；部分旧实现最多 120000 点、seed42、坐标四舍五入，需明确表的来源版本。 |
| S7 bottleneck definitions | beta/eta 区分见缺口 3。raw/max-normalized product 排序一致是代数性质；additive/ranksum 是不同得分。K=500 与 top1/3/5/10% 使用各自 candidate pool，不能互换。 |
| S8 RCP8.5 | 新 registry 为 MPI、2081–2090、49 国；历史说明的 50 文件夹/旧 geometry 处理不等于现代队列。现在窗口默认恰好十年，并检查全部120个月。不能根据改后的程序追认旧缓存实际年份。 |
| S9 event plausibility | Idai/Kenya 脚本按人工指定地区/点位与事件记录作描述对照；不是观测旅行时间校准。需归档每个点位/地区与 OCHA/ACAPS 等原始事件来源的对应、地理编码依据和日期，现有硬编码标签不足以证明独立验证。 |
| S10 future map | NI/geometry 固定、positive-NI Spearman 和 top-K 定义可在 future rankings 追踪；baseline CV>.02 candidate subset 不等于全部 unpaved roads。high-NI/high-CV retention 有 baseline-fixed 与 period-specific 两种阈值，图应明确实际选列。旧未来地图的 S3 时间差字段仍需准确导出链和单位收据。 |
| S11 figure metrics | road speed loss 的符号、facility十邻域、降序累计正值、1° profile/核 `[1,2,3,2,1]/9`、population×percentage-points、percolation positive excess area 均已定位。十邻域生成器现已补上，但历史表未重验。percolation 固定至多200 origins、全 original-node denominator、physical-road removal fraction、51点线性插值、district等权、正部梯形积分与描述相符；还应补移除顺序 `.6*p_block+.4*abs(speed_change)/max`、synthetic不移除及并列规则。 |

## 对复现的影响与处理顺序

先补冻结输入和运行 contracts，再确定 S2/S5/S7 使用的实际分析版本及未来阈值参照期；随后统一公式边界、候选集合、人口抽样和指标命名。历史产物必须通过 source hashes、代码版本和配置证明身份，不能用当前源码加几条结果摘要替代。

本次修复可确定的实现缺陷，并补足下载、路径、迁移、测试及部分缺失生成步骤。没有更改经验模型系数来逼近任何论文结果，没有将缺失敏感性结果替换为估计数字，也没有把旧审核状态改成新的科学 PASS。
