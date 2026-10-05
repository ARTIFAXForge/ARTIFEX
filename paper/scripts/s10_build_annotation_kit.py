# -*- coding: utf-8 -*-
"""S10 · 盲标标注包：Label Studio 配置 + 标注规程

生成到 data/annotation_samples/：
  T5_blind_label_config.xml    T5 用：领域 31 类、等级 5 级 + 「证据不足」、技能清单、把握程度
  T6B_blind_label_config.xml   T6 B 臂用：同上，但等级只有 5 级（要与第一次标注的取值空间一致，才能算 κ）
  标注规程.md                   给标注员看的规程 + 给建项目的人看的设置步骤

一致性来源（只读仓库代码与配置）：
  领域   configs/occupation_fields.yaml（31 个 code、中文名、判定说明，与生产目录一致）
  等级   artifex.models.enums.JobLevel
  技能   抽取 prompt（llm/prompts/job_posting_extraction.py）里的技能命名规则，及语料实测约定
等级判定规则取自 evolution/web_supplement.py 的年限映射——抽取 prompt 本身没有等级定义（见 level_definition.md）。
"""
from __future__ import annotations

import io
import os
import sys
import xml.etree.ElementTree as ET
from html import escape

import yaml

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
REPO = paths.REPO
sys.path.insert(0, os.path.join(REPO, "backend", "src"))
from artifex.models.enums import JobLevel  # noqa: E402

W = paths.PAPER
OUT = os.path.join(W, "data", "annotation_samples")

LEVEL_ZH = {"intern": "实习", "junior": "初级", "intermediate": "中级", "senior": "高级", "expert": "专家"}
LEVEL_HINT = {"intern": "岗位名称或正文写明实习", "junior": "应届、经验不限或 1–2 年",
              "intermediate": "3–4 年", "senior": "5–7 年", "expert": "8 年及以上"}


def fields():
    y = yaml.safe_load(io.open(os.path.join(REPO, "configs", "occupation_fields.yaml"), encoding="utf-8"))
    return [(f["code"], f["display_name"], f.get("description", "")) for f in y["fields"]]


def build_config(with_insufficient: bool) -> str:
    fs = fields()
    field_choices = "\n".join(
        f'          <Choice value="{escape(c)}" html="{escape(n)}" hint="{escape(d)}"/>' for c, n, d in fs)
    levels = [lv.value for lv in JobLevel]
    level_choices = "\n".join(
        f'          <Choice value="{v}" html="{escape(LEVEL_ZH[v])}（{v}）" hint="{escape(LEVEL_HINT[v])}"/>'
        for v in levels)
    if with_insufficient:
        level_choices += ('\n          <Choice value="insufficient_evidence" html="证据不足" '
                          'hint="没写年限、名称里也没有资历词时选这个"/>')
    # 左右两栏：左边岗位名称和 JD 原文，右边全部输入项；两栏各自滚动，标注时不用上下来回翻。
    # 只改版式，控件的 name / toName / 取值都不变，已有的标注不受影响。
    return f"""<View>
  <Style>
    .card {{ padding: 12px 16px; margin-bottom: 12px; border: 1px solid #e5e7eb; border-radius: 10px; background: #ffffff; }}
    .rule {{ padding: 8px 12px; margin-bottom: 12px; border-left: 4px solid #2a78d6; background: #f5f9ff; }}
    .htx-text {{ white-space: pre-wrap; }}
    .cols {{ display: flex; flex-wrap: nowrap; gap: 16px; align-items: flex-start; }}
    .col-text {{ flex: 0 0 55%; min-width: 0; max-height: 78vh; overflow-y: auto; }}
    .col-form {{ flex: 1 1 45%; min-width: 0; max-height: 78vh; overflow-y: auto; padding-right: 4px; }}
  </Style>
  <View className="rule">
    <Header value="盲标：只根据左边的岗位名称和 JD 原文独立作答。看不到、也不要去查任何模型结果。"/>
  </View>
  <View className="cols">
    <View className="col-text">
      <View className="card">
        <Header value="岗位名称"/>
        <Text name="title" value="$title"/>
        <Header value="JD 原文"/>
        <Text name="jd_text" value="$jd_text"/>
      </View>
    </View>
    <View className="col-form">
      <View className="card">
        <Header value="① 岗位领域（按职能选，不按公司行业选；鼠标悬停看判定说明）"/>
        <Choices name="field" toName="jd_text" choice="single-radio" showInline="true" required="true"
                 requiredMessage="请选择岗位领域">
{field_choices}
        </Choices>
      </View>
      <View className="card">
        <Header value="② 岗位等级（规则见标注规程第三节）"/>
        <Choices name="level" toName="jd_text" choice="single-radio" showInline="true" required="true"
                 requiredMessage="请选择岗位等级">
{level_choices}
        </Choices>
      </View>
      <View className="card">
        <Header value="③ 必需技能：每个技能单独一条按回车；也可以一次输入多个，用顿号「、」隔开（不要用斜杠）"/>
        <TextArea name="skills_required" toName="jd_text" rows="1" editable="true"
                  placeholder="例如：Python，或 Java、Go、Python（按回车）"/>
        <Header value="④ 优先/加分技能：JD 写了「优先、加分、者优先」的；输入方法同上；没有就留空"/>
        <TextArea name="skills_preferred" toName="jd_text" rows="1" editable="true"
                  placeholder="例如：CPA（按回车）"/>
      </View>
      <View className="card">
        <Header value="⑤ 整体把握程度"/>
        <Choices name="annotator_confidence" toName="jd_text" choice="single-radio" showInline="true"
                 required="true" requiredMessage="请选择把握程度">
          <Choice value="high" html="高"/>
          <Choice value="medium" html="中"/>
          <Choice value="low" html="低"/>
        </Choices>
        <Header value="备注（可选：JD 有问题、多个岗位混在一起、拿不准的地方）"/>
        <TextArea name="notes" toName="jd_text" rows="2" maxSubmissions="1"/>
      </View>
    </View>
  </View>
</View>
"""


GUIDE = """# 盲标标注规程（T5 独立测试集 · T6 一致性）

> 由 `scripts/s10_build_annotation_kit.py` 生成。规则与系统保持一致：领域取自 `configs/occupation_fields.yaml`，
> 技能命名取自抽取 prompt 的规则；等级规则取自仓库 `evolution/web_supplement.py` 的年限映射
> （**抽取 prompt 本身没有等级定义**，这正是要用独立测试集检验的地方，见 `artifacts/level_definition.md`）。

---

## 一、最重要的三条

1. **盲标**：只看岗位名称和 JD 原文作答。不要打开模型结果、不要查系统、不要和别人对答案。
   原因：看过模型答案再标，一致率会被抬高（ACL Findings 2025 测得 43.9% → 71.5%），新标注就失去了独立性。
2. **只标 JD 里写了的**：不凭常识补，不替公司「想」它应该要什么技能。
3. **拿不准就如实说**：把握程度选「低」，在备注里写一句为什么。不要为了「像标准答案」去猜。

## 二、岗位领域（31 选 1）

按**这个岗位做什么**（职能）选，不按公司所在行业选。例如：银行里的软件工程师 → 软件开发，不是金融服务。
界面上鼠标悬停在选项上能看到判定说明。主要职责横跨两个领域时，选占篇幅最多的那个。
`other_uncertain` 只在确实无法判断时用。

{field_table}

## 三、岗位等级

按下面的顺序判断，**前一条能判就不看后一条**：

| 顺序 | 看什么 | 判为 |
|---|---|---|
| 1 | 岗位名称或正文写明「实习/实习生」 | 实习 `intern` |
| 2 | 正文写明经验年限下限：应届、经验不限、1–2 年 | 初级 `junior` |
| | 3–4 年（如「3 年以上」「3-5 年」） | 中级 `intermediate` |
| | 5–7 年 | 高级 `senior` |
| | 8 年及以上 | 专家 `expert` |
| 3 | 没写年限，但名称里有明确的资历词：初级 / 中级 / 高级、资深 / 专家、首席 | 对应等级 |
| 4 | 以上都没有 | **T5：选「证据不足」**；T6：选你认为最可能的等级，把握程度选「低」 |

- 年限和名称冲突时，**以年限为准**（如「高级专员，1 年以上经验」→ 初级）
- 「经理」「主管」「专员」「工程师」本身不算资历词，要看年限
- 年限取**下限**：「3-5 年」按 3 年，「1 年以上」按 1 年

## 四、技能

**每个技能单独一条**，输入后按回车。分两栏：必需技能、优先/加分技能（JD 写了「优先、加分、者优先、更佳」的放这里）。

**写什么**：

| 类型 | 写 | 例 |
|---|---|---|
| 专业技能、工具、语言 | ✅ | Python、SAP、Excel、PCB设计、供应链管理 |
| 通用能力 | ✅ 保留「能力」二字 | 沟通能力、学习能力、抗压能力 |
| 明确要求的行业/领域经验 | ✅ | 半导体行业经验、招聘经验 |
| 证书、执照 | ✅ | CPA、PMP、驾照 |
| 学历、专业、工作年限 | ❌ 不算技能 | 本科、计算机专业、3 年经验 |

**怎么写**（和系统的命名规则一致，这样评测时才不会因为写法不同被判错）：

1. **去掉要求语气和程度词**：具备、具有、拥有、熟悉、掌握、精通、熟练，以及强、较强、良好、优秀、突出
   - 「具备较强的学习能力」→ `学习能力`；「熟练使用 Excel」→ `Excel`；「上进心强」→ `进取心`
2. **但不要删掉会改变概念的词**：「强化学习」仍是 `强化学习`；「Python数据分析」不能写成 `Python`
3. **JD 分开列的就分开写，不要合并成上位词**：「熟悉 Java/Go/C++」→ `Java`、`Go`、`C++` 三条，**不要**写成 `编程语言`
4. **JD 只给了上位词的就写上位词**：「熟悉至少一门编程语言」→ `编程语言`
5. 同一个技能只写一次；既在要求里又在加分项里的，放必需技能

## 五、把握程度与备注

- **高**：JD 清楚，三项都有把握
- **中**：有一项需要权衡（如领域横跨两类）
- **低**：JD 信息很少、多个岗位混在一起、或等级只能猜

---

## 六、给建项目的人：Label Studio 设置

> **所有项目都新建。不要改原来的 6 个复核项目的任何设置**——那会让原始标注面临被改动的风险。

| 项目 | 导入的任务文件 | 标注配置 | 关键设置 |
|---|---|---|---|
| **T5-盲标测试集** | `T5_test_set_300_blind.json`（300 条） | `T5_blind_label_config.xml` | 不导入预测；每任务标注数 2、重叠比例 20%（约 60 条双标，用来算盲标之间的 κ） |
| **T6-A臂-gold** | `T6_armA_gold_tasks_with_predictions.json` | `T6_armA_gold_label_config.xml`（原配置） | 带预测导入；每任务标注数 1 |
| **T6-A臂-hard** | `T6_armA_hard_tasks_with_predictions.json` | `T6_armA_hard_label_config.xml`（原配置） | 同上 |
| **T6-B臂-盲标** | `T6_armB_blind.json` | `T6B_blind_label_config.xml` | 不导入预测；每任务标注数 1 |

**T6 分配规则**：每条任务都**不能分给它的第一位标注员**（`T6_iaa_200_index.jsonl` 里的 `first_annotator` 是 Label Studio 用户 ID）。
A、B 两臂的第二位标注员都要先读本规程——两臂唯一的差别应当是「看不看得到模型预测」。

**通用设置**：任务顺序随机；关闭「允许跳过」；在项目的 Instructions 里贴上本规程第一到五节。

## 七、先试标 10 条

每人先在 T5 项目里标 10 条，导出后看 `lead_time` 的中位数（`artifacts/annotation_time.md` 第五节有判断标准）：

- ≤ 3 分钟/条：按 300 条做
- 3–5 分钟/条：降到 200 条
- \\> 5 分钟/条：先回来看规程是不是太细

试标的 10 条照常计入，不用重标。

## 八、导出

标完后从 Label Studio 导出 **JSON**（不是 JSON-MIN），存到 `paper/data/annotation_results/`，文件名带项目名和日期。
这个目录已在 `.gitignore` 里，**导出文件不要提交**（含标注员账号信息）。导出后评测脚本（T17）会读取这里的文件。
"""


def main() -> int:
    os.makedirs(OUT, exist_ok=True)
    for name, flag in (("T5_blind_label_config.xml", True), ("T6B_blind_label_config.xml", False)):
        xml = build_config(flag)
        ET.fromstring(xml)            # 校验 XML 良构
        io.open(os.path.join(OUT, name), "w", encoding="utf-8").write(xml)
    stale = os.path.join(OUT, "T5_T6B_blind_label_config.xml")
    if os.path.exists(stale):
        os.remove(stale)
    fs = fields()
    table = "| 代码 | 名称 | 判定说明 |\n|---|---|---|\n" + "\n".join(
        f"| `{c}` | {n} | {d} |" for c, n, d in fs)
    io.open(os.path.join(OUT, "标注规程.md"), "w", encoding="utf-8").write(GUIDE.replace("{field_table}", table))
    print("领域", len(fs), "| 等级", [lv.value for lv in JobLevel], "| 已写出:", OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
