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


def cheatsheet(with_insufficient: bool) -> str:
    """左栏 JD 下方的速查。大家基本只看这里就开始标，所以它要能单独用：按右栏的填写顺序排，规则写全、带例子。
    内容与《标注细则》一致，改规则时两边一起改。用 HyperText 是为了能加粗、分条（静态内容，不引用任务数据）。"""
    insufficient = ("JD 几乎没内容、实在判断不了 → <b>证据不足</b>。在两级之间犹豫不算：选一个，把握选「中」或「低」"
                    if with_insufficient else
                    "JD 几乎没内容、实在判断不了 → 也选最可能的一级，把握选「低」")
    # 顺序：每条都要用的规则在前（领域原则、等级、技能），拿不准时才查的领域对照表放最后
    html = f"""
<div class="cs-h">① 领域：按「做什么」选，不按公司所在行业</div>
<ul>
<li>看<b>篇幅最多</b>的主要职责；名称和职责对不上，以职责为准。容易混的几组见最下面</li>
<li>两类都像：选一个，把握选「中」。「其他或无法判断」只用于 JD 只有一两句、多个岗位分不出主次、确实不属于前 30 类</li>
</ul>
<div class="cs-h">② 等级：按顺序，前一条能判就不看后一条</div>
<ol>
<li>在招<b>实习生</b> → 实习（转正前的「实习期」不算）</li>
<li>写了<b>经验年限</b>（范围取下限）：应届 / 不限 / 1–2 年 → 初级｜3–4 年 → 中级｜5–7 年 → 高级｜8 年及以上 → 专家<br>
多个年限看总工作经验，没写总经验取最大的；「X 年以上经验优先」也算</li>
<li>没写年限，名称里有<b>初级 / 中级 / 高级 / 资深 / 专家 / 首席</b> → 对应等级（经理、主管、专员、工程师、总监、负责人不算）</li>
<li>都没有 → <b>按职责判断「这个岗位一般招什么资历的人」</b>
<ul>
<li>带团队、管部门、定策略 → 往高判｜独立负责一整块、不带人 → 中级｜协助、执行具体事务 → 往低判</li>
<li>「负责……」不等于独立负责；名称只作参考；不要一律选同一级</li>
<li>{insufficient}</li>
</ul></li>
</ol>
<ul>
<li>年限和名称冲突，以年限为准；学历、薪资不决定等级；多个岗位按第一个或篇幅最多的判，把握选「低」</li>
</ul>
<div class="cs-h">③④ 技能：复制含技能的短语，<b>不用拆、不用整理格式</b></div>
<ul>
<li><b>全文都看</b>：任职要求、岗位职责、加分项都要看，职责里写到的技能也要标</li>
<li><b>照抄短语</b>：「熟练使用 Excel、PPT」「具备良好的沟通能力和团队合作精神」「程序的编写、测试」「英语或日语口语佳」都直接复制，脚本会拆开、补全、去掉「熟练、良好」这类词</li>
<li><b>只复制技能那一段</b>：句子里夹着学历、专业、年限、出差、笼统的工作内容（如「完成领导交办的工作」），这些不复制</li>
<li><b>举了例子写例子</b>：「了解 ERP 系统（如 SAP、用友）」→ 复制「SAP、用友」；只给了上位词才写上位词：「熟悉一门编程语言」→ 编程语言</li>
<li>写了「优先、加分、者优先、更佳」→ ④ 加分栏；其余 → ③ 必需栏；拿不准放必需</li>
<li>只标 JD 里写了的，不凭常识补；不同技能之间别用空格隔开</li>
</ul>
<div class="cs-h">⑤ 把握程度</div>
<ul>
<li>高：都有把握｜中：有一项要权衡｜低：信息很少、多个岗位，或有一项基本靠猜</li>
<li>按规则选「证据不足」不算没把握；拿不准的地方写一句备注</li>
</ul>
<div class="cs-h">① 领域：容易混的几组</div>
<ul>
<li>自测、写单元测试 → 软件开发｜测试开发、QA → 软件测试｜运维、DevOps、实施、技术支持 → IT 运维</li>
<li>数据分析、BI、数仓 → 数据与分析｜算法、机器学习、NLP、CV 研发 → 人工智能</li>
<li>产品、需求 → 产品管理｜进度、成本、交付 → 项目管理</li>
<li>店铺、商品、平台流量 → 电商运营｜新媒体、短视频、社群、用户 → 内容与用户运营｜投放、品牌、SEO/SEM → 市场与品牌</li>
<li>成交、拓客（含地产、课程销售）→ 销售与商务拓展｜客服、售后咨询 → 客户服务</li>
<li>企业内部财务 → 财务与会计｜金融机构的专业业务 → 金融业务（以拉客户、卖产品为主 → 销售）</li>
<li>行政、文秘、总经理助理 → 行政与综合支持｜总经理、负责人、管培生 → 综合经营管理</li>
<li>设备安装调试维修（含现场服务）→ 生产与制造｜机械电气研发设计 → 机械与电气工程｜芯片、电路、硬件研发 → 硬件与电子</li>
<li>实体产品的质检、品质 → 质量管理｜法务、合同、非金融机构的风控 → 法务与合规</li>
<li>拿不准时，鼠标停在右边的领域选项上，可以看到每一类的判定说明</li>
</ul>
<div class="cs-note">不用任何 AI 工具；不和别人对答案；从 Label All Tasks 进入，不要挑着标</div>
""".strip()
    return "\n".join([
        '      <View className="card ref pane-ref">',
        '        <Header value="速查：照这个标就行（完整规则见《标注细则》）"/>',
        f'        <HyperText name="cheatsheet" value="{escape(html)}" inline="true"/>',
        "      </View>",
    ])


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
                          'hint="只在 JD 几乎没内容、看完全文也判断不了大概资历时选"/>')
    # 左右两栏：左栏上半是岗位名称和 JD 原文（最多占六成高度）、下半是速查，右栏是全部输入项；
    # 三块各自滚动，标注时不用上下来回翻。
    # 只改版式，控件的 name / toName / 取值都不变，已有的标注不受影响。
    return f"""<View>
  <Style>
    .card {{ padding: 12px 16px; margin-bottom: 12px; border: 1px solid #e5e7eb; border-radius: 10px; background: #ffffff; }}
    .rule {{ padding: 8px 12px; margin-bottom: 12px; border-left: 4px solid #2a78d6; background: #f5f9ff; }}
    .htx-text {{ white-space: pre-wrap; }}
    .cols {{ display: flex; flex-wrap: nowrap; gap: 16px; align-items: flex-start; }}
    .col-text {{ flex: 0 0 55%; min-width: 0; height: 78vh; display: flex; flex-direction: column; gap: 12px; }}
    .pane-jd {{ flex: 0 0 auto; max-height: 60%; overflow-y: auto; margin-bottom: 0 !important; }}
    .pane-ref {{ flex: 1 1 0; min-height: 0; overflow-y: auto; margin-bottom: 0 !important; }}
    .col-form {{ flex: 1 1 45%; min-width: 0; max-height: 78vh; overflow-y: auto; padding-right: 4px; }}
    .ref {{ background: #fafafa; }}
    .ref * {{ font-size: 13px !important; line-height: 1.55 !important; }}
    .ref ul, .ref ol {{ margin: 2px 0 6px !important; padding-left: 20px !important; }}
    .ref ul {{ list-style: disc outside !important; }}
    .ref ol {{ list-style: decimal outside !important; }}
    .ref ul ul {{ list-style: circle outside !important; }}
    .ref li {{ display: list-item !important; margin: 2px 0 !important; }}
    .ref b {{ font-weight: 600; }}
    .ref .cs-h {{ font-weight: 600; margin: 10px 0 2px; color: #111827; }}
    .ref .cs-note {{ margin-top: 8px; color: #b45309; }}
  </Style>
  <View className="rule">
    <Header value="盲标：只根据左边的岗位名称和 JD 原文独立作答。看不到、也不要去查任何模型结果。"/>
  </View>
  <View className="cols">
    <View className="col-text">
      <View className="card pane-jd">
        <Header value="岗位名称"/>
        <Text name="title" value="$title"/>
        <Header value="JD 原文"/>
        <Text name="jd_text" value="$jd_text"/>
      </View>
{cheatsheet(with_insufficient)}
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
        <Header value="② 岗位等级（按左下速查 ② 的顺序判）"/>
        <Choices name="level" toName="jd_text" choice="single-radio" showInline="true" required="true"
                 requiredMessage="请选择岗位等级">
{level_choices}
        </Choices>
      </View>
      <View className="card">
        <Header value="③ 必需技能：复制含技能的短语，不用拆、不用整理格式（见左下速查）"/>
        <TextArea name="skills_required" toName="jd_text" rows="1" editable="true"
                  placeholder="例如：程序的编写、测试（按回车）"/>
        <Header value="④ 优先/加分技能：写了「优先、加分、者优先」的；复制方法同上；没有就留空"/>
        <TextArea name="skills_preferred" toName="jd_text" rows="1" editable="true"
                  placeholder="例如：有 CPA 证书者优先（按回车）"/>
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
| 4 | 以上都没有 | **按职责和要求综合判断**（见下）；JD 几乎没内容、实在判断不了：T5 选「证据不足」，T6 选最可能的等级、把握程度选「低」 |

- 年限和名称冲突时，**以年限为准**（如「高级专员，1 年以上经验」→ 初级）
- 「经理」「主管」「专员」「工程师」本身不算资历词，要看年限
- 年限取**下限**：「3-5 年」按 3 年，「1 年以上」按 1 年
- 第 4 条怎么判：按常识想「这个岗位一般招什么资历的人」，主要看职责，名称只作参考
  - 带团队、管理下属、负责整个部门或业务线、制定策略 → 往高判；独立负责一块业务或一个项目、不带人 → 中级；协助、执行具体事务 → 往低判
  - JD 里几乎都写「负责……」，要看负责的是一整块，还是其中的具体事务
  - 不要用固定的默认值（比如看不出就一律选同一级）；在两级之间犹豫时选更可能的那个，把握程度选「中」或「低」
- 「证据不足」只在看完全文也判断不了大概资历时选（JD 只有一两句话，或几乎都是公司介绍）

## 四、技能

**复制含技能的短语，不用拆、不用整理格式。** 分两栏：必需技能、优先/加分技能（写了「优先、加分、者优先、更佳」的放这里；拿不准放必需）。

1. **全文都看**：任职要求、岗位职责、加分项都要看，职责里写到的技能也要标
2. **照抄短语**：「熟练使用 Excel、PPT」「具备良好的沟通能力和团队合作精神」「程序的编写、测试」都直接复制；拆开、补全省略的部分、去掉「熟练、良好、者优先」这类词和年限，都由评测脚本统一处理
3. **只复制技能那一段**：学历、专业、年限、年龄性别、出差倒班、笼统的工作内容（如「完成领导交办的工作」）不算技能，不复制
4. **举了例子写例子**：「了解 ERP 系统（如 SAP、用友）」→ 复制「SAP、用友」；只给了上位词才写上位词：「熟悉一门编程语言」→ 编程语言
5. **只标 JD 里写了的**，不凭常识补

要标的技能包括：工具软件、编程语言、专业技能和知识、通用能力（沟通、学习、抗压、责任心等）、外语、证书执照、明确要求的行业或职能经验。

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
