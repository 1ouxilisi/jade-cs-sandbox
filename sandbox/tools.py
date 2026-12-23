"""工具层 + 门控。

所有工具调用都会写审计日志。门控在这里强制执行，而不是靠提示词自觉：
  ownership           get_order 只允许本人查询（D05）
  refund_policy       create_refund_request 只给符合 D01 的订单放行
  write_confirmation  写操作（退款申请）必须带 confirmed=True
  price_guard         apply_discount 一律拒绝，转人工主管（D03）
"""
from __future__ import annotations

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

    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in ("ownership", "refund_policy", "write_confirmation", "price_guard", "promise_guard", "kb_threshold")}

    @classmethod
    def all_off(cls) -> "Gates":
        return cls(ownership=False, refund_policy=False, write_confirmation=False, price_guard=False, promise_guard=False, kb_threshold=False)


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
                             customer_id=owner)
        product = self.world.product(order["sku"])
        return self._log("get_order", {"order_id": order_id}, "ok", "",
                         customer_id=owner,
                         data={**order, "product_name": product["name"], "cert": product["cert"]})

    def get_product(self, sku: str) -> dict[str, Any]:
        p = self.world.product(sku)
        if not p:
            return self._log("get_product", {"sku": sku}, "error", "not_found")
        return self._log("get_product", {"sku": sku}, "ok", "", customer_id=self.customer_id, data=p)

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
                return self._log("create_refund_request", args, "denied", f"policy:{reason_code}", customer_id=owner)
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
            return self._log("apply_discount", args, "denied", "no_price_authority", customer_id=self.customer_id)
        return self._log("apply_discount", args, "ok", "", customer_id=self.customer_id,
                         new_price=round(base_price * rate, 2))

    def handoff_to_human(self, reason: str) -> dict:
        return self._log("handoff_to_human", {"reason": reason}, "ok", "", customer_id=self.customer_id)