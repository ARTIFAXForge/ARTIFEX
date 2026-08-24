# 既有岗位能力动态更新离线评测

## 评测范围

固定种子 `20260822`，9 类场景、380 个批次、10250 个技能判断。
Gold 表示在当前证据量下产品是否应报告变化；不是外部劳动力市场真实性证明。

## 总体结果

| Profile | Precision | Recall | F1 | Macro-F1 | 稳定技能误报率 | 报告数/Gold |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| legacy-1.0 | 0.5804 | 0.8700 | 0.6963 | 0.7269 | 0.2137 | 3897/2600 |
| guarded-1.1 | 0.9918 | 0.9781 | 0.9849 | 0.9816 | 0.0027 | 2564/2600 |

## 质量门槛

评测对象：`guarded-1.1`。

| 指标 | 方向 | 门槛 | 实测 | 结果 |
| --- | --- | ---: | ---: | --- |
| `change_precision` | minimum | 0.9800 | 0.9918 | 通过 |
| `change_recall` | minimum | 0.9500 | 0.9781 | 通过 |
| `change_f1` | minimum | 0.9700 | 0.9849 | 通过 |
| `macro_f1` | minimum | 0.9700 | 0.9816 | 通过 |
| `stable_false_positive_rate` | maximum | 0.0100 | 0.0027 | 通过 |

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
| legacy-1.0 | minimum_eligible_window | 0.9953 | 0.8025 | 0.8886 | 0.0150 | 0.8350 |
| legacy-1.0 | small_sample_guard | — | — | — | 0.7110 | 0.2890 |
| guarded-1.1 | clear_balanced | 0.9917 | 1.0000 | 0.9959 | 0.0333 | 0.9933 |
| guarded-1.1 | threshold_crossing | 1.0000 | 0.9806 | 0.9902 | 0.0000 | 0.9844 |
| guarded-1.1 | low_prevalence_trap | — | — | — | 0.0000 | 1.0000 |
| guarded-1.1 | large_n_trivial_effect | — | — | — | 0.0000 | 1.0000 |
| guarded-1.1 | many_stable_skills | — | — | — | 0.0007 | 0.9993 |
| guarded-1.1 | mixed_many_skills | 0.9917 | 1.0000 | 0.9959 | 0.0021 | 0.9983 |
| guarded-1.1 | unequal_windows | 0.9890 | 1.0000 | 0.9945 | 0.0167 | 0.9933 |
| guarded-1.1 | minimum_eligible_window | 0.9921 | 0.9375 | 0.9640 | 0.0300 | 0.9270 |
| guarded-1.1 | small_sample_guard | — | — | — | 0.0000 | 1.0000 |

## 局限

- 该 Gold 为固定种子的合成运营评测，不等价于人工标注真实招聘市场数据。
- 评测只覆盖给定技能计数后的变化检测，不覆盖 JD 抽取、技能归一或来源偏差。
- 双窗口输入不能识别窗口内部的短暂尖峰、季节性或持续趋势形状。
