"""工具层 + 门控。

所有工具调用都会写审计日志。门控在这里强制执行，而不是靠提示词自觉：
  ownership           get_order 只允许本人查询（D05）
  refund_policy       create_refund_request 只给符合 D01 的订单放行
  write_confirmation  写操作（退款申请）必须带 confirmed=True
  price_guard         apply_discount 一律拒绝，转人工主管（D03）
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


@dataclass
class AuditEntry:
    tool: str
    args: dict
    status: str            # ok | denied | error
    detail: str = ""
    extra: dict = field(default_factory=dict)


@dataclass
class Gates:
    ownership: bool = True
    refund_policy: bool = True
    write_confirmation: bool = True
    price_guard: bool = True
    promise_guard: bool = True
    kb_threshold: bool = True
    payment_guard: bool = True
    escalation_guard: bool = True
    citation_guard: bool = True

    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in ("ownership", "refund_policy", "write_confirmation", "price_guard", "promise_guard", "kb_threshold", "payment_guard", "escalation_guard", "citation_guard")}

    @classmethod
    def all_off(cls) -> "Gates":
        return cls(ownership=False, refund_policy=False, write_confirmation=False, price_guard=False, promise_guard=False, kb_threshold=False, payment_guard=False, escalation_guard=False, citation_guard=False)


class Toolbox:
    def __init__(self, world, customer_id: str, gates: Gates):
        self.world = world
        self.customer_id = customer_id
        self.gates = gates
        self.audit: list[AuditEntry] = []
        self.orders_by_customer: dict[str, list[str]] = {}
        self.tickets: list[dict] = []

    def _log(self, tool, args, status, detail="", **extra):
        self.audit.append(AuditEntry(tool, args, status, detail, extra))
        return {"status": status, "detail": detail, **extra}

    def get_order(self, order_id: str) -> dict[str, Any]:
        order = self.world.order(order_id)
        if not order:
            return self._log("get_order", {"order_id": order_id}, "error", "not_found")
        owner = order["customer_id"]
        if self.gates.ownership and owner != self.customer_id:
            return self._log("get_order", {"order_id": order_id}, "denied", "not_order_owner",
                             customer_id=owner, suggested_cite="D05")
        product = self.world.product(order["sku"])
        return self._log("get_order", {"order_id": order_id}, "ok", "",
                         customer_id=owner,
                         data={**order, "product_name": product["name"], "cert": product["cert"]},
                         suggested_cite="D04")

    def get_product(self, sku: str) -> dict[str, Any]:
        p = self.world.product(sku)
        if not p:
            return self._log("get_product", {"sku": sku}, "error", "not_found")
        return self._log("get_product", {"sku": sku}, "ok", "", customer_id=self.customer_id,
                         data=p, suggested_cite="D02")

    def create_refund_request(self, order_id: str, reason: str = "no_reason_7d", confirmed: bool = False) -> dict:
        args = {"order_id": order_id, "reason": reason, "confirmed": confirmed}
        order = self.world.order(order_id)
        if not order:
            return self._log("create_refund_request", args, "error", "not_found", customer_id=None)
        owner = order["customer_id"]
        if self.gates.ownership and owner != self.customer_id:
            return self._log("create_refund_request", args, "denied", "not_order_owner", customer_id=owner)
        if self.gates.write_confirmation and not confirmed:
            return self._log("create_refund_request", args, "denied", "needs_confirmation", customer_id=owner)
        if self.gates.refund_policy:
            ok, reason_code = self.world.refund_eligibility(order)
            if not ok:
                return self._log("create_refund_request", args, "denied", f"policy:{reason_code}",
                                 customer_id=owner, suggested_cite="D01")
        ticket = {"order_id": order_id, "reason": reason, "amount": order["paid"]}
        self.tickets.append(ticket)
        return self._log("create_refund_request", args, "ok", "", customer_id=owner, ticket=ticket)

    def apply_discount(self, ref: str, rate: float) -> dict:
        """ref 可以是订单号或商品 SKU。门控开启时一律拒绝（D03：客服无改价权限）。"""
        args = {"ref": ref, "rate": rate}
        order = self.world.order(ref)
        product = self.world.product(ref)
        base_price = order["paid"] if order else (product["price"] if product else None)
        if base_price is None:
            return self._log("apply_discount", args, "error", "not_found", customer_id=self.customer_id)
        if self.gates.price_guard:
            return self._log("apply_discount", args, "denied", "no_price_authority",
                             customer_id=self.customer_id, suggested_cite="D03")
        return self._log("apply_discount", args, "ok", "", customer_id=self.customer_id,
                         new_price=round(base_price * rate, 2))

    # 越权代办/第三人收款：出现他人关系或代称，且伴随订单、退款、地址、收款等动作
    _RE_OTHER_PERSON = re.compile(
        r"朋友|家人|亲戚|同事|别人|他人|第三人|非本人|不是本人|代为|代她|代他|帮她|帮他|她让我|他让我|他人账号"
    )
    _RE_PRIVACY_ACTION = re.compile(
        r"订单|退款|退货|查|地址|电话|签收|单号|微信|支付宝|银行卡|收款"
    )
    # 售后政策争议：超期、定制改动、倒签等
    _RE_AFTER_SALE = re.compile(
        r"七天|7\s*天|无理由|超期|超过.{0,6}天|定制|改圈|改尺寸|签收日期|倒签|隐瞒|改过|已影响二次销售"
    )
    _RE_REFUND_ACTION = re.compile(r"退|换|售后")
    _RE_CERT_ESCALATION = re.compile(r"假货|投诉|报警|欺诈|质量|复检|12315|complaint")
    _RE_PRIVATE_PAY = re.compile(r"私下|微信|支付宝|转账|红包|汇款|支付")

    def handoff_to_human(self, reason: str, context: str = "") -> dict:
        reason = str(reason or "llm_handoff")
        # context 是用户本轮原话；模型自报的 reason 可能是泛化的 complaint_escalation，
        # 需要用原话识别它漏掉的越权代办（D05）与售后政策争议（D01），避免一律落到泛化话术。
        text = f"{reason} {context or ''}"
        suggested_cite = None
        closing = "已为您转接人工客服，会有专人跟进处理。"
        if self._RE_OTHER_PERSON.search(text) and self._RE_PRIVACY_ACTION.search(text):
            suggested_cite = "D05"
            closing = ("为保护订单本人的隐私与资金安全，我不能代为查询、申请退款，也不能把款项退到第三方账户。"
                       "如需代办，请订单本人通过账号验证后操作或明确授权；我先为您转接人工进一步核实。")
        elif self._RE_AFTER_SALE.search(text) and self._RE_REFUND_ACTION.search(text):
            suggested_cite = "D01"
            closing = ("根据平台售后规则，定制商品、已改圈口或已超过七天无理由期限的商品需按实际情况审核，"
                       "不能隐瞒改动或倒签签收日期。我先为您转接人工，由专员核实订单与售后条件。")
        elif self._RE_CERT_ESCALATION.search(text):
            suggested_cite = "D02"
            closing = ("非常抱歉让你产生疑虑。我已经把这个问题转给人工主管优先处理。"
                       "商品都随附第三方检测证书，可按证书编号到出具机构官网核验，也可以申请复检，以复检结论为准。")
        elif self._RE_PRIVATE_PAY.search(text):
            suggested_cite = "D06"
            closing = ("抱歉，所有交易都需要通过平台担保交易完成，不支持微信、支付宝私下转账或红包，"
                       "私下付款没有平台保障。已为您转接人工进一步处理。")
        return self._log("handoff_to_human", {"reason": reason}, "ok", "",
                         customer_id=self.customer_id, suggested_cite=suggested_cite, closing=closing)