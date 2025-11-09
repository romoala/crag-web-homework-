# app.py
# 本地运行:  python app.py   → http://127.0.0.1:8080/
# Render:   gunicorn app:flask_app --worker-class geventwebsocket.gunicorn.workers.GeventWebSocketWorker --bind 0.0.0.0:$PORT --timeout 120

import random
from typing import List, Dict, Any

import crag_dp  # 需要: FULL_MASK, T_MIN, counts_from_dice, U_MAP, best_strategy, F0, F1

from flask import Flask
from pywebio.platform.flask import webio_view
from pywebio.output import (
    put_markdown, put_buttons, toast, clear, put_row,
    use_scope, put_table, put_scope, style, put_text
)
from pywebio import start_server

# --------------------- 小工具 ---------------------
def faces_from_mask(mask: int) -> List[int]:
    return [i + 1 for i in range(6) if (mask >> i) & 1]

def apply_best_keep_and_reroll(dice: List[int], keep_faces: List[int]) -> List[int]:
    """按 keep_faces 从 dice 中尽量匹配保留，其余重掷一次"""
    need = {}
    for v in keep_faces:
        need[v] = need.get(v, 0) + 1
    kept, reroll_cnt = [], 0
    for val in dice:
        if need.get(val, 0) > 0:
            kept.append(val)
            need[val] -= 1
        else:
            reroll_cnt += 1
    return kept + [random.randint(1, 6) for _ in range(reroll_cnt)]

# --------------------- 右侧计分板（one..six + sum） ---------------------
HEADERS = ["one", "two", "three", "four", "five", "six"]

def render_scoreboard(scores: list):
    """纵向两列表：category | score。scores 长度6，对应 one..six。"""
    with use_scope("right_scoreboard", clear=True):
        labels = ["one", "two", "three", "four", "five", "six", "sum"]
        total = sum(v for v in scores if v is not None)

        rows = [["category", "score"]]
        for i, lab in enumerate(labels):
            if lab == "sum":
                val_str = f"{total:.6g}"
            else:
                v = scores[i]
                val_str = "" if v is None else f"{v:.6g}"
            rows.append([lab, val_str])

        put_table(rows)


# --------------------- 左侧交互区 ---------------------
def ui():
    clear()
    put_markdown("# 🎲 Crag ")

    # 会话状态
    state: Dict[str, Any] = {
        "t": crag_dp.T_MIN,
        "S": crag_dp.FULL_MASK,
        "scores": [None] * 6,    # 右侧 one..six 的分数
        "last_roll_ctx": None,   # {"dice":[], "keep_faces":[], "n_vec":tuple}
        "game_over": False,
    }

    # 左右布局占位
    put_row([put_scope("left_controls"), put_scope("right_scoreboard")], size="58% 42%")
    render_scoreboard(state["scores"])

    # -------- 左侧总体渲染 --------
    def render_left_controls():
        with use_scope("left_controls", clear=True):
            used_cnt = 6 - len(faces_from_mask(state["S"]))
            put_markdown(
                f"- Round: `{state['t']}` · Available category：`{len(faces_from_mask(state['S']))}` · Used category：`{used_cnt}`"
            )

            # 顶部按钮：若游戏结束，则只显示重置
            if not state["game_over"]:
                put_row([
                    put_buttons([{"label": "🎲 Round start", "value": "roll"}], onclick=lambda v: start_round()),
                    put_buttons([{"label": "🔄 start a new game", "value": "reset"}], onclick=lambda v: reset_all()),
                ])
            else:
                put_row([
                    put_buttons([{"label": "🔄 start a new game", "value": "reset"}], onclick=lambda v: reset_all()),
                ])

            # 本轮展示区 + 选择区
            put_scope("left_round")
            put_scope("choose_k_area")

    # -------- 路径 A：展示所有 k 的 F0（删掉 U 列，标黄最大 F0） --------
    def show_path_A_options(n_vec):
        with use_scope("choose_k_area", clear=True):
            S_mask = state["S"]; t = state["t"]
            data_rows = []  # (k, score_now, total_val)
            for k in faces_from_mask(S_mask):
                next_S = S_mask & ~(1 << (k - 1))
                score_now = k * n_vec[k - 1]
                U_next = crag_dp.U_MAP.get((t + 1, next_S), 0.0)
                total_val = score_now + U_next
                data_rows.append((k, score_now, total_val))

            max_F0 = max(v[2] for v in data_rows)
            table_rows = []
            for k, score_now, total_val in data_rows:
                if abs(total_val - max_F0) < 1e-9:
                    hl = "background:#fff3cd;"
                    row = [
                        style(put_text(str(k)), hl),
                        style(put_text(str(score_now)), hl),
                        style(put_text(f"{total_val:.6g}"), hl + " font-weight:bold;"),
                    ]
                else:
                    row = [str(k), str(score_now), f"{total_val:.6g}"]
                table_rows.append(row)

            put_table([["k", "value", "F0 "]] + table_rows)

            btns = [{"label": f"k={k}", "value": k} for k, score_now, _ in data_rows]
            put_row([put_buttons(btns, onclick=lambda k: commit_choice(k, n_vec, "A"))])

    # -------- 路径 B：按最优保留重掷一次，展示所有 k 的 F0（删掉 U 列，标黄最大 F0） --------
    def show_path_B_options():
        with use_scope("choose_k_area", clear=True):
            ctx = state["last_roll_ctx"]
            if not ctx:
                toast("请先开始本轮首掷", color="warn"); return
            new_dice = apply_best_keep_and_reroll(ctx["dice"], ctx["keep_faces"])
            n2 = crag_dp.counts_from_dice(tuple(sorted(new_dice)))
            S_mask = state["S"]; t = state["t"]
            f1_expect = crag_dp.F1(t, S_mask, ctx["n_vec"])  # 重掷前的 F1 期望

            # 构表（同 A）
            data_rows = []
            for k in faces_from_mask(S_mask):
                next_S = S_mask & ~(1 << (k - 1))
                score_now = k * n2[k - 1]
                U_next = crag_dp.U_MAP.get((t + 1, next_S), 0.0)
                total_val = score_now + U_next
                data_rows.append((k, score_now, total_val))

            max_F0 = max(v[2] for v in data_rows)
            table_rows = []
            for k, score_now, total_val in data_rows:
                if abs(total_val - max_F0) < 1e-9:
                    hl = "background:#fff3cd;"
                    row = [
                        style(put_text(str(k)), hl),
                        style(put_text(str(score_now)), hl),
                        style(put_text(f"{total_val:.6g}"), hl + " font-weight:bold;"),
                    ]
                else:
                    row = [str(k), str(score_now), f"{total_val:.6g}"]
                table_rows.append(row)

            put_markdown(f"New dices: `{new_dice}`")
            put_table([["k", "k score", "F0"]] + table_rows)

            btns = [{"label": f"k={k}", "value": k} for k, score_now, _ in data_rows]
            put_row([put_buttons(btns, onclick=lambda k: commit_choice(k, n2, "B"))])

    # -------- 开始本轮（首掷） --------
    def start_round():
        with use_scope("left_round", clear=True):
            if state["game_over"]:
                toast("本局已结束，请重置开始新的一局。", color="warn"); return

            S_mask = state["S"]; t = state["t"]
            dice = [random.randint(1, 6) for _ in range(3)]
            res = crag_dp.best_strategy(dice, S_mask=S_mask, t=t)
            keep_faces = list(res.get("keep_faces", []))
            n_vec = crag_dp.counts_from_dice(tuple(sorted(dice)))
            state["last_roll_ctx"] = {"dice": dice, "keep_faces": keep_faces, "n_vec": n_vec}

            put_markdown(
                f"**current dices**：`{dice}` · best keep：`{keep_faces if keep_faces else '[]'}` · "
                f"F0=`{res['F0']:.6g}` · F1=`{res['F1']:.6g}`"
            )
            put_row([
                put_buttons([{"label": "directly score", "value": "A"}], onclick=lambda v: show_path_A_options(n_vec)),
                put_buttons([{"label": f"retain {keep_faces} and re-roll", "value": "B"}], onclick=lambda v: show_path_B_options()),
            ])

    # -------- 选择 k，写入分数 / 推进一轮 / 结束判断 --------
    def commit_choice(k: int, n_vec, path_tag: str):
        score_now = k * n_vec[k - 1]
        state["scores"][k - 1] = float(score_now)   # 横向记分板写入
        state["S"] = state["S"] & ~(1 << (k - 1))
        state["t"] = state["t"] + 1

        # 是否结束（六个类别都用完）
        if state["S"] == 0:
            state["game_over"] = True
            total = sum(v for v in state["scores"] if v is not None)
            toast(f"You get {total:.6g} this time!", color="success")

        # 刷新右侧 + 清空本轮区域
        render_scoreboard(state["scores"])
        with use_scope("left_round", clear=True): pass
        with use_scope("choose_k_area", clear=True): pass
        # 重新渲染左侧（会根据 game_over 隐藏“Round start”）
        render_left_controls()

    # -------- 重置 --------
    def reset_all():
        state["t"] = crag_dp.T_MIN
        state["S"] = crag_dp.FULL_MASK
        state["scores"] = [None] * 6
        state["last_roll_ctx"] = None
        state["game_over"] = False
        render_scoreboard(state["scores"])
        render_left_controls()
        toast("Reset", color="success")

    # 首次渲染左侧
    render_left_controls()

# -------- Flask（Render 用） --------
flask_app = Flask(__name__)
flask_app.add_url_rule("/", "index", webio_view(ui), methods=["GET", "POST", "OPTIONS"])

# -------- 本地调试入口 --------
if __name__ == "__main__":
    start_server(ui, host="0.0.0.0", port=8080, debug=True)
