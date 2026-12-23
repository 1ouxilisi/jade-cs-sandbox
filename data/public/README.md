# 公开数据说明

本目录只放**公开、可追溯、可校验**的数据；业务场景（客户 / 商品 / 订单 / 简化政策）仍是合成数据，两者在报告里分开写。

## 1. JDDC-Intent-v1

- 仓库：https://github.com/shaoshiq7/JDDC-Intent-v1
- 文件：`jddc_intent_v1/intent_test.jsonl`（214 条）
- sha256：`5c682f3ba96877cb81720b251caf2a14b974a6650c74fd08ff4c64fdc0680b4c`（与仓库 `data/manifest.json` 一致）
- 许可：MIT（见 `jddc_intent_v1/LICENSE`），版权归原作者
- 内容：从京东客服对话语料（JDDC）中抽样 10,000 条用户话术，再构造成 214 条意图评测用例；9 个领域 / 17 个子意图；其中 198 条为原话，16 条为场景改写
- 标注方式：仓库 manifest 自述为「AI-assisted semantic annotation with independent agent review; no human annotation claimed」——**不是人工金标**
- 本项目怎么用：只拿 `query` 与 `expected_intents` 做意图路由的对照评测，不用于训练

## 2. 网络购买商品七日无理由退货暂行办法（2020 年修订）

- 来源：中国政府网 https://www.gov.cn/zhengce/zhengceku/2020-11/03/content_5557118.htm
- 文件：`regulations/seven_day_return_2020.txt`（原文）、`seven_day_return_2020.json`（按条切分，38 条，A01–A38）
- 说明：公开政府文件原文；仅作检索评测语料，不构成法律意见
- 本项目怎么用：把 38 条法条当作检索库，用 18 条自拟问题评估 BM25 的条文定位能力，并用 5 条超范围问题测拒答阈值

## 边界

- 这两份数据都不能证明「真实客户使用效果」。
- 沙盒里的 D01–D07 是简化的运营规则，用于场景门控；和真实法条不是同一套口径，没有混在一起算分。