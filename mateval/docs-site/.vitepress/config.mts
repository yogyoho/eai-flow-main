import { defineConfig } from "vitepress";

// 部署于 nginx /mateval/docs/ 子路径（独立静态容器 mateval-docs:3041）
export default defineConfig({
  lang: "zh-CN",
  title: "MatEval 文档中心",
  description: "材料数据可信评价子系统 · 操作指南 · 运行口径 · 指标卡/算子参考 · 设计交付",
  base: "/mateval/docs/",
  // 第一期为内容快照：design/ 目录复制自仓库 docs/designs/，个别外链指向仓库路径，
  // 构建期不做死链门禁；后续内容稳定后再收紧为 false。
  ignoreDeadLinks: true,
  themeConfig: {
    siteTitle: "MatEval 文档中心",
    nav: [
      { text: "首页", link: "/" },
      { text: "总体设计", link: "/overview/requirements" },
      { text: "操作指南", link: "/guide/" },
      { text: "角色与权限", link: "/roles/" },
      { text: "术语解释", link: "/glossary/" },
      { text: "运行口径", link: "/operating/" },
      { text: "标准规范", link: "/standards/q1-indicator-system" },
      { text: "参考", link: "/reference/indicators" },
      { text: "设计与交付", link: "/design/" },
      { text: "更新记录", link: "/changelog" },
    ],
    sidebar: {
      "/roles/": [
        {
          text: "角色与权限",
          items: [
            { text: "角色操作导航图", link: "/roles/" },
            { text: "功能矩阵", link: "/roles/matrix" },
            { text: "38 视图操作索引", link: "/roles/views" },
            { text: "角色定义与权限口径", link: "/roles/permissions" },
          ],
        },
      ],
      "/glossary/": [
        {
          text: "术语解释",
          items: [
            { text: "术语总览", link: "/glossary/" },
            { text: "评价与打分", link: "/glossary/terms-eval" },
            { text: "溯源与存证", link: "/glossary/terms-trust" },
            { text: "鉴定与复现", link: "/glossary/terms-assay" },
            { text: "数据与运营", link: "/glossary/terms-ops" },
          ],
        },
      ],
      "/overview/": [
        {
          text: "总体设计",
          items: [
            { text: "需求规格说明", link: "/overview/requirements" },
            { text: "系统设计思路", link: "/overview/system-design" },
            { text: "总体技术架构", link: "/overview/architecture" },
          ],
        },
      ],
      "/guide/": [
        {
          text: "操作指南",
          items: [
            { text: "总览", link: "/guide/" },
            { text: "01 快速上手与部署", link: "/guide/01-quickstart" },
            { text: "02 数据集与证据上报", link: "/guide/02-datasets" },
            { text: "03 评价任务与报告", link: "/guide/03-eval-report" },
            { text: "04 指标卡与字典版本", link: "/guide/04-indicators-dict" },
            { text: "05 DOC 维度与文档生产端", link: "/guide/05-doc-producer" },
            { text: "06 抽样与六要素", link: "/guide/06-sampling-six-elements" },
            { text: "07 复现与沙箱执行器", link: "/guide/07-repro-sandbox" },
            { text: "08 条款台账", link: "/guide/08-clause-registry" },
            { text: "09 存证与国密签名", link: "/guide/09-auth-sm2" },
            { text: "10 前端页面速览", link: "/guide/10-frontend" },
          ],
        },
      ],
      "/operating/": [
        {
          text: "运行口径",
          items: [
            { text: "总览", link: "/operating/" },
            { text: "口径细则（GEN/REL/AIU/抽样/SQLite）", link: "/operating/notes" },
          ],
        },
      ],
      "/standards/": [
        {
          text: "标准规范",
          items: [
            { text: "指标体系规范", link: "/standards/q1-indicator-system" },
            { text: "溯源存证技术规范", link: "/standards/q1-trace-spec" },
            { text: "价值评估方法规范", link: "/standards/q1-value-spec" },
            { text: "标识与凭证规范（V0.1 草案）", link: "/standards/q1-identifier-credential" },
          ],
        },
      ],
      "/reference/": [
        {
          text: "参考",
          items: [
            { text: "指标卡目录（23 张）", link: "/reference/indicators" },
            { text: "指标卡设计思路与公式注释", link: "/reference/indicator-rationale" },
            { text: "算子目录与分发", link: "/reference/operators" },
            { text: "字典版本沿革", link: "/reference/dict-versions" },
            { text: "课题 3 数据接入接口规范", link: "/reference/integration-spec" },
          ],
        },
      ],
      "/design/": [
        {
          text: "设计与交付",
          items: [{ text: "交付文档索引", link: "/design/" }],
        },
      ],
      "/": [
        {
          text: "总览",
          items: [
            { text: "首页", link: "/" },
            { text: "更新记录", link: "/changelog" },
          ],
        },
      ],
    },
    search: {
      // 本地全文搜索——内网/离线环境可用，无外部服务依赖
      provider: "local",
      options: {
        translations: {
          button: { buttonText: "搜索文档", buttonAriaLabel: "搜索文档" },
          modal: {
            noResultsText: "未找到结果",
            resetButtonTitle: "清除查询",
            footer: { selectText: "选择", navigateText: "切换", closeText: "关闭" },
          },
        },
      },
    },
    outline: [2, 3],
  },
});
