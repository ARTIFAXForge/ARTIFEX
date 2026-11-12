# 复现核对（2026-11-13 05:17）

> 由 `scripts/ereproduce.py` 生成：把 `outputs/` 复制到临时目录，删掉要核对的那项结果，按原来的方式（跑过 `--final` 的用 `--final`）重跑，比较新文件与登记表里最后一次登记的校验值。只报告是否一致，不显示结果；`outputs/` 本身没有被改动（前后的校验值快照相同）。

```
一致    outputs/e21_pool_rulers.json  （28.7 秒）
  一致    outputs/e21_pool_rulers.md  （28.7 秒）
  一致    outputs/e22_t5_blind.json  （0.8 秒）
  一致    outputs/e22_t5_blind.md  （0.8 秒）
  一致    outputs/e23_dsl_frame.json  （0.2 秒）
  一致    outputs/e23_dsl_frame.md  （0.2 秒）
  一致    outputs/e24_rank_gradient.json  （0.2 秒）
  一致    outputs/e24_rank_gradient.md  （0.2 秒）
  一致    outputs/e25_ruler_dispersion.json  （3.5 秒）
  一致    outputs/e25_ruler_dispersion.md  （3.5 秒）
  一致    outputs/e26_cluster_by_firm.json  （0.2 秒）
  一致    outputs/e26_cluster_by_firm.md  （0.2 秒）
  一致    outputs/e27_bootstrap_check.json  （16.9 秒）
  一致    outputs/e27_bootstrap_check.md  （16.9 秒）
  一致    outputs/e35_skill_count.json  （0.2 秒）
  一致    outputs/e35_skill_count.md  （0.2 秒）
  一致    outputs/e38_boundary_decomposition.json  （37.2 秒）
  一致    outputs/e38_boundary_decomposition.md  （37.2 秒）
  一致    outputs/e39_control_propagation.json  （0.2 秒）
  一致    outputs/e39_control_propagation.md  （0.2 秒）
  一致    outputs/e41_years_robustness.json  （4.3 秒）
  一致    outputs/e41_years_robustness.md  （4.3 秒）
  一致    outputs/e28_boundaries_by_years.json  （0.2 秒）
  一致    outputs/e28_boundaries_by_years.md  （0.2 秒）
  一致    outputs/e34_ruler_reliability.json  （0.2 秒）
  一致    outputs/e34_ruler_reliability.md  （0.2 秒）
  一致    outputs/e36_threshold_sim.json  （0.0 秒）
  一致    outputs/e36_threshold_sim.md  （0.0 秒）
  一致    outputs/e44_data_checks.json  （3.2 秒）
  一致    outputs/e44_data_checks.md  （3.2 秒）
核对 30 个已登记的结果文件：一致 30，不一致 0
```

## 补做（2026-11-13 05:32）：E45、E46

E45（描述统计）、E46（逐个去掉一个行业）是在上面的核对之后登记的，单独核对：

```
  一致    outputs/e45_descriptives.json
  一致    outputs/e45_descriptives.md
  一致    outputs/e46_leave_one_industry.json
  一致    outputs/e46_leave_one_industry.md
核对 4 个已登记的结果文件：一致 4，不一致 0
```

合计 34 个已登记的结果文件，全部逐字节一致。

## 补做（2026-11-13 05:45）：E47

```
  一致    outputs/e47_merge_intern.json
  一致    outputs/e47_merge_intern.md
核对 2 个已登记的结果文件：一致 2，不一致 0
```

合计 36 个已登记的结果文件，全部逐字节一致。

## 补做（2026-11-13 06:05）：E48

```
  一致    outputs/e48_magnitude.json
  一致    outputs/e48_magnitude.md
核对 2 个已登记的结果文件：一致 2，不一致 0
```

合计 38 个已登记的结果文件，全部逐字节一致。
