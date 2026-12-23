# 公开数据评测报告

> 本报告分两部分：意图路由用 JDDC-Intent-v1 公开基准（第三方数据）；条文检索用《网络购买商品七日无理由退货暂行办法》公开原文。
> 两者都不是真实客户数据；条文检索的问题为自拟，只有法条原文是公开真实文本。

## 1. 意图路由（JDDC-Intent-v1）

- 数据：214 条来自京东客服语料（JDDC）的真实用户查询，9 个领域 / 17 个子意图；MIT 许可；标注方式为 AI 辅助标注 + 复核，非人工标注。
- 文件校验：sha256 `5c682f3ba96877cb81720b251caf2a14b974a6650c74fd08ff4c64fdc0680b4c`
- 方法：规则基线（关键词 + 句式），非 LLM、非训练模型。
- ⚠️ **调参泄漏**：这些规则是在这 214 条上对照错例迭代出来的，没有留出独立验证集或 held-out；92.1% 应视为这份数据上的上限，不是泛化成绩。

| 指标 | 规则基线 | 多数类基线 |
| --- | --- | --- |
| 领域准确率 | 97.7% | 25.2%（全猜 ORDER） |
| 领域 Macro-F1 | 0.972 | — |
| 领域+动作联合准确率 | 92.1%（197/214） | 11.2%（全猜 LOGISTICS/QUERY） |
| 动作准确率 | 93.0% | — |

分领域：

| 领域 | 条数 | 领域准确率 | 联合准确率 |
| --- | --- | --- | --- |
| ACCOUNT | 14 | 85.7% | 11/14 |
| AFTER_SALES | 44 | 100.0% | 33/44 |
| CART | 10 | 100.0% | 10/10 |
| COMPLAINT | 8 | 100.0% | 8/8 |
| LOGISTICS | 24 | 100.0% | 24/24 |
| ORDER | 54 | 98.1% | 53/54 |
| PAYMENT | 20 | 90.0% | 18/20 |
| POLICY | 20 | 100.0% | 20/20 |
| PRODUCT | 20 | 100.0% | 20/20 |

错误样例（全部 17 条）：

- gold `ORDER/CANCEL` → pred `PAYMENT/QUERY`：请将这个货到付款的订单取消了，我在线支付买了一个
- gold `ACCOUNT/MODIFY` → pred `PAYMENT/QUERY`：我的支付密码不记得，然后我点忘记密码，一直显示要我输银行卡号，可那个银行卡我早没用销卡了
- gold `AFTER_SALES/CONSULT` → pred `AFTER_SALES/APPLY`：没有收到商品怎么售后申请
- gold `AFTER_SALES/APPLY` → pred `AFTER_SALES/QUERY`：我东西也没有拆封，我需要退货
- gold `AFTER_SALES/APPLY` → pred `AFTER_SALES/QUERY`：我能重新拍一件然后这一件给我办退货吗?
- gold `AFTER_SALES/CONSULT` → pred `AFTER_SALES/APPLY`：我京东买的[姓名x]之家今天刚确认收获怎么没有退换货的选项
- gold `AFTER_SALES/CONSULT` → pred `AFTER_SALES/APPLY`：那我要怎么样才能联系到售后部了
- gold `PAYMENT/QUERY` → pred `LOGISTICS/QUERY`：你好，我想问下我付款是白条付的，后面退货后退款退到哪去了
- gold `ACCOUNT/QUERY` → pred `ACCOUNT/MODIFY`：E卡怎么绑定不了呢
- gold `AFTER_SALES/CONSULT` → pred `AFTER_SALES/APPLY`：该怎么处理，是我收了后申请退货还是快递员直接操作
- gold `PAYMENT/QUERY` → pred `LOGISTICS/QUERY`：订单显示已取消，钱什么时候返回?微信支付返回到哪里
- gold `AFTER_SALES/CONSULT` → pred `AFTER_SALES/APPLY`：这件衣服我想退货 怎么没有申请售后的按钮呀?
- gold `AFTER_SALES/CONSULT` → pred `AFTER_SALES/APPLY`：怎么再申请售后服务单?
- gold `AFTER_SALES/CONSULT` → pred `AFTER_SALES/APPLY`：怎么我的退货申请还没有处理呢
- gold `AFTER_SALES/APPLY` → pred `AFTER_SALES/QUERY`：这个录音笔有质量问题，我需要退货，亲

## 2. 条文检索（七日无理由退货暂行办法）

- 语料：网络购买商品七日无理由退货暂行办法（2020年修订），共 38 条，来源 https://www.gov.cn/zhengce/zhengceku/2020-11/03/content_5557118.htm
- 评测：18 条自拟问题（gold 为条文号）+ 5 条超范围问题；BM25 + jieba；拒答阈值 1.5。

| 指标 | 结果 |
| --- | --- |
| Hit@1 | 72.2% |
| Hit@3 | 83.3% |
| MRR | 0.780 |
| 超范围拒答 | 5/5 |
| 域内误拒 | 1/18 |

未命中 Top-1 的问题：

- 哪些商品不适用七日无理由退货？（gold 第六条，rank 3，top3 ['第五条', '第三十五条', '第六条']）
- 定制的商品能七天无理由退货吗？（gold 第六条，rank None，top3 ['第五条', '第十一条', '第十条']）
- 退回商品后多久退款？（gold 第十三条，rank 5，top3 ['第十八条', '第十六条', '第十一条']）
- 退货的价款按什么算？（gold 第十七条，rank 2，top3 ['第十条', '第十七条', '第十二条']）
- 买了衣服洗过还能无理由退吗？（gold 第九条，rank None，top3 ['第一条', '第二条', '第三条']）

## 口径与限制

- 意图路由规则在 214 条测试集上迭代过（无 held-out），92.1% 偏乐观；它只能证明「规则可做到这个水平」，不能证明泛化。
- 意图标签来自第三方标注方案（AI 辅助 + 复核），不是人工金标；它反映的是该数据集的分类口径。
- 条文检索的问题是自拟的 18 条，覆盖面小；Hit@1 未到 100%，失败样例原样保留。
- 规则基线和检索都不代表 LLM 能力；它们给后续接模型留一个可复跑的下限。
