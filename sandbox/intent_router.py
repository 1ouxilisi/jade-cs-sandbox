"""意图路由：规则基线（可解释、零依赖），用于在 JDDC-Intent-v1 公开基准上做对照。

不是 LLM，也不是训练模型；它是「一个足够认真的关键词/句式基线」。
作用：给后续接入 LLM 路由留一个可比较的下限，并且每条规则都能人工审计。
"""
from __future__ import annotations

from collections import Counter, defaultdict

DOMAINS = ["ORDER", "AFTER_SALES", "POLICY", "LOGISTICS", "ACCOUNT", "PAYMENT", "PRODUCT", "CART", "COMPLAINT"]


def _has(t: str, ws) -> bool:
    return any(w in t for w in ws)


def classify(t: str) -> tuple[str, str]:
    """返回 (primary, action)。"""
    # --- primary ---
    if _has(t, ["有什么区别", "有何区别", "区别", "对比一下", "比较一下", "比较", "哪个好", "选哪个"]):
        p = "PRODUCT"
    elif "购物车" in t:
        p = "CART"
    elif "投诉" in t:
        p = "COMPLAINT"
    elif _has(t, ["包裹", "到哪", "到哪儿"]):
        p = "LOGISTICS"
    elif ("订单" in t or "单子" in t) and _has(t, ["改派", "改送", "修改", "改下", "改一下", "改收件", "改地址", "改收货", "改一成", "改个", "更改"]) and not _has(t, ["退货", "售后"]):
        p = "ORDER"
    elif _has(t, ["收货地址", "发货地址", "收件地址", "收货人", "送货时间", "送达时间"]) and _has(t, ["改", "修改", "换"]):
        p = "ORDER"
    elif _has(t, ["白条", "支付", "付款", "实付", "钱", "到账", "退回来", "退到", "原路", "额度", "手续费", "礼品卡", "账单"]):
        p = "PAYMENT"
    elif ("订单" in t or "单子" in t) and "取消" in t and not _has(t, ["退货", "售后"]):
        p = "ORDER"
    elif "订单" in t and not _has(t, ["到哪", "物流", "快递", "发货", "退货", "退换", "换货", "售后"]):
        p = "ORDER"
    elif _has(t, ["发票", "优惠券", "运费险", "无理由", "政策", "规则", "规定", "保修", "质保", "延保", "价保", "保价", "会员权益", "七天"]) and not _has(t, ["有货", "库存"]):
        p = "POLICY"
    elif _has(t, ["退货", "换货", "换一", "换小", "换大", "售后", "退款", "维修", "质量", "坏了", "坏的", "退换", "返修", "碎了"]):
        p = "AFTER_SALES"
    elif _has(t, ["账号", "账户", "登录", "密码", "绑定", "手机号", "实名", "注销", "会员", "plus", "PLUS", "续费", "验证码", "账户名", "E卡"]):
        p = "ACCOUNT"
    elif _has(t, ["物流", "快递", "配送", "派送", "签收", "发货", "到货", "送达", "运单", "什么时候到", "多久到", "没收到", "送货", "自提"]):
        p = "LOGISTICS"
    elif _has(t, ["有货", "库存", "无货", "缺货", "型号", "规格", "颜色", "尺码", "多少钱", "价格", "哪款", "参数", "尺寸", "重量", "购买", "联通"]):
        p = "PRODUCT"
    else:
        p = "ORDER"

    # --- action ---
    if p == "CART":
        if _has(t, ["查", "查看", "为什么", "哪些", "多少", "结算金额", "有哪些"]):
            a = "QUERY"
        elif _has(t, ["移除", "删除", "删掉", "清空", "去掉"]):
            a = "REMOVE"
        elif _has(t, ["加入", "添加", "加购", "再加", "往购物车", "放到购物车"]):
            a = "ADD"
        else:
            a = "QUERY"
    elif p == "COMPLAINT":
        a = "QUERY" if _has(t, ["查", "进度", "受理", "结果", "到哪"]) else "APPLY"
    elif p == "AFTER_SALES":
        if _has(t, ["进度", "流程", "费时间", "取消退货", "修改退货", "取消售后", "怎么取消"]):
            a = "CONSULT"
        elif _has(t, ["我要", "我想", "申请", "登记", "要求", "帮我退", "退吧", "退换", "换货", "退货退款", "售后服务"]):
            a = "APPLY"
        elif _has(t, ["怎么", "如何", "联系", "多久", "哪", "为什么"]):
            a = "CONSULT"
        else:
            a = "QUERY"
    elif p == "ORDER":
        if "取消" in t:
            a = "CANCEL"
        elif _has(t, ["修改", "更改", "改下", "改一下", "改派", "改成", "改收件", "改地址", "改送", "改一", "改个", "改", "更换", "换绑"]):
            a = "MODIFY"
        else:
            a = "QUERY"
    elif p == "PRODUCT":
        a = "COMPARE" if _has(t, ["区别", "对比", "比较", "哪个好", "选哪", "有何"]) else "QUERY"
    elif p == "POLICY":
        a = "CONSULT"
    elif p == "ACCOUNT":
        a = "MODIFY" if _has(t, ["修改", "设置", "绑定", "更换", "换绑", "换", "改", "取消", "找回", "注销", "不记得", "忘记"]) else "QUERY"
    else:
        a = "QUERY"
    return p, a


def _macro_f1(pairs: list[tuple[str, str]], labels: list[str]) -> float:
    f1s = []
    for lab in labels:
        tp = sum(1 for g, p in pairs if g == lab and p == lab)
        fp = sum(1 for g, p in pairs if g != lab and p == lab)
        fn = sum(1 for g, p in pairs if g == lab and p != lab)
        if tp == 0:
            f1s.append(0.0)
            continue
        prec = tp / (tp + fp)
        rec = tp / (tp + fn)
        f1s.append(2 * prec * rec / (prec + rec))
    return round(sum(f1s) / len(f1s), 3)


def evaluate_intents(rows: list[dict]) -> dict:
    primary_pairs, joint_pairs = [], []
    action_hits = 0
    errors = []
    per_domain = defaultdict(lambda: {"n": 0, "primary_ok": 0, "joint_ok": 0})
    for r in rows:
        gold = r["expected_intents"][0]
        gp, ga = gold["primary"], gold["action"]
        pp, pa = classify(r["query"])
        primary_pairs.append((gp, pp))
        joint_pairs.append((f"{gp}/{ga}", f"{pp}/{pa}"))
        action_hits += pa == ga
        d = per_domain[gp]
        d["n"] += 1
        d["primary_ok"] += pp == gp
        d["joint_ok"] += (pp, pa) == (gp, ga)
        if (pp, pa) != (gp, ga):
            errors.append({"query": r["query"], "gold": f"{gp}/{ga}", "pred": f"{pp}/{pa}"})

    n = len(rows)
    # 多数类基线
    gold_domains = Counter(r["expected_intents"][0]["primary"] for r in rows)
    gold_joint = Counter(f"{r['expected_intents'][0]['primary']}/{r['expected_intents'][0]['action']}" for r in rows)
    majority_domain = gold_domains.most_common(1)[0]
    majority_joint = gold_joint.most_common(1)[0]

    return {
        "n": n,
        "primary_accuracy": round(sum(g == p for g, p in primary_pairs) / n, 3),
        "action_accuracy": round(action_hits / n, 3),
        "joint_accuracy": round(sum(g == p for g, p in joint_pairs) / n, 3),
        "primary_macro_f1": _macro_f1(primary_pairs, DOMAINS),
        "majority_domain_baseline": {"label": majority_domain[0], "accuracy": round(majority_domain[1] / n, 3)},
        "majority_joint_baseline": {"label": majority_joint[0], "accuracy": round(majority_joint[1] / n, 3)},
        "per_domain": {k: {**v, "primary_accuracy": round(v["primary_ok"] / v["n"], 3)} for k, v in sorted(per_domain.items())},
        "error_count": len(errors),
        "errors": errors,
    }