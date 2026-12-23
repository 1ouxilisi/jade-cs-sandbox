from sandbox.intent_router import classify, evaluate_intents
from sandbox.public_data import (JDDC_INTENT_PATH, JDDC_INTENT_SHA256, REGULATION_PATH,
                                 load_jddc_intent, load_regulation, sha256_file)
from sandbox.public_eval import eval_clauses


def test_public_data_checksums_and_counts():
    assert sha256_file(JDDC_INTENT_PATH) == JDDC_INTENT_SHA256
    rows = load_jddc_intent()
    assert len(rows) == 214
    reg = load_regulation()
    assert reg["article_count"] == 38 == len(reg["articles"])
    assert reg["articles"][0]["label"] == "第一条"
    assert reg["articles"][-1]["label"] == "第三十八条"
    assert REGULATION_PATH.exists()


def test_intent_router_spot_checks():
    assert classify("麻烦帮我取消这个订单") == ("ORDER", "CANCEL")
    assert classify("开发票是原价还是优惠后的") == ("POLICY", "CONSULT")
    assert classify("零食那个有货呗?") == ("PRODUCT", "QUERY")


def test_intent_router_beats_majority_baseline():
    r = evaluate_intents(load_jddc_intent())
    assert r["primary_accuracy"] >= 0.95
    assert r["joint_accuracy"] >= 0.90
    assert r["primary_accuracy"] > r["majority_domain_baseline"]["accuracy"] * 3
    assert r["joint_accuracy"] > r["majority_joint_baseline"]["accuracy"] * 5
    assert r["error_count"] == r["n"] - round(r["joint_accuracy"] * r["n"])


def test_regulation_retrieval():
    c = eval_clauses()
    assert c["article_count"] == 38
    assert c["hit@1"] >= 0.70
    assert c["hit@3"] >= 0.80
    assert c["mrr"] >= 0.75
    assert c["out_of_scope_refused"] == "5/5"
    # 失败样例必须保留，不能为了好看删数据
    assert any("洗过" in m["query"] for m in c["misses"])