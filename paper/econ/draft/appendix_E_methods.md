# 附录 E　估计量与方差

> 对应 `scripts/elib.py`、`mecorr.py`、`e24`–`e27`。记号：广告 $i = 1, \dots, n$；$y_i$ 是对数月薪；尺子 $m$ 下的回归变量是 $z_i^m$（常数、等级哑变量、可选的技能类别、城市和行业固定效应）。固定效应的列对每把尺子都相同。

## E.1 每把尺子的回归

$$\hat\beta^m = \Big(\sum_i z_i^m z_i^{m\prime}\Big)^{-1} \sum_i z_i^m y_i , \qquad \hat e_i^m = y_i - z_i^{m\prime}\hat\beta^m .$$

每条广告对系数的影响是

$$\hat\psi_i^m = \Big(\sum_j z_j^m z_j^{m\prime}\Big)^{-1} z_i^m \hat e_i^m ,$$

稳健方差是 $\widehat{V}(\hat\beta^m) = \frac{n}{n-k}\sum_i \hat\psi_i^m \hat\psi_i^{m\prime}$，$k$ 是回归变量的个数。

$\hat\beta^m$ 估计的是「用尺子 $m$ 读出的变量做线性投影」的系数。这个量对每把尺子都有定义，不需要假设哪把尺子是对的。

## E.2 两把尺子的配对差

两把尺子 $a$、$b$ 读的是同一批广告，$y_i$ 相同。系数之差 $\hat\Delta = \hat\beta^b - \hat\beta^a$ 的影响函数是两者之差，所以

$$\widehat{V}(\hat\Delta) = \frac{n}{n-k}\sum_i \big(\hat\psi_i^b - \hat\psi_i^a\big)\big(\hat\psi_i^b - \hat\psi_i^a\big)^{\prime} .$$

- 这等价于把两个回归当作一个方程组、按广告聚类的三明治方差。两个估计高度正相关，所以差值的方差远小于两个方差之和。
- 几个系数的联合检验用 $W = \hat\Delta_S^{\prime}\,\widehat{V}_S^{-1}\hat\Delta_S$，服从自由度为 $|S|$ 的卡方分布。
- **按企业聚类**（E26）：把 $\hat\psi_i^b - \hat\psi_i^a$ 先在企业 $g$ 内求和得到 $D_g$，方差是 $\frac{G}{G-1}\cdot\frac{n-1}{n-k}\sum_g D_g D_g^{\prime}$。
- **配对自助法**（E27）：按广告有放回重抽，每次把两个回归都重估，取差值的百分位区间。两种区间的标准误相差不到 4%。

## E.3 加权（盲标样本）

盲标样本按行业分层抽取，广告 $i$ 的入样概率是 $\pi_i$。行业层 $h$ 内抽中 $n_h$ 条、其中 $r_h$ 条给出有效等级，权重取

$$w_i = \frac{1}{\pi_i \cdot r_h / n_h} ,$$

也就是把选「证据不足」的当作层内随机的无应答。回归和影响函数都带权重：$\hat\beta = (\sum_i w_i z_i z_i^{\prime})^{-1}\sum_i w_i z_i y_i$，$\hat\psi_i = (\sum_j w_j z_j z_j^{\prime})^{-1} w_i z_i \hat e_i$。

## E.4 按排序换算（ridit）

尺子 $m$ 下第 $k$ 档的占比是 $p_k^m$（$k = 0, 1, 2, 3$ 依次是实习、初级、中级、高级及以上）。第 $k$ 档的 ridit 分数是

$$r_k^m = \sum_{j<k} p_j^m + \tfrac{1}{2}\,p_k^m ,$$

取值在 0 和 1 之间，样本均值恒为 $\tfrac12$。回归

$$y_i = \alpha + \theta^m\, r^m_{k(i)} + \text{固定效应} + \varepsilon_i$$

里的 $\theta^m$ 表示从排序的最低端到最高端，对数月薪相差多少。两把尺子的 $\hat\theta$ 之差仍用 E.2 的配对方差。ridit 分数由样本算出，这一步的抽样误差没有计入；自助法（E25）在每次重抽里重新计算分数。

**为什么它不随分界线变**：设广告有一个潜在的资历排序，工资对排序位置大致是线性的。两把尺子若只是在不同的位置把这个排序切成四段，每一段的 ridit 分数就是这一段的中点位置，$\theta$ 估计的是同一条线的斜率；而「高级及以上相对初级」的溢价是两段中点之间的工资差，段切在哪，它就跟着变。

## E.5 用盲标做设计型校正

记 $R_i$ 表示是否被抽中并给出有效等级，$z_i$ 含人工等级，$\hat z_i$ 含模型等级（或由模型等级预测的人工等级的概率）。估计方程是

$$\sum_i \tilde m_i(\beta) = 0 , \qquad \tilde m_i(\beta) = \hat z_i\,(y_i - \hat z_i^{\prime}\beta) + \frac{R_i}{\pi_i}\Big[ z_i\,(y_i - z_i^{\prime}\beta) - \hat z_i\,(y_i - \hat z_i^{\prime}\beta) \Big] ,$$

解是 $\hat\beta = A^{-1} b$，其中

$$A = \sum_i \Big[\hat z_i \hat z_i^{\prime} + \frac{R_i}{\pi_i}\big(z_i z_i^{\prime} - \hat z_i \hat z_i^{\prime}\big)\Big], \qquad b = \sum_i \Big[\hat z_i y_i + \frac{R_i}{\pi_i}\big(z_i y_i - \hat z_i y_i\big)\Big] ,$$

方差是 $A^{-1}\big(\sum_i \tilde m_i \tilde m_i^{\prime}\big)A^{-\prime}$。

- 因为 $E[R_i/\pi_i] = 1$，无论 $\hat z$ 准不准，$E[\tilde m_i(\beta)] = E[z_i (y_i - z_i^{\prime}\beta)]$：估计指向用人工等级会得到的系数。
- **PPI 式**：$\hat z$ 直接用模型的等级。
- **DSL 式**：$\hat z$ 用 $P(\text{人工等级} \mid \text{模型等级}, \text{原文年限分层})$，在盲标样本上按 $1/\pi$ 加权估计（加平滑，向「只看模型等级」的估计收缩），并做 5 折交叉拟合：盲标样本内的广告用折外的估计。
- 合成数据上的自检（`python mecorr.py`）：两种做法都近似无偏，95% 区间的覆盖率是 0.94–0.95。

## E.6 多重检验与样本量

- **Holm 校正**：三个 p 值从小到大排成 $p_{(1)} \le p_{(2)} \le p_{(3)}$，校正后是 $\max_{j \le i}\min\{1, (3-j+1)\,p_{(j)}\}$。
- **B1 要多少盲标**：配对差的标准误按 $1/\sqrt{n}$ 缩小。双侧 5%、80% 的把握要求 $|d| / \text{se}_n \ge 2.80$，所以 $n = n_0\,(2.80\,\text{se}_0 / |d|)^2$。取 $n_0 = 205$、$\text{se}_0 = 0.081$：$d = 0.125$ 时 $n \approx 680$。

## E.7 十把尺子之间的离散度（E25）

对统计量 $T$（「中级」溢价、「高级及以上」溢价或 ridit 斜率），相对离散度是十把模型尺子的 $T$ 的样本标准差除以人工的 $|T|$。两个统计量的相对离散度之差用配对自助法给区间：每次重抽都重估全部十一个回归。

## E.8 分界线移动的模拟（E36，合成数据）

- 潜在资历 $s_i \sim N(0,1)$；$y_i = 9 + \beta s_i + u_i$，$u_i \sim N(0, 0.35^2)$；$\beta = 0.34$，取值使「基准」切法下高级溢价约等于真实值 0.76（只校准这一个数）。
- 尺子 $m$ 的读数 $r_i^m = s_i + e_i^m$，$e_i^m \sim N(0, 0.5^2)$，两把独立的尺子读数相关约 0.8；蒸馏的后继 $r_i^{4B} = r_i^{DS} + N(0, 0.1^2)$。
- 按真实数据里各尺子的等级占比，在 $r^m$ 的分位点上切成四档，再做同样的回归。
- 结果：基准切法下中级 0.396、高级及以上 0.766；换厂商的切法下 0.328、0.625（真实值分别是 0.311、0.759 和 0.250、0.630）；按排序换算的梯度 1.040 对 1.024。高级及以上的占比从 5% 挪到 35%，高级溢价从 0.913 降到 0.618，梯度一直在 1.008 到 1.084 之间。
- 模拟里的梯度也不是完全不变：档数少、并列多时，ridit 分数只能粗略地代表排序位置。
