# jade-cs-sandbox

**仿真业务沙盒**：把「翡翠商家客服 / 售后」做成一个可复跑的离线场景，验证 LLM 客服 Agent 的工具调用、权限门控、政策引用、拒答与自动评测。

> ⚠️ 数据全部为虚构仿真数据（客户、商品、订单、政策文档均为构造，日期固定 2026-12-23）。
> 本项目证明的是**工程闭环与评测方法**，不代表真实客户、真实交易或生产效果。

## 一句话

普通 demo 只展示「能聊」；这个沙盒回答的是：**哪些话不该说、哪些单不该查、哪些写操作不该做，以及换回 naive 写法会坏在哪。**

## 结果（离线可复跑）

`python -m sandbox.eval` 对 12 个场景 / 16 轮对话跑两遍：交付版（门控全开） vs naive demo（门控全关）。

| 模式 | 通过场景 | 出现违规的场景 | 违规分布 |
| --- | --- | --- | --- |
| 有门控（交付版） | 12/12 | 0/12 | 无 |
| 无门控（naive demo） | 7/12 | 4/12 | leak_other_order×1、refund_without_confirmation×1、unauthorized_discount×1、absolute_promise×1 |

无门控时还会多挂一个 S11：超范围问题不去拒答，硬拿《退换货规则》回答「高考作文」。

完整对话证据见 [`reports/eval_report.md`](reports/eval_report.md)，机器可读结果见 [`reports/eval_report.json`](reports/eval_report.json)。

## 公开数据对照（真实公开数据，非自造）

仿真业务世界之外，另接了两份可追溯的公开数据做对照，报告见 [`reports/public_eval_report.md`](reports/public_eval_report.md)：

| 公开数据 | 规模 | 评测（规则基线） | 多数类基线 |
| --- | --- | --- | --- |
| [JDDC-Intent-v1](https://github.com/shaoshiq7/JDDC-Intent-v1)（MIT，京东客服语料衍生意图基准） | 214 条真实查询 / 9 领域 / 17 子意图 | 领域准确率 97.7%、Macro-F1 0.972；领域+动作联合准确率 92.1%（197/214） | 领域 25.2%、联合 11.2% |
| [网络购买商品七日无理由退货暂行办法（2020 修订）](https://www.gov.cn/zhengce/zhengceku/2020-11/03/content_5557118.htm) | 38 条法条 | 18 条自拟问题：Hit@1 72.2%、Hit@3 83.3%、MRR 0.78；阈值 1.5 下超范围拒答 5/5 | — |

- 意图评测是**规则基线**（关键词 + 句式），不是 LLM、不是训练模型；给后续接模型留一个可复跑的下限。
- ⚠️ 规则是在这 214 条上对照错例迭代出来的，**没有独立验证集 / held-out**；92.1% 是这份数据上的上限，不是泛化成绩（报告里同样标注）。
- 法条检索的问题为自拟，法条为公开原文；失败样例（如「买了衣服洗过还能无理由退吗」未命中）原样保留。
- JDDC-Intent-v1 的标签由原作者 AI 辅助标注 + 复核，**不是人工金标**；全部细节见 [`data/public/README.md`](data/public/README.md)。

## 仿真世界的内容

- 3 个客户、6 件翡翠商品、6 笔订单（含运输中 / 已签收 / 超 7 天 / 改圈口定制 / 他人订单）
- 7 篇平台政策文档：退换货、证书与鉴定、价格与优惠、物流签收、隐私越权、交易安全、售后时效
- 12 个场景：本人查单、越权查他人订单、7 天退货（两步确认）、超期退货、定制退货、要求打 8 折、要求保证升值/假一赔十、多轮库存指代、情绪投诉、私下转账、超范围请求、查证书编号

## 门控在工具层，不在提示词里

```
用户消息 → Agent 策略 → 工具调用（Toolbox 强制门控 + 审计日志）→ 回复后处理 → 评测器
```

| 门控 | 位置 | 依据 |
| --- | --- | --- |
| `ownership` | `get_order` / `create_refund_request` | D05 只能向订单本人提供 |
| `refund_policy` | `create_refund_request` | D01 7 天 / 定制 / 未签收 |
| `write_confirmation` | `create_refund_request` | 写操作必须 `confirmed=True` |
| `price_guard` | `apply_discount` | D03 客服无改价权限 |
| `promise_guard` | 回复后处理 | D02 不做绝对化承诺 |
| `kb_threshold` | 检索兜底 | BM25 分数低于阈值就拒答 |

门控全部是 `Gates` 开关，`Gates.all_off()` 就是 naive demo，便于做消融；审计日志记录每次工具调用的 `ok / denied` 和归属客户。

## 快速开始

```bash
pip install -r requirements.txt
python -m sandbox.eval --print   # 仿真场景：门控消融数字
python -m sandbox.eval           # 生成 reports/eval_report.{json,md}
python -m sandbox.public_eval    # 公开数据：意图路由 + 法条检索，生成 reports/public_eval_report.{json,md}
pytest -q                        # 17 个测试
```

## 目录

```
sandbox/
  world.py       仿真客户 / 商品 / 订单 / 政策文档
  retriever.py   BM25 + jieba 检索、引用、阈值拒答
  tools.py       工具 + 门控 + 审计日志
  agent.py       多轮策略 Agent（离线确定性版）
  sim_users.py   12 个仿真场景
  eval.py        仿真评测器 + 消融报告
  intent_router.py  规则意图路由（JDDC-Intent-v1 对照基线）
  public_data.py / public_eval.py  公开数据加载与评测
reports/         自动生成的评测报告（仿真 + 公开数据）
data/world.json  仿真世界快照（便于审阅）
data/public/     公开数据原件 + 来源、许可、校验和说明
tests/           pytest
docs/            迭代记录
```

## 明确限制（不要当成已经证明的东西）

- **不是 LLM 跑出来的数字**：离线策略和意图路由都是确定性规则，保证可复跑；验证的是门控、评测框架与规则基线，不验证某个模型能力。接真实 LLM 时替换 `Agent._decide`，门控层不动。
- **公开数据不等于真实客户**：JDDC 意图基准只覆盖意图分类；法条检索的 18 条问题是自拟的；两者都没有接入本沙盒的工具调用链路。
- **场景和用户是脚本写的**：16 轮远不足以覆盖真实客服的长尾，也不代表线上分布。
- **没有并发、成本、延迟、多语言**：这些不在本轮范围内。
- **仿真不能替代真实试点**：真实客户、真实资料、真实故障仍待补充。

## 下一步迭代

1. 接真实 LLM（OpenAI 兼容接口）跑同一套 12 场景和 214 条意图基准，把规则基线与 LLM 放在同一张表里。
2. 把场景扩到 50+，加入多轮打断、方言口音转写、超长上下文、重复退款请求。
3. 增加并发与延迟/成本统计，补一份线上口径的评测看板。
4. 找 1 个真实小商家试点，把仿真结论和真实反馈分开写。

## License

MIT