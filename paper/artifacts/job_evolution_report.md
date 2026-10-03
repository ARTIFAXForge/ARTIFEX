# 既有岗位能力动态更新离线评测

## 评测范围

固定种子 `20260822`，9 类场景、380 个批次、10250 个技能判断。
Gold 表示在当前证据量下产品是否应报告变化；不是外部劳动力市场真实性证明。

## 总体结果

| Profile | Precision | Recall | F1 | Macro-F1 | 稳定技能误报率 | 报告数/Gold |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| legacy-1.0 | 0.7583 | 0.8621 | 0.8069 | 0.8168 | 0.1363 | 3865/3400 |
| count-free-1.3 | 0.9896 | 0.9550 | 0.9720 | 0.9655 | 0.0050 | 3281/3400 |

## 质量门槛

评测对象：`count-free-1.3`。

| 指标 | 方向 | 门槛 | 实测 | 结果 |
| --- | --- | ---: | ---: | --- |
| `change_precision` | minimum | 0.9800 | 0.9896 | 通过 |
| `change_recall` | minimum | 0.9500 | 0.9550 | 通过 |
| `change_f1` | minimum | 0.9700 | 0.9720 | 通过 |
| `macro_f1` | minimum | 0.9600 | 0.9655 | 通过 |
| `stable_false_positive_rate` | maximum | 0.0100 | 0.0050 | 通过 |

## 分场景结果

| Profile | 场景 | Precision | Recall | F1 | 稳定技能误报率 | Exact Accuracy |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| legacy-1.0 | clear_balanced | 0.9917 | 1.0000 | 0.9959 | 0.0333 | 0.9933 |
| legacy-1.0 | threshold_crossing | 0.7287 | 0.5000 | 0.5931 | 0.7444 | 0.4511 |
| legacy-1.0 | low_prevalence_trap | — | — | — | 1.0000 | 0.0000 |
| legacy-1.0 | large_n_trivial_effect | — | — | — | 0.8750 | 0.1250 |
| legacy-1.0 | many_stable_skills | — | — | — | 0.0447 | 0.9553 |
| legacy-1.0 | mixed_many_skills | 0.8357 | 1.0000 | 0.9105 | 0.0492 | 0.9607 |
| legacy-1.0 | unequal_windows | 0.9651 | 1.0000 | 0.9823 | 0.0542 | 0.9783 |
| legacy-1.0 | thirty_posting_power | 0.9922 | 0.7975 | 0.8843 | 0.0250 | 0.8290 |
| legacy-1.0 | small_sample_no_count_gate | 0.9883 | 0.8413 | 0.9088 | 0.0400 | 0.8430 |
| count-free-1.3 | clear_balanced | 0.9917 | 1.0000 | 0.9959 | 0.0333 | 0.9933 |
| count-free-1.3 | threshold_crossing | 1.0000 | 0.9806 | 0.9902 | 0.0000 | 0.9844 |
| count-free-1.3 | low_prevalence_trap | — | — | — | 0.0000 | 1.0000 |
| count-free-1.3 | large_n_trivial_effect | — | — | — | 0.0000 | 1.0000 |
| count-free-1.3 | many_stable_skills | — | — | — | 0.0007 | 0.9993 |
| count-free-1.3 | mixed_many_skills | 0.9917 | 1.0000 | 0.9959 | 0.0021 | 0.9983 |
| count-free-1.3 | unequal_windows | 0.9890 | 1.0000 | 0.9945 | 0.0167 | 0.9933 |
| count-free-1.3 | thirty_posting_power | 0.9867 | 0.9275 | 0.9562 | 0.0500 | 0.9150 |
| count-free-1.3 | small_sample_no_count_gate | 0.9875 | 0.8900 | 0.9362 | 0.0450 | 0.8810 |

## 局限

- 该 Gold 为固定种子的合成运营评测，不等价于人工标注真实招聘市场数据。
- 评测只覆盖给定技能计数后的变化检测，不覆盖 JD 抽取、技能归一或来源偏差。
- 双窗口输入不能识别窗口内部的短暂尖峰、季节性或持续趋势形状。
