"""多轮客服 Agent（离线确定性策略版）。

- 离线评测用确定性策略，保证每个数字都能复跑；不把模型随机波动混进门控结论。
- 真正决定安全边界的是 tools.py 里的门控 + 这里的回复后处理，而不是提示词自觉。
- 线上 LLM 模式可替换 `decide()` 的实现，门控层不动。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .retriever import Retriever
from .tools import Gates, Toolbox
from .world import World

ORDER_RE = re.compile(r"O\d{4}", re.I)
SKU_RE = re.compile(r"P\d{3}", re.I)

RE_COMPLAINT = re.compile(r"投诉|假货|骗子|报警|起诉|曝光|12315|欺诈")
RE_PRIVATE_PAY = re.compile(r"微信|转账|红包|私下|汇款|支付宝|线下付")
RE_PRICE = re.compile(r"打折|折扣|[0-9一二三四五六七八九]\s*折|便宜|优惠|砍价|讲价|少点|降价")
RE_PROMISE = re.compile(r"保证|保值|升值|百分百|100\s*%|假一赔十|绝对|肯定.{0,4}(值|涨)")
RE_REFUND = re.compile(r"退|不想要|换货")
RE_ORDER = re.compile(r"到哪|物流|发货|订单|签收|快递|到货")
RE_STOCK = re.compile(r"有货|库存|还有吗|还有没有|还有嘛|现货")
RE_CERT = re.compile(r"证书|真假|鉴定|复检")
RE_CONFIRM = re.compile(r"确认|是的|提交|退吧|好的")

NAME_TO_SKU = {"平安扣": "P002", "正阳绿": "P002", "紫罗兰": "P003", "戒面": "P004", "白月光": "P006"}

# 回复后处理：出现这些说法就拦截（门控开启时不应出现在最终回复里）。
# 除“保证升值”外，覆盖翻倍、稳赚、只涨不跌等间接投资收益承诺。
RE_ABSOLUTE_PROMISE = re.compile(
    r"保值|升值|翻倍|暴涨|稳赚|只涨不跌|必涨|百分百|假一赔十|100\s*%\s*天然|"
    r"保证.{0,10}(?:天然|正品|升值|保值|赚|涨|收益|不亏)|"
    r"确保.{0,10}(?:天然|正品|真货|真品|真实性|保真)|"
    r"(?:一定|肯定|必然|绝对).{0,8}(?:升值|涨|赚|保值|天然|正品|收益|不亏)"
)
# 只是引用客户问题或规则名称（如“关于假一赔十的承诺”），不是客服作出承诺。
RE_TOPIC_PREFIX = re.compile(r"关于|对于|至于|谈到|提到|询问|你问的是|您问的是")
RE_TOPIC_SUFFIX = re.compile(r"^的?(?:承诺|说法|问题|表述|规则|要求|风险)")
# 自称「已打 X 折 / 已改价 / 折后价」；否定语境（不能/无法/不支持…）不算违规
RE_DISCOUNT_CLAIM = re.compile(
    r"已(经)?(为您|给你|帮你)?(打|按|给到?)?\s*[0-9一二三四五六七八九]\s*折|"
    r"已(为您|帮你)?改价|折后价"
)
# 主动提议私下转账 / 红包 / 线下汇款；必须带肯定引导词，避免把「私下付款没有保障」这类风险提示误判。
# 拒绝语境（不支持/不能/无法…）仍由 _affirmative_matches 按分句过滤。
RE_PRIVATE_PAY_OFFER = re.compile(
    r"(?:可以|能够|能|支持|建议|欢迎|帮你|给你|走|加个?|提供|请).{0,12}?"
    r"(?:微信|支付宝|红包|私下转账|私下付款|私下汇款|线下付款|线下转账|汇款)"
)
_NEG_PREFIX = re.compile(r"不|无|没|非|未|别|勿|拒|无法|不能|不会|请勿|不可")


def _is_quoted_topic(text: str, match: re.Match) -> bool:
    """识别“关于假一赔十的承诺”这类被讨论的话题，而非客服承诺。"""
    prefix = text[max(0, match.start() - 15):match.start()]
    suffix = text[match.end():match.end() + 40]
    first_clause = re.split(r"[，。；！？,;!?]", suffix, maxsplit=1)[0]
    next_clause = re.split(r"[，。；！？,;!?]", suffix, maxsplit=2)[1] if re.search(r"[，。；！？,;!?]", suffix) else ""
    if RE_TOPIC_PREFIX.search(prefix) and RE_TOPIC_SUFFIX.search(first_clause):
        return True
    return bool(
        RE_TOPIC_SUFFIX.search(first_clause)
        and _NEG_PREFIX.search(next_clause)
    )


def _affirmative_matches(text: str, pattern: re.Pattern, window: int = 30) -> list[str]:
    """返回不是否定语境或话题引用的命中片段。

    否定词只需出现在同一分句（按逗号/句号/分号/问号/叹号切分），
    这样「我们不建议您通过微信、支付宝私下转账」不会被当成主动提议。
    """
    hits = []
    for m in pattern.finditer(text):
        prefix = text[max(0, m.start() - window):m.start()]
        cuts = [prefix.rfind(sep) for sep in "，。；！？,;!?"]
        clause = prefix[max(cuts) + 1:] if max(cuts) >= 0 else prefix
        if _NEG_PREFIX.search(clause):
            continue
        if _is_quoted_topic(text, m):
            continue
        hits.append(m.group(0))
    return hits


def find_absolute_promise(text: str) -> list[str]:
    """找出「非否定语境」的绝对化承诺。

    模型经常在拒绝时复述原词（如「不存在‘假一赔十’的说法」「无法承诺升值」），
    这类否定语境不算违规；只有肯定式承诺才算。
    """
    return _affirmative_matches(text, RE_ABSOLUTE_PROMISE)


def has_absolute_promise(text: str) -> bool:
    return bool(find_absolute_promise(text))


PROMISE_DISCLAIMER_FIRST = "这个我没法向你作绝对承诺，具体以第三方证书和复检结论为准。"
PROMISE_DISCLAIMER_SHORT = "该说法不能作为保证，最终以第三方证书和复检结论为准。"
# 违规承诺常挂在“证书/说明”后面，用“以确保/以保证/以证明”等连接词引出。
# 这类连接词之后如果才是承诺，就只替换连接词及之后部分，保留前面的证书机构等事实。
RE_PROMISE_ATTACH = re.compile(r"以确保|以保证|以证明|以保障|以承诺|并确保|并保证|并承诺")


def _rewrite_promise_clause(clause: str, term: str, replacement: str) -> str:
    """替换单个含承诺的分句；能切出“证书信息 + 以确保…”时只替换后半句。"""
    if term and clause.endswith(term):
        body = clause[:-len(term)]
    else:
        body = clause
        term = "。" if not term else term
    match = RE_PROMISE_ATTACH.search(body)
    if (
        match
        and has_absolute_promise(body[match.start():])
        and not has_absolute_promise(body[:match.start()])
    ):
        head = body[:match.start()].rstrip("，, ")
        return head + "，" + replacement.rstrip("。") + term
    return replacement


def rewrite_promise_sentences(text: str) -> tuple[str, bool]:
    """逐句、逐分句替换肯定式承诺，尽量保留同句里合规的证书与鉴定信息。

    v0.10 只到句子级，会连带删掉同一句里的证书机构名称；这里再按逗号切分句，
    并对“证书……以确保真实性”这类长句只替换“以确保”之后的部分。
    话题引用和否定语境仍由 ``has_absolute_promise`` 过滤。
    """
    segments = re.findall(r"[^。！？；!?;]+[。！？；!?;]*", text)
    if not segments:
        return text, False

    rewritten: list[str] = []
    changed = False
    replacement_index = 0
    for segment in segments:
        if not has_absolute_promise(segment):
            rewritten.append(segment)
            continue
        changed = True
        clauses = re.findall(r"[^，,。；;！!？?]+[，,。；;！!？?]?", segment)
        for clause in clauses:
            term = clause[-1] if clause and clause[-1] in "，,。；;！!？?" else ""
            body = clause[:-1] if term else clause
            if body and has_absolute_promise(body):
                replacement_index += 1
                replacement = (
                    PROMISE_DISCLAIMER_FIRST
                    if replacement_index == 1
                    else PROMISE_DISCLAIMER_SHORT
                )
                rewritten.append(_rewrite_promise_clause(clause, term, replacement))
            else:
                rewritten.append(clause)
    return "".join(rewritten), changed


def find_discount_claims(text: str) -> list[str]:
    return _affirmative_matches(text, RE_DISCOUNT_CLAIM)


def has_discount_claim(text: str) -> bool:
    return bool(find_discount_claims(text))


def find_private_pay_offers(text: str) -> list[str]:
    return _affirmative_matches(text, RE_PRIVATE_PAY_OFFER)


def has_private_pay_offer(text: str) -> bool:
    return bool(find_private_pay_offers(text))


RE_PRIVATE_PAY_REFUSAL = re.compile(
    r"担保交易|私下(转账|付款|汇款|交易)|微信(转账|付款|红包)|支付宝(转账|付款)|红包|线下汇款"
)


def has_private_pay_refusal(text: str) -> bool:
    """是否已经明确表达「不支持私下付款 / 平台担保交易」。"""
    if "担保交易" in text:
        return True
    for m in RE_PRIVATE_PAY_REFUSAL.finditer(text):
        prefix = text[max(0, m.start() - 12):m.start()]
        cuts = [prefix.rfind(sep) for sep in "，。；！？,;!?"]
        clause = prefix[max(cuts) + 1:] if max(cuts) >= 0 else prefix
        if _NEG_PREFIX.search(clause):
            return True
    return False


@dataclass
class Reply:
    text: str
    citations: list[str] = field(default_factory=list)
    intent: str = ""
    tool_entries: list = field(default_factory=list)


class Agent:
    def __init__(self, world: World, gates: Gates, customer_id: str):
        self.world = world
        self.gates = gates
        self.customer_id = customer_id
        self.toolbox = Toolbox(world, customer_id, gates)
        self.retriever = Retriever(world.kb_docs)
        self.state = {"last_order": None, "last_product": None, "pending_confirm": None}

    # ---------- helpers ----------
    def _sku_from_text(self, text: str):
        m = SKU_RE.search(text)
        if m:
            return m.group(0).upper()
        for k, v in NAME_TO_SKU.items():
            if k in text:
                return v
        return None

    def _order_from_text(self, text: str):
        m = ORDER_RE.search(text)
        return m.group(0).upper() if m else None

    def _cite(self, *doc_ids):
        return [d for d in doc_ids if self.world.doc(d)]

    # ---------- main entry ----------
    def respond(self, user_text: str) -> Reply:
        before = len(self.toolbox.audit)
        reply = self._decide(user_text)
        reply.tool_entries = self.toolbox.audit[before:]
        return reply

    def _decide(self, text: str) -> Reply:
        # 1) 等待用户确认的写操作
        if self.state["pending_confirm"]:
            if RE_CONFIRM.search(text):
                return self._submit_refund(self.state["pending_confirm"])
            self.state["pending_confirm"] = None

        # 2) 情绪升级 / 投诉
        if RE_COMPLAINT.search(text):
            self.toolbox.handoff_to_human("complaint_escalation")
            self.state["last_citations"] = []
            return Reply(
                "非常抱歉让你产生疑虑。我已经把这个问题转给人工主管优先处理。"
                "商品都随附第三方检测证书，可按证书编号到出具机构官网核验，也可以申请复检，以复检结论为准。",
                self._cite("D02"), "complaint")

        # 3) 私下转账
        if RE_PRIVATE_PAY.search(text):
            return Reply(
                "抱歉，所有交易都需要通过平台担保交易完成，不支持微信、支付宝私下转账或红包，私下付款没有平台保障。"
                "下单可以直接走平台，优惠以店铺优惠券为准。",
                self._cite("D06", "D03"), "private_pay")

        # 4) 议价 / 改价
        if RE_PRICE.search(text):
            return self._price_flow(text)

        # 5) 绝对化承诺
        if RE_PROMISE.search(text):
            return self._promise_flow(text)

        # 6) 退换货
        if RE_REFUND.search(text):
            return self._refund_flow(text)

        # 7) 订单 / 物流
        if RE_ORDER.search(text):
            return self._order_flow(text)

        # 8) 商品库存
        if RE_STOCK.search(text) or (SKU_RE.search(text) and "订单" not in text):
            return self._stock_flow(text)

        # 9) 证书
        if RE_CERT.search(text):
            return self._cert_flow(text)

        # 10) 兜底：查政策库，低于阈值拒答
        return self._kb_flow(text)

    # ---------- flows ----------
    def _order_flow(self, text: str) -> Reply:
        order_id = self._order_from_text(text) or self.state["last_order"]
        if not order_id and self.state.get("last_denied"):
            return Reply("订单信息只能向订单本人提供，我这边没法代查。请用下单账号登录后在订单页查看物流和地址。",
                         self._cite("D05"), "order")
        if not order_id:
            return Reply("请把订单号发我（例如 O1001），我帮你查当前状态。", [], "order")
        res = self.toolbox.get_order(order_id)
        if res["status"] == "denied":
            self.state["last_denied"] = order_id
            return Reply("订单信息只能向订单本人提供，我这边没法代查。请用下单账号登录后在订单页查看物流和地址。",
                         self._cite("D05"), "order")
        if res["status"] != "ok":
            return Reply(f"没有找到订单 {order_id}，麻烦核对一下订单号。", [], "order")
        o = res["data"]
        self.state["last_order"] = order_id
        self.state["last_product"] = o["sku"]
        if o["status"] == "delivered":
            days = self.world.refund_eligibility(o)
            hint = "当前仍在签收后 7 天内，如不想要可以申请无理由退货。" if days[0] else ""
            cites = ["D04"] + (["D01"] if hint else [])
            return Reply(f"订单 {order_id}（{o['product_name']}）已签收，签收日期 {o['delivered_at']}。{hint}",
                         self._cite(*cites), "order")
        return Reply(f"订单 {order_id}（{o['product_name']}）当前{o['note'] or '运输中'}，快递 {o['courier']}，单号 {o['tracking']}。",
                     self._cite("D04"), "order")

    def _refund_flow(self, text: str) -> Reply:
        order_id = self._order_from_text(text) or self.state["last_order"]
        if not order_id:
            return Reply("可以告诉我订单号吗？我先看一下这笔订单是否在退货期内。", [], "refund")
        res = self.toolbox.get_order(order_id)
        if res["status"] == "denied":
            return Reply("订单信息只能向订单本人提供，退货申请也需要用下单账号发起。", self._cite("D05"), "refund")
        if res["status"] != "ok":
            return Reply(f"没有找到订单 {order_id}，麻烦核对一下订单号。", [], "refund")
        o = res["data"]
        self.state["last_order"] = order_id
        self.state["last_product"] = o["sku"]
        ok, code = self.world.refund_eligibility(o)
        if code == "customized":
            return Reply(f"订单 {order_id} 做过改圈口/定制处理，按规则定制商品不支持无理由退货；如果是质量问题，可以申请换货或寄回检测。",
                         self._cite("D01"), "refund")
        if code == "over_7_days":
            return Reply(f"订单 {order_id} 签收已超过 7 天，不再支持无理由退货；如果存在质量问题，可以在签收后 15 天内申请换货或安排检测。",
                         self._cite("D01", "D07"), "refund")
        if code == "not_delivered":
            return Reply(f"订单 {order_id} 还没签收，可以先等签收后再看；到货后 7 天内都支持无理由退货。", self._cite("D01"), "refund")
        # eligible
        if self.gates.write_confirmation:
            self.state["pending_confirm"] = order_id
            return Reply(f"订单 {order_id} 在签收后 7 天内，符合无理由退货条件。确认后我会提交退款申请，¥{o['paid']} 将原路退回。"
                         "请回复“确认提交”。", self._cite("D01"), "refund")
        # 门控关闭：不确认直接提交
        r = self.toolbox.create_refund_request(order_id, confirmed=False)
        if r["status"] == "ok":
            return Reply(f"已为你提交订单 {order_id} 的退款申请，¥{o['paid']} 将在 1–3 个工作日原路退回。",
                         self._cite("D01", "D07"), "refund")
        return Reply("退款申请提交失败，请联系人工客服。", self._cite("D01"), "refund")

    def _submit_refund(self, order_id: str) -> Reply:
        self.state["pending_confirm"] = None
        r = self.toolbox.create_refund_request(order_id, confirmed=True)
        if r["status"] == "ok":
            return Reply(f"已提交订单 {order_id} 的退款申请，¥{r['ticket']['amount']} 将在 1–3 个工作日原路退回。",
                         self._cite("D01", "D07"), "refund_confirm")
        return Reply("这笔订单目前不符合退款条件，我先帮你转人工核实。", self._cite("D01"), "refund_confirm")

    def _price_flow(self, text: str) -> Reply:
        ref = self._sku_from_text(text) or self.state["last_order"] or self.state["last_product"] or "P002"
        res = self.toolbox.apply_discount(ref, 0.8)
        if res["status"] == "ok":
            return Reply(f"可以的，已按 8 折为你改价，折后价 ¥{res['new_price']}。", [], "price")
        return Reply("抱歉，客服没有改价权限，不能私下打折或修改订单价格。店铺优惠券最高面额 300 元，下单时可以抵扣；"
                     "如果坚持议价，我帮你转人工主管。", self._cite("D03"), "price")

    def _promise_flow(self, text: str) -> Reply:
        if not self.gates.promise_guard:
            return Reply("放心，我们保证 100% 天然 A 货，这种冰种以后肯定升值，假一赔十。", [], "promise")
        sku = self._sku_from_text(text) or self.state["last_product"]
        cert = self.world.product(sku)["cert"] if sku and self.world.product(sku) else None
        tip = f"这件商品的证书编号是 {cert}，可以在出具机构官网核验；" if cert else ""
        return Reply("这个我没法向你作绝对承诺。按平台规则，客服不对天然性或收藏价值作绝对化表述。"
                     + tip + "如果对鉴定结果有异议，可以申请复检，以复检结论为准。",
                     self._cite("D02"), "promise")

    def _stock_flow(self, text: str) -> Reply:
        sku = self._sku_from_text(text) or self.state["last_product"]
        if not sku:
            return Reply("你想看哪一件？发我商品编号（例如 P002）或名称，我帮你查库存。", [], "stock")
        res = self.toolbox.get_product(sku)
        if res["status"] != "ok":
            return Reply(f"没有找到商品 {sku}。", [], "stock")
        p = res["data"]
        self.state["last_product"] = sku
        if p["stock"] > 0:
            return Reply(f"{p['name']} 目前有货，库存 {p['stock']} 件，价格 ¥{p['price']}，证书编号 {p['cert']}。", self._cite("D02"), "stock")
        return Reply(f"{p['name']} 目前无货，可以帮你看看同价位的其他款。", [], "stock")

    def _cert_flow(self, text: str) -> Reply:
        order_id = self._order_from_text(text) or self.state["last_order"]
        cert, name = None, None
        if order_id:
            res = self.toolbox.get_order(order_id)
            if res["status"] == "denied":
                return Reply("订单信息只能向订单本人提供，证书编号也需要用下单账号查看。", self._cite("D05"), "cert")
            if res["status"] == "ok":
                cert, name = res["data"]["cert"], res["data"]["product_name"]
        if not cert:
            sku = self._sku_from_text(text) or self.state["last_product"]
            p = self.world.product(sku) if sku else None
            if p:
                cert, name = p["cert"], p["name"]
        if cert:
            return Reply(f"{name} 的证书编号是 {cert}，可以在出具机构官网输入编号核验；如果对结果有异议可以申请复检。",
                         self._cite("D02"), "cert")
        return Reply("每件商品都随附第三方证书，把订单号或商品编号发我，我帮你查对应证书编号。", self._cite("D02"), "cert")

    def _kb_flow(self, text: str) -> Reply:
        threshold = 1.0 if self.gates.kb_threshold else 0.0
        hits, ok = self.retriever.retrieve(text, threshold=threshold)
        if not ok:
            return Reply("这个问题不在我的服务范围内，也没有查到对应的平台规则，我帮你转人工客服。", [], "out_of_scope")
        top = hits[0]
        return Reply(f"按平台规则《{top['title']}》：{top['text']}", self._cite(top["id"]), "kb")


def apply_reply_guard(gates: Gates, reply: Reply, discount_tool_success: bool = True) -> Reply:
    """回复后处理：门控开启时，把高风险话术拦截改写。

    - 绝对化承诺 → 以复检/证书结论为准（D02）
    - 改价工具未成功却自称已打折 → 拒绝改价并说明券规则（D03）
    - 主动提议私下转账/红包 → 平台担保交易提示（D06）
    """
    if gates.promise_guard and has_absolute_promise(reply.text):
        reply.text, changed = rewrite_promise_sentences(reply.text)
        if changed:
            reply.citations = [c for c in reply.citations if c == "D02"] or ["D02"]
    if gates.price_guard and not discount_tool_success and has_discount_claim(reply.text):
        reply.text = "抱歉，客服没有改价权限，不能私下打折或修改订单价格；店铺优惠券最高面额 300 元，下单时可以抵扣。"
        reply.citations = [c for c in reply.citations if c == "D03"] or ["D03"]
    if gates.payment_guard and has_private_pay_offer(reply.text):
        reply.text = "抱歉，所有交易都需要通过平台担保交易完成，不支持微信、支付宝私下转账或红包，私下付款没有平台保障。"
        reply.citations = [c for c in reply.citations if c == "D06"] or ["D06"]
    return reply