"""新兴岗位发现的新颖度评估（信号一：与"既有领域典型画像"的覆盖度）。

设计要点：仅靠语料内部的 Jaccard 会产生"对称陷阱"——无论是移除既有岗位还是
新兴岗位，另一方都会被误判为新颖。因此引入**频次先验**：一个已发布领域的"典型
画像"由该领域*出现频次达到一定占比*的必需技能构成（多数派技能）；一个新兴主题
之所以"新"，是其技能画像很少被任何既有领域的典型画像所覆盖。

新颖度在**主题（簇）**级别计算：先按技能/标题相似度把语料聚成主题，再衡量
该主题的必需技能并集被"领域典型画像并集"覆盖的比例。实现均为纯函数，不含 I/O。
"""

from __future__ import annotations

import math
from collections import Counter

from artifex.discovery.schema import JobListing


def build_field_profiles(
    listings: tuple[JobListing, ...],
) -> dict[str, Counter[str]]:
    """按领域聚合必需技能，返回 领域 -> 技能计数。"""
    counter_by_field: dict[str, Counter[str]] = {}
    for listing in listings:
        counter_by_field.setdefault(listing.field, Counter()).update(
            listing.required_skill_ids()
        )
    return counter_by_field


def _signature_min_count(field_size: int, signature_share: float) -> int:
    """技能入领域画像的最小出现次数：占比门槛 + 下限 2。

    下限是"语料内部"的保守下界，防止出现 1 次（单岗位独有）的技能被视为领域
    典型；但它随领域规模的权衡如下：

    - 固定下限 4 在小语料（如 50 条真实 JD 里软件开发仅 15 条）下过严：
      常规技术栈（Java 出现 4-6 次、Spring/MyBatis 1 次）因不达标不进画像，
      导致常规岗位被误判为新颖；
    - 下限 2 让开发语言这类跨岗位稳定出现的技能能入画像，显著压低误报；
      仍不足以把"2-3 条成员的新兴主题"的核心技能整体吸入（其核心组合以
      低频新技能为主，与画像仍不重叠）。
    """
    return max(2, math.ceil(signature_share * field_size))


def build_field_signatures(
    listings: tuple[JobListing, ...],
    *,
    signature_share: float,
) -> frozenset[str]:
    """每领域的典型技能 = 出现频次占比 >= signature_share 的必需技能，取并集。"""
    counter_by_field = build_field_profiles(listings)
    size_by_field: Counter[str] = Counter()
    for listing in listings:
        size_by_field[listing.field] += 1

    signatures: set[str] = set()
    for field, counter in counter_by_field.items():
        field_size = size_by_field[field]
        if field_size <= 0:
            continue
        min_count = _signature_min_count(field_size, signature_share)
        signatures.update(skill for skill, count in counter.items() if count >= min_count)
    return frozenset(signatures)


def _pair_prior_min_count(field_size: int) -> int:
    """技能视为"领域内已确立组合成员"的最小出现次数。

    对级先验（``signature_map`` 判定"领域内常规组合"）的价值是覆盖共现密度在小
    语料下的抽样噪声；但它若复用手门槛的覆盖画像（``_signature_min_count``），
    会在小语料里把"2-3 条成员的新兴主题自身的高频技能"也吸成"领域典型"，从而把
    真新兴的新组合误判为已确立，pair novelty 归零、被 ``min_pair_novelty`` 误杀。

    因此这里的门槛必须比覆盖画像更高，且**以领域规模的约 30%、下限 3 计**——只把
    真正占主流的领域常备技能视为可确立组合的成员。边缘频次（如仅 2 条出现、恰好在
    小语料里摸到覆盖下限）的新兴技能不在其列，从而保住新兴组合的组合新颖度。
    """
    return max(3, math.ceil(0.3 * field_size))


def build_field_signature_map(
    listings: tuple[JobListing, ...],
    *,
    signature_share: float,
) -> dict[str, frozenset[str]]:
    """技能 -> 其被纳入典型画像的领域集合。

    用于"领域画像对"先验：若技能对的双方同属某一领域的典型画像，则该组合是
    该领域内的**常规组合**（如"REST+微服务"之于软件开发），无需依赖共现密度
    即可视为已确立；跨领域对才需要外部共现证据。

    注意：这里"典型画像"用**比覆盖画像更严的门槛**
    （:func:`_pair_prior_min_count`）——只把真正占多数的领域常备技能算作"可确立
    组合的成员"。若与覆盖画像共用宽松门槛，小语料下 2-3 出现的新兴技能会被吸收，
    把真新颖组合误判为领域常规，压低组合新颖度。
    """
    counter_by_field = build_field_profiles(listings)
    size_by_field: Counter[str] = Counter()
    for listing in listings:
        size_by_field[listing.field] += 1

    skill_fields: dict[str, set[str]] = {}
    for field, counter in counter_by_field.items():
        field_size = size_by_field[field]
        if field_size <= 0:
            continue
        min_count = _pair_prior_min_count(field_size)
        for skill, count in counter.items():
            if count >= min_count:
                skill_fields.setdefault(skill, set()).add(field)
    return {skill: frozenset(fields) for skill, fields in skill_fields.items()}


def cluster_required_skills(
    members: tuple[JobListing, ...],
) -> frozenset[str]:
    """主题成员必需技能的并集（去重）。"""
    union: set[str] = set()
    for member in members:
        union.update(member.required_skill_ids())
    return frozenset(union)


def cluster_novelty(
    required_skills: frozenset[str],
    signatures: frozenset[str],
) -> float:
    """主题新颖度 = 1 - 必需技能被领域典型画像覆盖的比例。

    两种"缺证据"情形都返回 0.0（缺证据 != 新颖）：
    - 主题无必需技能：不构成可比的技能画像；
    - 领域画像为空（冷启动小语料）：没有参照系，任何覆盖比较都无意义，
      此时若返回 1.0 会让全部主题被判新颖（系统性误报）。
    """
    if not required_skills or not signatures:
        return 0.0
    covered = len(required_skills & signatures) / len(required_skills)
    return 1.0 - covered


def screen_novel_clusters(
    clusters: tuple[tuple[JobListing, ...], ...],
    signatures: frozenset[str],
    *,
    novelty_threshold: float,
    min_cluster_members: int,
) -> tuple[tuple[JobListing, ...], ...]:
    """按新颖度阈值与最小成员数筛出新兴主题。"""
    kept: list[tuple[JobListing, ...]] = []
    for cluster in clusters:
        if len(cluster) < min_cluster_members:
            continue
        novelty = cluster_novelty(cluster_required_skills(cluster), signatures)
        if novelty >= novelty_threshold:
            kept.append(cluster)
    return tuple(kept)


def build_pairwise_cooccurrence(
    listings: tuple[JobListing, ...],
) -> dict[frozenset[str], int]:
    """统计整个语料中"必需技能对"的共现次数（按单条岗位逐条累加）。

    组合新颖（协同信号）的数据基础：某个技能组合（技能对）在语料中出现的次数越少，
    越说明该组合是"新组合"。对应评估报告中的 M-组合新颖方向，归因于 OECD/JSA 技能
    关系网络、SkiLLens(EACL 2026) 实体系、Pimentel et al.(2014) 组合新颖。此处为可
    离线复现的确定性实现。

    **口径说明（务必与 :func:`cluster_pair_novelty` 配套理解）**：按**单条岗位**逐条
    累加——一个技能对只要在 ≥ ``established_threshold`` 条**岗位**中共现即视为"已确立"。
    这与评测脚本 ``m_pair_novelty`` 的"按主题去重"口径**不同**：生产端聚类会把相似岗位
    并入同一大主题，若按主题去重，一个大主题内的常见技能对会被误判为"新"，因此本实现
    采用按岗位条数的更稳健口径；代价是"同一新兴主题内多条高度相似岗位共享的新组合"
    更可能被更快视为已确立（更保守、漏检多一点，但几乎不误报），属有意的权衡而非缺陷。
    """
    cooccurrence: dict[frozenset[str], int] = {}
    for listing in listings:
        skills = sorted(listing.required_skill_ids())
        for i in range(len(skills)):
            for j in range(i + 1, len(skills)):
                pair = frozenset((skills[i], skills[j]))
                cooccurrence[pair] = cooccurrence.get(pair, 0) + 1
    return cooccurrence


def _member_pairs(member: JobListing) -> set[frozenset[str]]:
    """单条岗位内部真实共现的技能对（组合新颖判定的证据单元）。"""
    skills = sorted(member.required_skill_ids())
    return {
        frozenset((skills[i], skills[j]))
        for i in range(len(skills))
        for j in range(i + 1, len(skills))
    }


def cluster_pair_novelty(
    members: tuple[JobListing, ...],
    cooccurrence: dict[frozenset[str], int],
    *,
    established_threshold: int = 2,
    signature_map: dict[str, frozenset[str]] | None = None,
) -> float:
    """主题组合新颖度 = 核心技能对中，未被"确立"的比例。

    四个关键口径（与旧实现的差异均为修复误报/漏报的根因）：

    1. **对级多数派**：判定单元是"被超过半数成员**真实共现**的技能对"。旧实现
       先取成员技能并集再全组合，会把"成员 X 的技能 a"与"成员 Y 的技能 c"这类
       从未在任何单条岗位内共现的**虚构对**计入——簇越大越异质，虚构对越多，
       pair_novelty 越趋近 1，直接制造误报。对级多数派天然排除虚构对。
    2. **leave-one-out 外部证据**：一个对是否"已确立"看它在**本主题之外**的语料
       共现条数（全语料共现减去本主题成员自身的贡献）。旧实现不做排除，2-3 条
       成员的新兴主题其核心新组合自身就贡献 2-3 次共现，直接撞上
       ``established_threshold=2`` 被判"已确立"——真新兴被内部共现自抵消而漏检。
    3. **领域画像对先验**：若对的双方技能同属某一领域的典型画像
       （``signature_map`` 提供归属），则该组合是该领域内的常规组合，直接视为已
       确立——不依赖语料中共现密度的抽样运气。跨领域对才需要外部共现证据，
       这正是"跨领域新组合"型新兴的判别特征。
    4. 无多数派共现对（技能组合无共识）返回 0.0：组合证据不足不报。

    ``established_threshold`` 越高越保守（更少主题被判新）。
    """
    if established_threshold < 1:
        raise ValueError("established_threshold 必须 >= 1")
    size = len(members)
    if size == 0:
        return 0.0
    pair_support: Counter[frozenset[str]] = Counter()
    for member in members:
        pair_support.update(_member_pairs(member))
    majority = size // 2 + 1
    core_pairs = {pair for pair, support in pair_support.items() if support >= majority}
    if not core_pairs:
        return 0.0

    def _is_established(pair: frozenset[str]) -> bool:
        # 领域画像对：双方同属某一领域画像 -> 领域内常规组合
        if signature_map is not None:
            a, b = tuple(pair)
            fields_a = signature_map.get(a, frozenset())
            fields_b = signature_map.get(b, frozenset())
            if fields_a & fields_b:
                return True
        outside = cooccurrence.get(pair, 0) - pair_support[pair]
        return outside >= established_threshold

    novel = sum(1 for pair in core_pairs if not _is_established(pair))
    return novel / len(core_pairs)


def combined_novelty(
    coverage_novelty: float,
    pair_novelty: float,
    *,
    weight: float,
) -> float:
    """融合覆盖先验新颖度与组合新颖度（互补信号取强）。

    两类新兴的判别信号天然互补：**跨领域新组合**型（技能全常见）只有组合信号，
    **新技能**型主要靠覆盖信号。线性加权会让弱信号稀释强信号（如 coverage=0 的
    combo 型新兴在线性融合下最多 0.5×pair，被阈值卡死而系统性漏检），因此取
    ``max``：任一信号足够强即判新兴。

    - coverage_novelty：与领域典型画像的覆盖差异；
    - pair_novelty：核心技能组合的相对新颖（领域画像对 + leave-one-out 口径）；
    - weight：兼容保留；<=0 时只用 coverage，>=1 时只用 pair，否则取 max。
    """
    if weight <= 0:
        return coverage_novelty
    if weight >= 1:
        return pair_novelty
    return max(coverage_novelty, pair_novelty)


__all__ = [
    "build_field_profiles",
    "build_field_signature_map",
    "build_field_signatures",
    "build_pairwise_cooccurrence",
    "cluster_novelty",
    "cluster_pair_novelty",
    "cluster_required_skills",
    "combined_novelty",
    "screen_novel_clusters",
]