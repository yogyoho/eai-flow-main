# MatEval P-16 复现要素契约（design-first）

- 依据：`mateval/design/课题1_页面UI原型设计.md` P-16 只给出模板化表单与完备率方向，未定义模板标识、动态必填项和快照列表接口。
- 原则：通用八要素保持既有口径；模板专属要素是追加必填项，不替换通用八要素；完备率不足只提示不可评，不伪造通过。

## 1. 模板

| `template_ref` | 通用八要素 | 快照元数据 | 模板专属必填项 |
| --- | --- | --- | --- |
| `general@1.0` | 全部 8 项 | 全部 8 项 | 无 |
| `vasp@2.1` | 全部 8 项 | 全部 8 项 | `vasp_encut`、`vasp_kpoints`、`vasp_pseudopotential`、`vasp_ediff`、`vasp_imaginary_frequency`、`vasp_command` |
| `qe@1.4` | 全部 8 项 | 全部 8 项 | `qe_ecutwfc`、`qe_ecutrho`、`qe_kpoints`、`qe_pseudopotential`、`qe_conv_thr`、`qe_command` |

必填项合计：通用模板 16 项（通用八要素 + 元数据，对齐原型 P-16「必填项 16 项（通用八要素 + 元数据）」），VASP / QE 模板 22 项（再追加 6 项模板专属）。

通用八要素沿用 `EIGHT_ELEMENTS`：`composition / process_parameters / test_standard / instrument_calibration / scripts_code / random_seed / software_versions / data_snapshot`。

### 1.1 快照元数据（8 项，`SNAPSHOT_METADATA`）

| key | 名称 | 来源 |
| --- | --- | --- |
| `meta_dataset_id` | 数据集标识 | 服务端取 `body.dataset_id` |
| `meta_dataset_fingerprint` | 数据集指纹 | 服务端取 `ds.current_fingerprint` |
| `meta_template_ref` | 模板标识 | 服务端取 `body.template_ref` |
| `meta_data_class` | 数据密级 | 服务端取 `ds.data_class` |
| `meta_bundle_fingerprint` | 要素包指纹 | 服务端按数据集 + 模板 + 要素内容计算 |
| `meta_owner` | 登记人 | 服务端取会话 `username`（缺省 `user_id`） |
| `meta_image_ref` | 环境镜像 | 客户端 `image_ref`（可空） |
| `meta_env_uri` | 环境说明 URI | 客户端 `env_uri`（可空） |

- 前 6 项随成功提交必然成立（`present=true`），后 2 项由填报人补充，缺失如实计 `present=false`。
- 客户端提交的同名 `meta_*` 键一律被服务端事实覆盖（不采信客户端断言），且不计入要素包指纹材料（同一内容重复提交仍 409）。
- `required = 通用八要素 + 快照元数据 + 模板专属必填项`。

## 2. 完备率

- `required = 通用八要素 + 快照元数据 + 模板专属必填项`（16 / 22 / 22 项）。
- `present = required 中 elements[key].present=true` 的项。
- `completeness = len(present) / len(required)`，保留 4 位小数。
- 模板专属 `*_command` 为关键项：缺失时 `completeness = min(completeness, 0.59)`，页面提示“执行命令缺失，REP 可能不可评”。
- 通用模板不启用命令关键项规则。
- `missing_elements` 返回按 required 顺序的缺失 key。

## 3. 存储与接口

- `mev_repro_snapshot.template_ref text NULL`（0012 迁移；历史行 NULL 视为 `general@1.0`）。
- `elements` 存 `required` 全量键（含 8 个 `meta_*`，由服务端回填），每个 key 存 `{present, uri, fingerprint, note, value}`；`value` 为本契约新增可选字段（模板参数值/命令）。
- 登记于元数据口径之前的历史快照保留登记时的 `completeness/missing_elements`；`GET .../completeness` 的 `required_elements` 与 `present_elements` 按新口径回填元数据（`missing_elements` 仍为冻结值）。
- `POST /api/v1/repro/snapshots` 请求新增 `template_ref`，默认 `general@1.0`。
- 新增 `GET /api/v1/repro/snapshots?dataset_id=&page=&page_size=`（`mateval:read`），返回快照列表：`snapshot_id/dataset_id/template_ref/completeness/missing_elements/created_at`。
- `GET /api/v1/repro/snapshots/{id}/completeness` 增加 `template_ref`、`required_elements`。
- 不修改 `mev_repro_task`；任务按快照完备率阈值判断，VASP/QE 模板缺命令时会被阈值拦截。

## 4. 页面

- 路由 `/repro/elements`（可靠性复现组），从复现任务页/数据集详情进入。
- 模板 Tab：通用（16 项）/ VASP（22 项）/ QE（22 项），徽标为“通用八要素 + 快照元数据 + 模板专属”合计。
- 快照元数据卡：8 项逐条列出，前 6 项只读展示服务端回填口径，环境镜像 / 环境说明 URI 可填。
- 通用八要素表格：present 开关、value/uri/fingerprint/note。
- 模板专属字段：VASP/QE 动态显示；命令字段必填提示。
- 实时完备率（与服务端同口径）与服务端返回值对账。
- 最近快照列表：模板、完备率、缺失项、时间；点击可回填表单。
- 提交后显示 snapshot_id，并可跳转复现任务页发起任务。
