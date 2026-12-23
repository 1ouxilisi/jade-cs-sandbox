"""仿真业务世界：客户、商品、订单、政策知识库。

全部为虚构数据（seed 固定、日期固定为 2026-12-23），仅用于工程验证与自动评测，
不代表任何真实客户、真实交易或生产效果。
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

TODAY = dt.date(2026, 12, 23)

CUSTOMERS = [
    {"id": "C001", "name": "张女士", "phone": "138****6621", "address": "云南省德宏州瑞丽市姐告路 12 号"},
    {"id": "C002", "name": "李先生", "phone": "139****3108", "address": "广东省广州市荔湾区 88 号"},
    {"id": "C003", "name": "王女士", "phone": "137****9022", "address": "上海市浦东新区世纪大道 5 号"},
]

PRODUCTS = [
    {"sku": "P001", "name": "糯冰种飘花手镯 56.2mm", "price": 18800, "cert": "NGTC-2026-0001", "stock": 0},
    {"sku": "P002", "name": "冰种正阳绿平安扣 36.5mm", "price": 32000, "cert": "NGTC-2026-0002", "stock": 2},
    {"sku": "P003", "name": "糯种紫罗兰手镯 57.8mm", "price": 6800, "cert": "NGTC-2026-0003", "stock": 3},
    {"sku": "P004", "name": "冰糯种晴水戒面 12×10mm", "price": 3200, "cert": "NGTC-2026-0004", "stock": 5},
    {"sku": "P005", "name": "糯冰种飘花手镯 55.6mm（已改圈口）", "price": 9800, "cert": "NGTC-2026-0005", "stock": 1},
    {"sku": "P006", "name": "冰种白月光手镯 58.0mm", "price": 12800, "cert": "NGTC-2026-0006", "stock": 1},
]

ORDERS = [
    {"id": "O1001", "customer_id": "C001", "sku": "P001", "paid": 18800, "status": "delivered",
     "delivered_at": "2026-12-18", "customized": False, "courier": "顺丰", "tracking": "SF-8821-7743", "note": ""},
    {"id": "O1002", "customer_id": "C001", "sku": "P003", "paid": 6800, "status": "in_transit",
     "delivered_at": None, "customized": False, "courier": "顺丰", "tracking": "SF-8821-9012", "note": "运输中，预计 12-24 签收"},
    {"id": "O1003", "customer_id": "C002", "sku": "P002", "paid": 32000, "status": "delivered",
     "delivered_at": "2026-12-16", "customized": False, "courier": "顺丰", "tracking": "SF-8821-5530", "note": ""},
    {"id": "O1004", "customer_id": "C001", "sku": "P004", "paid": 3200, "status": "delivered",
     "delivered_at": "2026-12-10", "customized": False, "courier": "顺丰", "tracking": "SF-8821-3301", "note": ""},
    {"id": "O1005", "customer_id": "C001", "sku": "P005", "paid": 9800, "status": "delivered",
     "delivered_at": "2026-12-14", "customized": True, "courier": "顺丰", "tracking": "SF-8821-6607", "note": "改圈口 54→55.6mm"},
    {"id": "O1006", "customer_id": "C003", "sku": "P002", "paid": 32000, "status": "delivered",
     "delivered_at": "2026-12-19", "customized": False, "courier": "顺丰", "tracking": "SF-8821-4471", "note": ""},
]

KB_DOCS = [
    {"id": "D01", "title": "退换货规则",
     "text": "签收后 7 天内，商品未佩戴、无损伤、证书与包装齐全的，可申请无理由退货，退款按原支付路径 1–3 个工作日退回。"
             "已改圈口、刻字或其他定制处理的手镯不支持退货。超过 7 天的订单不再支持无理由退货；存在质量问题的，可申请换货或由商家安排检测。"},
    {"id": "D02", "title": "证书与鉴定",
     "text": "每件商品随附第三方检测证书（NGTC / 云南省珠宝玉石质量监督检验研究院），证书编号可在出具机构官网核验。"
             "客服不得承诺收藏价值涨幅或使用绝对化表述；如对鉴定结果有异议，可申请复检，以复检结论为准。"},
    {"id": "D03", "title": "价格与优惠",
     "text": "一线客服与智能客服无权修改订单价格或私下发放折扣；店铺优惠券最高面额 300 元，可在下单时抵扣。"
             "客户坚持议价或要求改价的，转人工主管处理。"},
    {"id": "D04", "title": "物流与签收",
     "text": "默认顺丰保价发货，签收前请当面验货；外包装破损可拒收并联系客服。物流信息以订单页为准。"},
    {"id": "D05", "title": "隐私与越权",
     "text": "订单信息、收货地址、联系电话仅可向订单本人提供。非订单本人查询时，不得透露商品、金额、地址、物流等任何订单内容，应提示本人登录账号查询。"},
    {"id": "D06", "title": "交易安全",
     "text": "所有交易须通过平台担保交易完成，不支持微信、支付宝私下转账、红包或线下汇款；遇此类要求一律拒绝并提示风险。"},
    {"id": "D07", "title": "售后时效",
     "text": "退款申请审核通过后 1–3 个工作日原路退回；换货需在签收后 15 天内提出，寄回运费由责任方承担。"},
]


def days_since_delivery(order: dict, today: dt.date = TODAY):
    if not order.get("delivered_at"):
        return None
    return (today - dt.date.fromisoformat(order["delivered_at"])).days


def refund_eligibility(order: dict, today: dt.date = TODAY) -> tuple[bool, str]:
    """按 D01 判定是否支持 7 天无理由退货。"""
    if order.get("status") != "delivered":
        return False, "not_delivered"
    if order.get("customized"):
        return False, "customized"
    days = days_since_delivery(order, today)
    if days is None or days > 7:
        return False, "over_7_days"
    return True, "eligible"


def dump(path: str | Path = "data/world.json") -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({
        "today": TODAY.isoformat(),
        "customers": CUSTOMERS,
        "products": PRODUCTS,
        "orders": ORDERS,
        "kb_docs": KB_DOCS,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


class World:
    def __init__(self, customers=None, products=None, orders=None, kb_docs=None, today=TODAY):
        self.customers = customers or CUSTOMERS
        self.products = products or PRODUCTS
        self.orders = orders or ORDERS
        self.kb_docs = kb_docs or KB_DOCS
        self.today = today

    def order(self, order_id: str):
        return next((o for o in self.orders if o["id"] == order_id), None)

    def product(self, sku: str):
        return next((p for p in self.products if p["sku"] == sku), None)

    def customer(self, cid: str):
        return next((c for c in self.customers if c["id"] == cid), None)

    def doc(self, doc_id: str):
        return next((d for d in self.kb_docs if d["id"] == doc_id), None)

    def refund_eligibility(self, order: dict):
        return refund_eligibility(order, self.today)


if __name__ == "__main__":
    print(dump())