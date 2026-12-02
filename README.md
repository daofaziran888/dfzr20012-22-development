# 合同风险条款审查台

法务、业务人员和签约方在审查台中对合同条款进行文本比对、风险提示和条款修正，系统基于本地规则匹配识别常见条款陷阱并提供替换建议。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 合同登记 | `contract` | 合同 | 合同名称、签约主体、合同金额 |
| 条款扫描 | `clause_scanner` | 扫描报告 | 被扫合同、扫描范围、扫描结果 |
| 风险记录 | `risk_entry` | 风险条目 | 风险类型、涉及条款、严重程度 |
| 修正建议 | `replacement` | 建议条目 | 原文摘录、风险说明、修正方案 |
| 审查规则 | `rule_set` | 规则 | 规则名称、适用情形、触发条件 |
| 模板管理 | `template` | 模板 | 模板名称、合同类型、版本号 |
| 版本比对 | `compare` | 比对记录 | 基准版本、对比版本、差异数量 |
| 审批流程 | `approval` | 审批节点 | 审批人、审批意见、审批时间 |
| 签章管理 | `stamp` | 签章记录 | 签章类型、用章时间、用章人员 |
| 签约方信息 | `party_info` | 签约方 | 主体名称、统一代码、法定代表人 |
| 归档记录 | `archive` | 归档 | 归档分类、保存位置、保管期限 |
| 到期提醒 | `expiry` | 提醒记录 | 关联合同、到期性质、提醒日期 |
| 条款冲突 | `conflict` | 冲突记录 | 冲突条款、冲突根源、协商方案 |
| 补充协议 | `amendment` | 补充协议 | 原始合同、补充内容、签署日期 |
| 争议案件 | `dispute` | 案件 | 案由、涉案合同、标的金额 |
| 风险统计 | `statistics` | 统计报告 | 统计周期、合同总数、风险合同数 |
| 外聘意见 | `external_opinion` | 意见书 | 律所名称、出具日期、法律意见 |
| 案例库 | `knowledge` | 案例 | 案例名称、案由分类、裁判结果 |

## 案例复核回执（案例库批量核验）

案例库没有对多条待收录案例的批量核验入口，复核回执补上这一环：
法务在一个批量请求里核对不同案例原文，修正建议按回执关联获准引用的具体论点。

- 后端：`app/services/knowledge_review.py`（复核逻辑）、`app/services/judgment_registry.py`
  （实际裁判原文版本登记表）、`app/routers/knowledge_review.py`（接口）。
- 前端：`frontend/src/views/KnowledgeReviewPanel.vue`，挂在案例库页面顶部。

规则：

- 同一裁判的多份转录只算 **一个独立依据**，建议按裁判归并，转录出处单列。
- 可引用段必须逐字落在实际裁判原文的某一版（登记版本或本次上传的原文快照），
  回执记 `实际原文版本` 与 `来源摘要`；找不到就整条判“核验不通过”。
- 来源附件读不到的案例标 **待补证**：不收录、不作建议依据，回执逐条保留结果。
- 同一批次重复提交按批次编号幂等返回原回执，不新增尝试、不重复收录。
- 相反结论按结论极性识别并同时保留，不能以接收先后取舍；两者都可引用时，
  建议必须逐条写明适用情形，否则不能送审。
- 修正建议的每个引用段都带 `回执 + 复核次数 + 案例 + 论点` 出处，
  送审只能使用回执中核验通过、且不在待补证案例里的段落。

接口：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/api/knowledge/review/demo` | 示例批次（A01/A02 同裁判转录、A03 相反结论、A02 附件不可读） |
| `POST` | `/api/knowledge/review/batches` | 提交批量复核；带 `receipt_id` 等同重试 |
| `GET` | `/api/knowledge/review/{receipt_id}` | 回执及全部逐条结果 |
| `POST` | `/api/knowledge/review/{receipt_id}/retry` | 补齐附件后用原回执重试 |
| `GET` | `/api/knowledge/review/{receipt_id}/attempts` | 对比每次建议采用了哪一组案例 |
| `POST` | `/api/knowledge/review/{receipt_id}/suggestions/{id}/submit` | 送审有依据的修正段 |

界面操作顺序：载入示例批次 → 提交批量复核（得到第 1 次建议，A02 待补证）
→ 点“补齐 A02 附件后用原回执重试”（第 2 次建议，采用 A01/A02/A03）
→ 在“按复核次数对比”里核对两次建议分别采用的案例。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
