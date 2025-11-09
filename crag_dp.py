# crag_dp.py
# 即时DP：用 U_table.csv 提供的 U_t(S) 做“下一轮价值”，在线计算当前轮 F0/F1 与最优保留
# CSV 需要三列：t, S, U_value；S 形如 "{1,2,3,4,5,6}"

from functools import lru_cache
from itertools import product
from typing import Tuple, Dict, List
import pandas as pd, os, re

# -------- 读取 U_t(S) --------
_DEF_PATH = os.path.join(os.path.dirname(__file__), "U_table.csv")

def _s_to_mask(s: str) -> int:
    nums = list(map(int, re.findall(r"\d+", str(s))))
    m = 0
    for k in nums:
        if 1 <= k <= 6:
            m |= (1 << (k - 1))
    return m  # 例如 {1,3,6} -> 0b100101 = 37

_df = pd.read_csv(_DEF_PATH)
_df.columns = [c.strip() for c in _df.columns]  # ['t','S','U_value']

# (t, S_mask) -> U_value
U_MAP: Dict[Tuple[int, int], float] = {}
for _, row in _df.iterrows():
    t = int(row["t"])
    S_mask = _s_to_mask(row["S"])
    U_MAP[(t, S_mask)] = float(row["U_value"])

# 推断起始回合（表里 t 的最小值），以及“完整 S”的 bitmask
T_MIN = int(_df["t"].min())
FULL_MASK = _s_to_mask("{1,2,3,4,5,6}")  # 通常=0b111111=63

# -------- 工具：计数向量 --------
def counts_from_dice(dice: Tuple[int, int, int]) -> Tuple[int, int, int, int, int, int]:
    n = [0] * 6
    for d in dice:
        n[d - 1] += 1
    return tuple(n)

def add_counts(a: Tuple[int, ...], b: Tuple[int, ...]) -> Tuple[int, ...]:
    return tuple(x + y for x, y in zip(a, b))

def enumerate_keeps(n: Tuple[int, ...]):
    # 枚举 \hat{n} ≤ n，且总和≤3
    def dfs(i, cur, left):
        if i == 6:
            yield tuple(cur); return
        max_t = min(n[i], left)
        for t in range(max_t + 1):
            cur[i] = t
            yield from dfs(i + 1, cur, left - t)
        cur[i] = 0
    cur = [0] * 6
    yield from dfs(0, cur, 3)

# -------- Bellman：本轮价值 F_t(S,n,r) --------
@lru_cache(maxsize=None)
def F0(t: int, S_mask: int, n: Tuple[int, ...]) -> float:
    """r=0：不再重掷。直接挑一个 k∈S 记分，并进入下一轮 (t+1, S\{k}) 的起始价值 U_{t+1}(S\{k})."""
    if S_mask == 0:
        return 0.0
    best = float("-inf")
    for k in range(6):                    # k=0..5 对应面值 1..6
        if (S_mask >> k) & 1:
            next_S = S_mask & ~(1 << k)
            U_next = U_MAP.get((t + 1, next_S), 0.0)  # 查 U_{t+1}(S\{k})
            val = (k + 1) * n[k] + U_next
            if val > best:
                best = val
    return best

def F1(t: int, S_mask: int, n: Tuple[int, ...]) -> float:
    """r=1：还能重掷一次。先选保留计数 \hat{n}，对重掷结果取期望，再在 r=0 用 F0."""
    best = float("-inf")
    for keep in enumerate_keeps(n):
        m = 3 - sum(keep)
        if m == 0:
            expv = F0(t, S_mask, keep)
        else:
            total = 0.0
            for out in product(range(1, 7), repeat=m):
                add = [0] * 6
                for v in out:
                    add[v - 1] += 1
                n2 = add_counts(keep, tuple(add))
                total += F0(t, S_mask, n2)
            expv = total / (6 ** m)
        if expv > best:
            best = expv
    return best

# -------- 最优保留（给前端展示策略） --------
def best_strategy(dice: List[int], S_mask: int = FULL_MASK, t: int = T_MIN):
    """
    输入：
      dice    : [a,b,c]
      S_mask  : 当前未使用类别集合（bitmask），默认全未用
      t       : 当前回合索引（与你的 U_table 中的 t 对齐；默认取表里最小的 t）
    返回：
      {"F0":..., "F1":..., "strategy":..., "keep_faces":(...)}
    """
    dice = tuple(sorted(dice))
    n = counts_from_dice(dice)

    f0 = F0(t, S_mask, n)

    # 搜索实现 F1 的最优保留
    best = float("-inf"); best_keep = None
    for keep in enumerate_keeps(n):
        m = 3 - sum(keep)
        if m == 0:
            expv = F0(t, S_mask, keep)
        else:
            total = 0.0
            for out in product(range(1, 7), repeat=m):
                add = [0] * 6
                for v in out:
                    add[v - 1] += 1
                n2 = add_counts(keep, tuple(add))
                total += F0(t, S_mask, n2)
            expv = total / (6 ** m)
        if expv > best:
            best = expv; best_keep = keep

    keep_faces = [i + 1 for i, c in enumerate(best_keep) for _ in range(c)]
    if len(keep_faces) == 0:
        strategy_text = "不保留，三颗全重掷"
    elif len(keep_faces) == 3:
        strategy_text = "全部保留，不再重掷"
    else:
        strategy_text = f"保留 {keep_faces}，其余重掷"

    return {"F0": f0, "F1": best, "strategy": strategy_text, "keep_faces": tuple(keep_faces)}
