---
layout: home

hero:
  name: MatEval 文档中心
  text: 材料数据可信评价子系统
  tagline: 操作指南 · 运行口径 · 指标卡/算子参考 · 设计交付 — 与代码与种子同源、随版本演进
  actions:
    - theme: brand
      text: 需求规格说明
      link: /overview/requirements
    - theme: alt
      text: 总体技术架构
      link: /overview/architecture
    - theme: alt
      text: 快速上手
      link: /guide/01-quickstart

features:
  - title: 📐 总体设计
    details: 我要看系统要做什么、为什么这样设计、怎么部署——需求规格、设计思路、技术架构三份总纲。
    link: /overview/requirements
    icon: 📐
  - title: 🧭 业务操作
    details: 我是数据管理员/评价发起人——数据集登记、证据上报、评价发起、报告判读、复核发布，从操作指南开始。
    link: /guide/
    icon: 🧭
  - title: 👥 角色与权限
    details: 我是新人，不知道该点哪里——功能矩阵、角色操作导航、38 个视图逐条索引、权限口径。
    link: /roles/
    icon: 👥
  - title: 📖 术语解释
    details: 指标卡、字典、Merkle 树、三态、N/A、门控这些词到底是什么意思，大白话逐个讲清。
    link: /glossary/
    icon: 📖
  - title: ⚙️ 运行口径
    details: 我要弄懂判定为什么是这个数——GEN 检测器、REL 快照扫描、AIU 卡片口径、抽样与 SQLite 并写的细则。
    link: /operating/
    icon: ⚙️
  - title: 📇 指标参考
    details: 我要核对指标口径——23 张指标卡（原型 P-18）、算子目录与 operator_id 分发、字典版本沿革（2026.11.1 → 2026.12.5）。
    link: /reference/indicators
    icon: 📇
  - title: 🗂️ 设计交付
    details: 我要追源头——每轮交付的契约与落地记录（指标卡收敛、DOC 生产端 P1/P2、SM2/TSA 方案等）。
    link: /design/
    icon: 🗂️
---

## 六维指标体系（一图速览）

| 维度 | 卡数 | 评什么 | 报告中的位置 |
| --- | :-: | --- | --- |
| TRU 溯源可信 | 6 | 血缘 / 凭证 / 存证 / 指纹 / 资质 | `dim_scores.TRU`（加权） |
| GEN 生成合规 | 3 | 声明完备 / 透明度 / 声明一致性 | `dim_scores.GEN`（加权） |
| REL 可靠性 | 6 | 规则 / 参考值 / 一致性 / 离群 / 单位 / 关键字段 | `dim_scores.REL`（加权） |
| REP 复现性 | 3 | 环境一致 / 要素完备 / 成功率 | `dim_scores.REP`（加权） |
| AIU 可用性 | 3 | 生成检测 / 标注质量 / 三类证据一致性 | `dim_scores.AIU`（加权） |
| DOC 文档门槛 | 2 | 基本信息项齐备 / 内容特征文档 | `doc_score`（**不参与加权**，< 0.60 报告受限） |

五维权重和为 1；DOC 是报告级门槛维度。字典现行版本 **2026.12.5**，历史字典发布即冻结、按任务锁定复算。
