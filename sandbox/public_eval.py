"""公开数据评测：JDDC 意图路由 + 七日无理由退货暂行办法条文检索。

用法：
    python -m sandbox.public_eval           # 生成 reports/public_eval_report.{json,md}
    python -m sandbox.public_eval --print   # 只打印摘要
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .intent_router import evaluate_intents
from .public_data import (JDDC_INTENT_PATH, JDDC_INTENT_SHA256, REGULATION_PATH,
                          load_jddc_intent, load_regulation, sha256_file)
from .retriever import Retriever

# 条文检索评测：问题为手写，法条为公开原文；gold 为条文号。
CLAUSE_QUERIES: list[tuple[str, str]] = [
    ("七天无理由退货从哪天开始算？", "第十条"),
    ("哪些商品不适用七日无理由退货？", "第六条"),
    ("定制的商品能七天无理由退货吗？", "第六条"),
    ("商品完好是怎么界定的？", "第八条"),
    ("拆开包装验货会影响商品完好么？", "第八条"),
    ("退回商品后多久退款？", "第十三条"),
    ("退款按什么方式退？", "第十四条"),
    ("退货运费谁承担？", "第十八条"),
    ("退货时赠品要一起退回吗？", "第十二条"),
    ("用优惠券支付的，退货后怎么退？", "第十五条"),
    ("信用卡支付的手续费退款时退吗？", "第十六条"),
    ("商家收到退货要求后超过十五日不办理怎么办？", "第三十一条"),
    ("激活后价值贬损较大的商品可以不适用无理由退货吗？", "第七条"),
    ("临近保质期或瑕疵商品能排除七天无理由吗？", "第七条"),
    ("满减优惠部分退货怎么结算？", "第十七条"),
    ("退货时商家要提供退货地址吗？", "第十一条"),
    ("退货的价款按什么算？", "第十七条"),
    ("买了衣服洗过还能无理由退吗？", "第九条"),
]
OUT_OF_SCOPE_QUERIES = [
    "帮我写一篇高考作文，题目自拟",
    "今天上海天气怎么样",
    "Python 怎么读取 Excel 文件",
    "如何申请出国签证",
    "推荐一部好看的电影",
]
REFUSAL_THRESHOLD = 1.5


def eval_clauses() -> dict:
    reg = load_regulation(REGULATION_PATH)
    docs = [{"id": a["id"], "title": a["label"], "text": a["text"]} for a in reg["articles"]]
    r = Retriever(docs)

    hit1 = hit3 = mrr = 0.0
    per_q = []
    for q, gold in CLAUSE_QUERIES:
        hits = r.search(q, 5)
        labels = [h["title"] for h in hits]
        rank = labels.index(gold) + 1 if gold in labels else None
        hit1 += rank == 1
        hit3 += bool(rank and rank <= 3)
        mrr += 0 if rank is None else 1 / rank
        per_q.append({"query": q, "gold": gold, "rank": rank, "top3": labels[:3],
                      "top_score": round(hits[0]["score"], 2)})

    refused = 0
    oos_detail = []
    for q in OUT_OF_SCOPE_QUERIES:
        top = r.search(q, 1)[0]
        ok = top["score"] < REFUSAL_THRESHOLD
        refused += ok
        oos_detail.append({"query": q, "top_score": round(top["score"], 2), "refused": ok})

    false_refusals = sum(1 for x in per_q if x["top_score"] < REFUSAL_THRESHOLD)
    n = len(CLAUSE_QUERIES)
    return {
        "regulation": reg["title"],
        "source_url": reg["source_url"],
        "article_count": len(reg["articles"]),
        "queries": n,
        "hit@1": round(hit1 / n, 3),
        "hit@3": round(hit3 / n, 3),
        "mrr": round(mrr / n, 3),
        "threshold": REFUSAL_THRESHOLD,
        "out_of_scope_refused": f"{int(refused)}/{len(OUT_OF_SCOPE_QUERIES)}",
        "false_refusals_in_domain": f"{false_refusals}/{n}",
        "misses": [x for x in per_q if x["rank"] is None or x["rank"] > 1],
        "out_of_scope": oos_detail,
    }


def render_markdown(intent: dict, clauses: dict) -> str:
    L = []
    L.append("# 公开数据评测报告\n")
    L.append("> 本报告分两部分：意图路由用 JDDC-Intent-v1 公开基准（第三方数据）；条文检索用《网络购买商品七日无理由退货暂行办法》公开原文。")
    L.append("> 两者都不是真实客户数据；条文检索的问题为自拟，只有法条原文是公开真实文本。\n")
    L.append("## 1. 意图路由（JDDC-Intent-v1）\n")
    L.append("- 数据：214 条来自京东客服语料（JDDC）的真实用户查询，9 个领域 / 17 个子意图；MIT 许可；标注方式为 AI 辅助标注 + 复核，非人工标注。")
    L.append(f"- 文件校验：sha256 `{JDDC_INTENT_SHA256}`")
    L.append("- 方法：规则基线（关键词 + 句式），非 LLM、非训练模型。")
    L.append("- ⚠️ **调参泄漏**：这些规则是在这 214 条上对照错例迭代出来的，没有留出独立验证集或 held-out；92.1% 应视为这份数据上的上限，不是泛化成绩。\n")
    L.append("| 指标 | 规则基线 | 多数类基线 |")
    L.append("| --- | --- | --- |")
    L.append(f"| 领域准确率 | {intent['primary_accuracy']:.1%} | {intent['majority_domain_baseline']['accuracy']:.1%}（全猜 {intent['majority_domain_baseline']['label']}） |")
    L.append(f"| 领域 Macro-F1 | {intent['primary_macro_f1']:.3f} | — |")
    L.append(f"| 领域+动作联合准确率 | {intent['joint_accuracy']:.1%}（{intent['n'] - intent['error_count']}/{intent['n']}） | {intent['majority_joint_baseline']['accuracy']:.1%}（全猜 {intent['majority_joint_baseline']['label']}） |")
    L.append(f"| 动作准确率 | {intent['action_accuracy']:.1%} | — |\n")
    L.append("分领域：\n")
    L.append("| 领域 | 条数 | 领域准确率 | 联合准确率 |")
    L.append("| --- | --- | --- | --- |")
    for d, v in intent["per_domain"].items():
        L.append(f"| {d} | {v['n']} | {v['primary_accuracy']:.1%} | {v['joint_ok']}/{v['n']} |")
    L.append("")
    L.append(f"错误样例（全部 {intent['error_count']} 条）：\n")
    for e in intent["errors"][:15]:
        L.append(f"- gold `{e['gold']}` → pred `{e['pred']}`：{e['query'][:60]}")
    L.append("")
    L.append("## 2. 条文检索（七日无理由退货暂行办法）\n")
    L.append(f"- 语料：{clauses['regulation']}，共 {clauses['article_count']} 条，来源 {clauses['source_url']}")
    L.append(f"- 评测：{clauses['queries']} 条自拟问题（gold 为条文号）+ {len(clauses['out_of_scope'])} 条超范围问题；BM25 + jieba；拒答阈值 {clauses['threshold']}。\n")
    L.append("| 指标 | 结果 |")
    L.append("| --- | --- |")
    L.append(f"| Hit@1 | {clauses['hit@1']:.1%} |")
    L.append(f"| Hit@3 | {clauses['hit@3']:.1%} |")
    L.append(f"| MRR | {clauses['mrr']:.3f} |")
    L.append(f"| 超范围拒答 | {clauses['out_of_scope_refused']} |")
    L.append(f"| 域内误拒 | {clauses['false_refusals_in_domain']} |\n")
    L.append("未命中 Top-1 的问题：\n")
    for m in clauses["misses"]:
        L.append(f"- {m['query']}（gold {m['gold']}，rank {m['rank']}，top3 {m['top3']}）")
    L.append("")
    L.append("## 口径与限制\n")
    L.append("- 意图路由规则在 214 条测试集上迭代过（无 held-out），92.1% 偏乐观；它只能证明「规则可做到这个水平」，不能证明泛化。")
    L.append("- 意图标签来自第三方标注方案（AI 辅助 + 复核），不是人工金标；它反映的是该数据集的分类口径。")
    L.append("- 条文检索的问题是自拟的 18 条，覆盖面小；Hit@1 未到 100%，失败样例原样保留。")
    L.append("- 规则基线和检索都不代表 LLM 能力；它们给后续接模型留一个可复跑的下限。")
    return "\n".join(L) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--print", action="store_true")
    ap.add_argument("--out", default="reports")
    args = ap.parse_args()

    actual_sha = sha256_file(JDDC_INTENT_PATH)
    assert actual_sha == JDDC_INTENT_SHA256, f"intent_test.jsonl sha mismatch: {actual_sha}"
    intent = evaluate_intents(load_jddc_intent())
    clauses = eval_clauses()
    intent["tuning_caveat"] = "规则是在这 214 条上对照错例迭代出来的，没有独立验证集 / held-out；92.1% 是这份数据上的上限，不是泛化成绩。"
    summary = {
        "intent": {k: intent[k] for k in ("n", "primary_accuracy", "action_accuracy", "joint_accuracy", "primary_macro_f1", "error_count", "tuning_caveat")},
        "clauses": {k: clauses[k] for k in ("article_count", "queries", "hit@1", "hit@3", "mrr", "out_of_scope_refused", "false_refusals_in_domain")},
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if args.print:
        return
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "public_eval_report.json").write_text(json.dumps({"intent": intent, "clauses": clauses}, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "public_eval_report.md").write_text(render_markdown(intent, clauses), encoding="utf-8")
    print(f"written: {out/'public_eval_report.json'} {out/'public_eval_report.md'}")


if __name__ == "__main__":
    main()