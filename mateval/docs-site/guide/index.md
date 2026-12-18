# 操作指南总览

先看总体设计：[需求规格说明](/overview/requirements)（做什么）·
[系统设计思路](/overview/system-design)（为什么）·
[总体技术架构](/overview/architecture)（怎么摆）。

按角色找入口：

| 我想…… | 去哪 |
| --- | --- |
| 把系统跑起来（本地 / Docker） | [01 快速上手与部署](01-quickstart) |
| 登记数据集、上传样本面 / 说明文档 | [02 数据集与证据上报](02-datasets) |
| 发起评价、读懂报告分数与等级 | [03 评价任务与报告](03-eval-report) |
| 弄懂 23 张指标卡、字典怎么升版本 | [04 指标卡与字典版本](04-indicators-dict) |
| 让 DOC 维度可评（模板 / OCR+LLM） | [05 DOC 维度与文档生产端](05-doc-producer) |
| 配抽样方案、过六要素关 | [06 抽样与六要素](06-sampling-six-elements) |
| 跑复现、管沙箱执行器 | [07 复现与沙箱执行器](07-repro-sandbox) |
| 把标准条款挂到指标上 | [08 条款台账](08-clause-registry) |
| 配签名算法（Ed25519 / SM2） | [09 存证与国密签名](09-auth-sm2) |
| 查页面入口 | [10 前端页面速览](10-frontend) |

判定细节为什么是这个数 → [运行口径](/operating/)；指标/算子/字典 → [参考](/reference/indicators)；
每轮交付的契约与落地记录 → [设计与交付](/design/)。
