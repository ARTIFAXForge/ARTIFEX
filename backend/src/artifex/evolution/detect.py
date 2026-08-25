"""技能需求变化的判定算法（确定性、无 I/O、无 LLM）。

核心信号是**两比例 z 检验**（归因于经典统计推断，见
:class:`detect_skill_change`）：对某个技能，比较其在"早期窗口"与"近期窗口"各自
招聘帖中的需求占比 p_early 与 p_recent，用双比例 z 统计量判断相对变化是否显著，
再结合绝对占比阈值区分四种变化：
- **added 新增**   ：早期几乎不出现(<= emergence_share)，近期显著出现且占比达标；
- **removed 删除** ：早期显著出现，近期几乎消失(<= emergence_share)；
- **strengthened 增强** ：两期都出现，近期占比显著高于早期；
- **weakened 减弱** ：两期都出现，近期占比显著低于早期。

方法论出处（详见评测报告）：
- OECD *Assessing and Anticipating Skills for the Green Transition*（2023）用"近五年
  内岗位中某技能需求占比随时间趋于上升=trending、只最近出现=emerging"；
- IMF *Bridging Skill Gaps for the Future* 用"早期稀有/几乎未出现，之后大幅增长"
  定义新技能，与 **Kleinberg(2003) burst** 的"出现率激增"方向一致；
- 两比例 z 检验为经典统计显著性检验（双样本比例差异）。

此处为可离线复现的确定性实现：只用 `statistics`/`math`，无重依赖。
"""

from __future__ import annotations

from math import erfc, sqrt

from artifex.evolution.schema import SkillChange, SkillChangeType, SkillShare


def two_proportion_z(
    count_early: int,
    total_early: int,
    count_recent: int,
    total_recent: int,
) -> float:
    """两比例 z 统计量：p_recent - p_early 在合并比例下的显著性。

    采用 pooled 比例的标准差近似。任一分母为 0 或合并比例为 0/1 时返回 0.0
    （无方差可估 = 不能判定），避免除零。
    """
    if total_early <= 0 or total_recent <= 0:
        return 0.0
    p_early = count_early / total_early
    p_recent = count_recent / total_recent
    pooled = (count_early + count_recent) / (total_early + total_recent)
    if pooled <= 0.0 or pooled >= 1.0:
        return 0.0
    se = sqrt(pooled * (1.0 - pooled) * (1.0 / total_early + 1.0 / total_recent))
    if se <= 0.0:
        return 0.0
    return (p_recent - p_early) / se


def two_sided_p_value(z_score: float) -> float:
    """Return the two-sided normal-approximation p-value for ``z_score``."""
    return erfc(abs(z_score) / sqrt(2.0))


def _classify(
    early_share: SkillShare,
    recent_share: SkillShare,
    *,
    presence_share: float,
    emergence_share: float,
    z_critical: float,
    min_share_change: float,
    require_material_presence: bool,
) -> tuple[SkillChangeType | None, float]:
    """判定单一技能在两窗口间的变化类型与 z 值（确定性）。

    规则：
    - added：早期占比 <= emergence_share，且近期占比 >= presence_share，且 z >= z_critical
      （排除"早期就常见、仅近期偶然没出现"的情况，需近期确实涌现）。
    - removed：早期占比 >= presence_share，且近期占比 <= emergence_share，且 z <= -z_critical。
    - strengthened：早期不属于缺席、近期达到 presence_share，且 z >= z_critical。
    - weakened：早期达到 presence_share、近期未消失，且 z <= -z_critical。
    - 所有类型还必须达到 ``min_share_change`` 的最小绝对占比变化。
    - 否则 None（稳定或统计证据不足）。
    """
    count_early = early_share.posting_count
    total_early = early_share.window_total
    count_recent = recent_share.posting_count
    total_recent = recent_share.window_total

    z = two_proportion_z(count_early, total_early, count_recent, total_recent)

    early_value = early_share.share
    recent_value = recent_share.share
    if abs(recent_value - early_value) < min_share_change:
        return None, z

    early_is_absent = early_value <= emergence_share
    recent_is_absent = recent_value <= emergence_share
    early_is_material = early_value >= presence_share
    recent_is_material = recent_value >= presence_share

    if require_material_presence:
        # A skill is only "added"/"removed" after crossing the material-presence
        # boundary.  Values just above the emergence boundary are still rare and
        # must not become an operational update merely because n is very large.
        if early_is_absent and recent_is_material and z >= z_critical:
            return "added", z
        if early_is_material and recent_is_absent and z <= -z_critical:
            return "removed", z

        # A meaningful rise/fall can start between the emergence and presence
        # boundaries.  Requiring both windows to be >= presence_share misses such
        # threshold-crossing changes (for example 10% -> 30%).
        if not early_is_absent and recent_is_material and z >= z_critical:
            return "strengthened", z
        if early_is_material and not recent_is_absent and z <= -z_critical:
            return "weakened", z
        return None, z

    # Compatibility profile used only by the offline evaluator to reproduce the
    # job-evolution/1.0 baseline exactly.
    if early_is_absent and not recent_is_absent and z >= z_critical:
        return "added", z
    if not early_is_absent and recent_is_absent and z <= -z_critical:
        return "removed", z
    if early_is_material and recent_is_material:
        if z >= z_critical:
            return "strengthened", z
        if z <= -z_critical:
            return "weakened", z
    return None, z


def detect_skill_change(
    early_share: SkillShare,
    recent_share: SkillShare,
    *,
    presence_share: float,
    emergence_share: float,
    z_critical: float,
    min_share_change: float = 0.0,
    require_material_presence: bool = True,
) -> SkillChange:
    """对一个技能执行变化判定，返回结果对象。"""
    change_type, z = _classify(
        early_share,
        recent_share,
        presence_share=presence_share,
        emergence_share=emergence_share,
        z_critical=z_critical,
        min_share_change=min_share_change,
        require_material_presence=require_material_presence,
    )
    note = _note_for(change_type, early_share, recent_share, z)
    return SkillChange(
        skill_id=recent_share.skill_id,
        name=recent_share.name,
        change_type=change_type,
        early_share=round(early_share.share, 4),
        recent_share=round(recent_share.share, 4),
        z_score=round(z, 4),
        early_count=early_share.posting_count,
        recent_count=recent_share.posting_count,
        note=note,
    )


def _note_for(
    change_type: SkillChangeType | None,
    early_share: SkillShare,
    recent_share: SkillShare,
    z: float,
) -> str:
    if change_type is None:
        return "需求占比相对稳定，未检测到显著变化。"
    names = {
        "added": "新增技能：早期需求占比 {early:.0%}，近期上升至 {recent:.0%}（z={z:.2f}）。",
        "removed": "删除技能：早期需求占比 {early:.0%}，近期降至 {recent:.0%}（z={z:.2f}）。",
        "strengthened": "强化技能：近期需求占比 {recent:.0%}，较早期 {early:.0%} 显著上升（z={z:.2f}）。",
        "weakened": "弱化技能：近期需求占比 {recent:.0%}，较早期 {early:.0%} 显著下降（z={z:.2f}）。",
    }
    return names[change_type].format(
        early=early_share.share,
        recent=recent_share.share,
        z=z,
    )


__all__ = [
    "detect_skill_change",
    "two_sided_p_value",
    "two_proportion_z",
]
