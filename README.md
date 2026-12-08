# 国自然立项分析工作台

首次安装在 Windows 上双击 `安装工作台.cmd`，需要 Python 和网络。安装后双击 `打开工作台.cmd`，或访问 [本机工作台](http://127.0.0.1:8765/)。同一份 SQLite 数据通过网页、命令行和 HTTP API 查询，文件保存在 `data/nsfc.sqlite3`。工具只监听本机地址。

在 Codex 中打开项目根目录并提出「请按 AGENTS.md 安装并部署这个工作台」，即可按仓库内的步骤安装和验收。下载 ZIP、换账号和迁移用户数据库的步骤见 [部署说明](DEPLOY.md)。

## 上游项目与致谢

本工作台参考并接入了以下四个公开项目，感谢各项目作者。工作台提供统一的数据导入与去重，保留来源，并用网页、命令行和 HTTP API 支持按主题、机构、负责人和课题组查询。

| 上游 | 可复用的部分 | 本地接入 |
|---|---|---|
| [Tsai1993/Fund](https://github.com/Tsai1993/Fund) | 项目级历史 CSV | 安装导入 17,925 条有批准号的历史记录。项目开始年份覆盖 1992–2018 年。原表无批准年度、摘要和申请代码。 |
| [suqingdong/nsfc](https://github.com/suqingdong/nsfc) | 离线查询、`project` 表及 XLSX 格式 | 安装导入 85 条 2019 年 C0501 示例，并接通原版离线查询子命令。也可导入已有的同结构 SQLite 文件。 |
| [xunge/NSFC-DMS](https://github.com/xunge/NSFC-DMS) | 项目数据模型、来源链接及 SQLite/CSV 流程 | 使用上游模型初始化暂存库，支持导入其 `projects` 数据库和 CSV。 |
| [jiyuzhang-glitch/NSFC-disam](https://github.com/jiyuzhang-glitch/NSFC-disam) | 国自然负责人消歧研究及姓名分组 | `people` 调用上游的姓名分组函数，再列出依托单位候选。负责人身份和课题组归属可按项目登记公开依据。 |

上游依赖和示例文件位于 `upstreams/`，已有的上游克隆也可直接使用。也可在终端运行 `python -X utf8 deploy.py setup` 安装。需要持续运行的前台窗口可使用 `./nsfc.cmd serve`。运行 `./.venv/Scripts/python.exe -X utf8 -m unittest -v test_workbench` 可复核导入、去重、查询、导出和课题组核对。

本仓库的 [MIT 许可证](LICENSE) 适用于工作台源码和文档。上游代码和示例数据由安装器从原仓库的固定提交获取，沿用各自的许可及使用条件。

## 查询和导出

```powershell
./nsfc.cmd sources
./nsfc.cmd search --q '非线性' --institution '吉林大学' --year-basis start
./nsfc.cmd search --code C0501 --from 2019 --to 2019
./nsfc.cmd search --q '抑郁,情绪调节' --code H --from 2021 --to 2025
./nsfc.cmd people --pi '负责人全名'
./nsfc.cmd export --q '非线性' --output './非线性项目.csv'
```

多个检索词用逗号分隔，默认匹配任一词。`--mode all` 要求每个词都出现。关键词搜索覆盖已录入的标题、关键词和摘要。依托单位与负责人按全称匹配，申请代码按前缀匹配。年份默认取批准年，使用 `--year-basis start` 可按项目开始年份统计。

## 导入和复用

```powershell
./nsfc.cmd import './资助项目.xlsx' --label '公开名单来源' --url 'https://example.org/notice' --priority 20
./nsfc.cmd import './project.all.sqlite3' --label 'suqingdong 历史库'
./nsfc.cmd upstream-query -d './project.all.sqlite3' -C -s subject_code C0501
./nsfc.cmd import './DMS导出.csv' --label 'DMS 项目清单'
./nsfc.cmd dms-init
./nsfc.cmd dms-sync
```

`dms-init` 复用原版模型，将暂存库建在 `data/dms/nsfc.db`。也可在网页直接选择已有的 DMS 数据库或 CSV。大文件建议用命令行导入。导入至少需要批准号和项目名，支持中文和两套上游的英文字段。多工作表 XLSX 会读取第一张表。默认经费单位为万元，金额以元记录时使用 `--funding-unit yuan`。已明确标注元或万元的单元格以原单位为准。

同批资料重复导入会复用既有记录。合并查询按批准号取一条记录，较高优先级优先，同优先级取较新的导入批次。按来源筛选可以回看任一来源，导出也带来源列。经费小计只覆盖有经费字段的记录，统计页提供字段覆盖数。近期年度分析需导入对应年份的数据，历史样本的项目数量可以作演示。

## 课题组和个人

网页的「核对课题组」可以登记成员和该成员在项目中的依托单位。登记后可用「纳入未核实的组内候选」发现项目。逐条提供公开依据后，可以按批准号确认归属或排除误匹配，默认组内查询只显示已确认项目。负责人分组可用于同名核查，机构和主题相似只代表候选线索。

```powershell
./nsfc.cmd team member --team '某课题组' --pi '负责人姓名' --institution '依托单位全称' --evidence '公开实验室主页'
./nsfc.cmd team confirmed --team '某课题组' --approval-no '项目批准号' --evidence '公开结题报告中的项目归属'
./nsfc.cmd search --team '某课题组' --include-candidates
```

## HTTP API

| 路径 | 用途 |
|---|---|
| `GET /api/health` | 检查本地服务 |
| `GET /api/sources` | 查看来源、年份和字段覆盖 |
| `GET /api/projects` | 查询项目、筛选汇总和分页 |
| `GET /api/people?pi=...` | 查询同名记录的依托单位候选 |
| `GET /api/export.csv` | 导出当前筛选的完整结果 |
| `GET /api/teams` | 查看登记的成员和项目核对依据 |
| `POST /api/teams` | JSON 写入组员或项目核对记录 |
| `POST /api/import` | 上传表格或数据库，使用 multipart 表单 |

筛选参数与 CLI 同义，HTTP 的 `year_basis`、`project_type`、`approval_no`、`include_candidates` 使用下划线。数据写入请求带 `X-NSFC-Local: 1` 请求头。可以在 Codex 或其他本机脚本中直接调用命令行或 API。
