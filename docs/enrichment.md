# 分层标签第一增量

## 标签体系持续优化

目标是让读者按真实任务需要找到做法。例如组合筛选「发布前 + Figma」，或找出会覆盖文件的工具并看清覆盖是必需、可选还是禁止。首个基线固定在本机快照 `31077ee09ce5933f`，其中 46,608 个代表条目里有 123 个能用新标签检索。

1. **建立基线和查询样本。** 统计每个标签维度的有效覆盖、旧标签和待标注条目。用固定来源记录应命中和应排除的案例，涵盖否定、示例、跨任务和只有标题线索的情况。开发样本用于定位问题，留出样本用于验证改动。
2. **先修影响检索的问题。** 优先处理已见到的场景和风险漏标、条件作用域、同义词及工具角色。让明确证据进入审核，并在已有标签 ID 和固定链接上验证兼容性。
3. **实测后扩大覆盖。** 用已有可核验零价的模型和可续跑队列，对照单条和合批审核质量、有效产量及用量。保存逐条判定，预览并分批发布本机快照。用现有回滚指针恢复上一版。
4. **在正常页面验收。** 复跑同一组真实查询和留出样本，核对相关条目能找到、误命中有修复、详情可回到证据。报告标签维度的实际增量、待处理或失败原因、可续跑清单、用量和验证结果。

用同一个目录和固定快照复现基线。摘要或任务命中的词组只作为待核对的候选信号。标注有效覆盖从已发布、经审核接受的标签计算。

```bash
python3 library/tag_audit.py --snapshot 31077ee09ce5933f \
  --out data/library/tag-system-optimization/baseline-31077ee09ce5933f.json
```

给 `tag_audit.py` 加 `--pending-out 路径.jsonl` 可导出逐条的待处理状态和候选线索。原有已审标签仍按发布快照读取。词组匹配得到的候选可能涉及禁止、可选或明确没有副作用，需结合同一段证据复核。

任务动作的候选从任务目标扫描。登录、网络和权限的候选也会进入待处理清单。「不需要网络」表示可离线运行，「需要网络请求证据」表示任务所需的证据。联网要求以实际所需的网络访问为依据。

待处理清单会标出未确认的候选任务序号。一个标签在第 1 项获得确认后，第 2 项的线索仍可单独进入复核。报告同时给出条目级覆盖与任务级候选数，供补查时定位证据。

再加 `--include-task-inputs` 可以从对齐的任务输入里查找电子表格、图片、代码仓库和音频线索。报告统计旧证据未覆盖的线索，待处理清单给出对应条目 ID 和现有审核状态。文件缺失或任务对齐失败的条目也会记录原因。

首批回归包含发布前、文件覆盖、禁止覆盖和登录条件。规则为明确的登录要求生成标签候选，候选随摘要或唯一对应任务进入审核。回归样本同时检查「需要登录能力」和「不需要登录」两种容易混淆的表达。

2026-12-02 的本机快照 `de9e43b9688132b2` 有 156 个可筛选代表条目。作用域复核修正了 15 个条目的 23 条事实。发布前场景批次独立审核了 16 条，发布了 14 个条目的 16 个任务标签。24 条样本中，8 条因请求身份未核验而保留待处理，另外 2 条的目标标签未获接受。输入证据校准包含 12 个应命中样本和 4 个应排除样本，发布了 10 个条目的 11 条事实。4 个应排除样本均通过，另两条需补查标注任务。两次发布分别可回滚到 `e81deccd75792988` 和 `37b81e27e51fcad5`。

随后对另外 32 个输入候选做了独立复核。19 个条目的引用、任务、材料类型和角色均有支持，进入本机快照 `a90b443809dcee7a`，可回滚到 `de9e43b9688132b2`。待处理的 13 条包括 8 条缺少预期任务的有效证据、3 条的引用未支撑模型给出的类型或角色，以及 2 条词组初筛过宽。相较首个基线，可筛选代表条目从 123 增至 175，输入类型从 51 增至 83，发布前场景从 1 增至 18。

指定标签批次独立审核了 40 条，并将其中 28 条发布到本机快照 `a5eabc2c37505a55`，可回滚到 `a90b443809dcee7a`。17 个同源复检样本中，先前未通过的 12 个正例补回 11 个，5 个排除样本全部通过。23 个独立样本中，19 个正例通过 17 个，4 个排除样本全部通过。可筛选条目增至 203 个，任务动作从 4 增至 11，要求条件从 2 增至 5。

风险作用域补审后，本机快照 `c5bda10411bc679e` 有 205 个可筛选条目。产生费用绑定到实际付费提交，公开发布绑定到经批准后的执行任务。公开发布的第一次复核回执截短了条目 ID，后续用固定来源和更新后的抄录提示完成独立复核。回滚预览确认可恢复到 `007c3742a57e9548`。

固定任务序号的扩大批次独立审核了 60 条，发布 44 个条目的 52 个事实，浏览器复测了 8 个同一任务内的双标签组合。截图输入绑定到上传已有截图的任务，复查保留了原先的角色判定差异和明确的两种输入形式。6 个排除用例中有 2 个产生了待核对的模型候选。追加发布在两个已有条目中各补了一个任务位置，详情可同时跳转到新增与原先接受的任务。快照 `85358f1ca6f82be8` 的可筛选条目为 249。

「校验通过后覆盖原文件」作为条件性副作用完成独立补审，绑定到执行改写的任务。快照 `9c4fb9a9555ec8be` 有 250 个可筛选条目，本轮从 205 个新增到 250 个，共发布 55 条标签证据。回滚预览确认可恢复到 `85358f1ca6f82be8`。

### 本机任务线索索引

2026-12-02 扫描 46,608 个代表条目的 130,824 个任务。从已保存的任务目标、输入、输出和适用条件提取 34,772 条带引用的规则线索，涉及 17,316 个代表条目。对齐记录时没有输入源读取错误。合并已审核的标签并排除明确拒绝的线索后，「全部任务线索」可筛 17,391 个代表条目（37.31%）。已有独立审核标签的仍为 250 个（0.54%），29,217 个条目暂无这层可筛标签。本次没有调用转换或审核模型。

抽查了 51 条校准线索和另外 18 条留出线索，复测时排除了发现的 11 条误命中。样本中还有 5 条需要结合上下文解释，例如把设计系统指导归入界面设计。索引保留任务序号、字段和原句，新筛选默认要求双标签落在同一任务。详情提供原句与任务跳转，结果卡标出待复核状态。复现和本机入口见 [本机资料库](../library/README.md)。

### 扩展至全库任务与资料形态

新版扫描同一批 46,608 个代表条目的 130,824 个任务。补充了中、英、德语的动作线索，覆盖法律适用、起草法律文件、时限核对、财税计算等工作，并接入标题、摘要和步骤可支持的资料形态。正式索引有 155,603 条规则线索，归入 46,318 个条目，原文件对齐无读取错误。

合并已审标签并排除明确被拒绝的规则线索后，46,321 个条目有可查标签（99.38%），其中 38,141 个有具体任务标签（81.83%），8,180 个只有资料形态。另有 287 个条目缺少这层可查标签。已审覆盖为 250 个（0.54%）。新增索引未使用试测模型的分类结果。

核查了 262 条引文是否能回到对应 SkillRecord 字段，并复测修正了六个取样误命中，包括把列举能力标为实际操作、把合同终止的触发条件标为合同审查。Chrome 实测「起草法律文件＋执行流程」在法律分类下命中 626 个条目，并可从详情的步骤引文跳到任务。以前保存的同任务和跨任务筛选链接继续得到原有结果。

### 全库补齐任务

按 46,608 个代表条目的固定目录快照续跑。台账记录 287 个完全无标签和 8,180 个只有资料形态的条目。为有可执行做法的条目补上带任务位置的具体标签。明确属于测试样本、待补入口等非流程材料时，验证固定原文及来源，再记录资料形态。引用不足的条目保留原文补查状态。独立审核覆盖沿用发布的审核记录。

台账保存在 `data/library/tag-system-optimization/completion-003/ledger.sqlite3`。`prepare` 冻结目录和规则基线。`rules` 补目前词表能支持的任务标签，`--revisit` 可在新增词表时复跑尚未定稿的记录。`fixtures` 核对测试目录和原文哈希，`source-stubs` 核对原文中的明确占位标记或单一入口指针。`generate`、`retry-source` 和 `check` 使用已安装的本机模型，保存实际提供的字段、逐条状态、回执和 token 用量。`accept-decisions` 用逐条复核决定绑定被采用的模型标签和原句。两次模型都给出肯定的结果继续留在候选台账，直到语义核对通过。

```bash
python3 library/tag_completion.py status
python3 library/tag_completion.py preview \
  --evidence data/library/tag-system-optimization/completion-003/baseline.sqlite3 \
  --out /tmp/atlas-tag-completion-preview.sqlite3
```

2026-12-02 的阶段发布增加 977 个规则任务标签条目、128 个经来源核对的测试样本、7 个经原文核对的占位入口和 64 个经过逐条核对的模型辅助条目。72 个模型候选中，24 个修正了标签，8 个回到原文补查。正式本机目录可筛 46,482 个条目，其中 39,179 个有具体任务标签，250 个有独立审核标签。原先无标签的首组还剩 126 个。预览和正式页面验收包括模型标签跳转、占位入口行号、测试样本筛选及旧链接。

后续发布核完了原先无标签的 287 个条目。`direct-decisions` 绑定原文核对后选定的现有任务字段或入口原文行。目录按实际可见结果计，46,608 个条目均有可筛标签，40,957 个有具体任务标签，250 个有独立审核标签。基线待处理台账中已结案 3,142 个，另有 5,325 个需要进一步核对。对于原先无标签的每一条，验收均能在详情找到相应标签和引文。

进一步扩充产出形态、适用场景和 Agent 工作动作后，正式本机目录有 42,080 个条目带具体任务标签。规则有更新时可用 `rules --revisit --ids <代表 ID>` 针对抽样误命中重验。`blind-check` 让另一本机模型在看不到既有候选值的情况下重新选标签，作为安排语义核对顺序的线索。首批 84 条中有 24 条两次选择一致，核对引文后采用 19 条。累计确认基线待处理的 4,267 个条目，尚有 4,200 个待进一步判断。模型辅助结果在列表和证据详情保留来源标记，独立审核覆盖仍为 250 个条目。

随后补充了工资扣缴与社保、增值税处理、界面布局与动效、可访问性、来源核验、审查矩阵和研究问题等标签。2026-12-02 本机目录仍有 46,608 个可筛选条目，其中 42,965 个带有具体任务标签（92.18%），独立审核覆盖为 250 个。此快照累计处理基线待补的 5,286 个条目，尚有 3,181 个待核对。114 个新增的财税参考资料逐条核对了固定文本、自述与流程标记。对未提取任务但原文有明确做法的 6 个条目，标签直接绑定经核对的入口原文行，详情显示原文做法及对应行，保留原有 SkillRecord 的任务结构。Chrome 实测了已保存的旧筛选链接、任务跳转和本机原文行高亮。

2026-12-03 的首个发布快照有 43,890 个条目带具体任务标签（94.17%）。全部 46,608 个代表条目可筛选，独立审核覆盖为 250 个。基线待补台账已结案 6,214 个，尚有 2,253 个待核对。已发布结果包含 1,917 个经语义核对的模型辅助条目，另有 203 个条目直接绑定经核对的任务字段或入口原文。复查优先使用此前未提交给模型的具体任务目标，台账保留每次实际提供的引用与用量。Chrome 复测了旧筛选链接、任务证据跳转和原文行高亮。

2026-12-03 正式完成 8,467 个基线待补条目的复查和发布，待办为 0。46,608 个代表条目均可筛选。具体任务标签从基线的 38,141 个增加至 46,073 个（98.85%），本轮为 7,932 个条目补了具体任务证据。另有 535 个条目经材料核对后保留资料形态标签及依据，包含参考资料、模板、测试样本、占位、兼容入口和安全评估材料。原先完全无标签的 287 个条目均已结案。独立审核覆盖为 250 个（0.54%），规则线索与模型辅助结果在页面仍保留各自标记。

最终台账包含 3,684 个经规则绑定的条目、3,886 个经语义核对的模型辅助条目、485 个直接核对的条目，以及 412 个经原文核对的测试样本、参考资料、重定向和占位入口。验收遍历全部 8,467 个条目和 11,881 条台账证据，核对来源哈希、任务位置、引用字段、所涉文件原文及模型回执，共 297 条引用定位到入口原文行，错误为 0。本机目录可筛「审查或证据矩阵」623 个条目、「工资扣缴与社保」54 个、「核查关键陈述的来源依据」48 个。

使用已安装的两种本机 Ollama 模型完成分类与复核，记录 392 次请求、1 次因本机权限限制失败，后续已重试。模型回执记载 831,590 个输入 token 与 85,500 个输出 token。本批沿用固定版本 SkillRecord，新增标签、台账和本机索引与原记录分别保存。

验收执行 `python3 normalization/run_tests.py`（87 项回归与 1,000 次区间对照）、`python3 -m unittest discover -s library`（150 项）、`node --test library/test_pages_catalog.cjs`（2 项）和 `node --check library/web/app.js`。正式本机页面复测了标签筛选、同任务与跨任务旧链接、模型标签到任务的跳转，以及入口证据行的定位和高亮。逐条台账与最终验收数据保存在本机 `data/library/tag-system-optimization/completion-003/`。

### 全库覆盖后的标签质量复核

2026-12-03 更新本机任务证据索引。移除 87 条规则误命中，包括把禁止的动作计作任务、把格式开关计作结构化数据输入，以及把文档地址计作产出。为 1,115 条有明确措辞的线索补上「可选」角色，含 758 条输入、301 条输出和 56 条工具。6 个条目在移除误命中后，按固定版本记录重新提取了其他有明确依据的任务线索。发布前逐条比对两个索引的覆盖集合。目录仍有 46,608 个可筛选条目，其中 46,073 个有具体任务标签（98.85%），535 个仅有资料形态，250 个有独立审核标签。

从办公、设计、写作、测试、研究与业务各抽取 8 个已有模型辅助标签，使用本机 `qwen3.5:9b-mlx` 复查标签、任务目标与引用的对应关系。48 个标签中，28 个获模型支持，20 个被判为依据不明确。结合固定版本原文和对应任务确认并修正 6 个，例如将设计系统标签绑定到实际产出设计系统的任务，将内容策略标签绑定到规划主题集群的任务。其余 14 个本批未改签。台账保留改签前的模型回执。本次抽查共 4 次请求，使用 4,791 个输入 token、404 个输出 token，请求失败为 0。

最终 SQLite 完整性检查与来源对齐通过。回归通过 `python3 normalization/run_tests.py`（87 项与 1,000 次区间对照）、`python3 -m unittest discover -s library`（152 项）、`node --test library/test_pages_catalog.cjs`（2 项）和 `node --check library/web/app.js`。用 Chrome 在正式本机目录验证了「可选报告」跳转到对应任务、修正后的设计系统标签、旧筛选链接及入口原文行定位。抽查回执、改签决定、验收数据和更新前的索引备份保存在本机 `data/library/tag-system-optimization/quality-004/`。

### 按真实任务复测搜索

2026-12-03 用组件设计、引文核查和审查矩阵三个实际用例核对首屏、任务跳转与原文。Figma 组件创建的中英文查询现在把实际创建组件和变体的两项做法排在前两位，并打开各自的创建任务。自然语言搜索仍保留后续宽匹配结果。使用「设计结构与架构 × Figma」筛选时，移除了三条将已有设计转成代码的误命中，补入一条确实在 Figma 内创建组件的做法。「Figma 转代码」原有的两个文本检索结果仍可查。

修正引文核验动作和「审查/决策矩阵」等真实产出的识别。「核查关键陈述的来源依据 × 报告」从 0 增至 15 个条目，「形成审查结论 × 审查或证据矩阵」从 0 增至 237 个。两组都按同一任务匹配。整体增加 886 条任务线索、移除 3 条 Figma 误命中。发布前逐条对比覆盖，两版均有 46,608 个可筛选条目、46,073 个具体任务标签条目和 250 个有独立审核标签的条目。

与更新前比较，Figma 转代码、React 页面过渡、来源核查文本搜索、发票表格、会议纪要、结构化输入与报告六条对照查询的结果和顺序一致。155 项资料库回归、87 项标准化回归与 1,000 次区间对照、2 项公开目录 JavaScript 测试和 SQLite 完整性检查通过。索引按固定版本记录重建所涉证据，本批模型调用为 0。前后查询、Chrome 验收及回滚快照保存在本机 `data/library/tag-system-optimization/search-005/`。

## 现有标注流程

这层注释写在目录旁边的 sidecar 里，契约是 `atlas-skill-enrichment/v0.1`。它不写入分类提案 v2，也不改 `skills.review`、覆盖层或规范化原文。

词表从当前代码导出。`topic_id` 为空只表示这份快照没有单独的专题编号，不表示专题不存在。历史 155 与运行时允许对不是同一个数，导出结果不增删专题去凑这两个数。待细分只表示领域已定、专题未定。

已有任务标签原样继承，并标成 `legacy_unverified`。空的 `tags` 对象和空的输入列表不算已覆盖，也不写成不适用。工具角色里的例子、禁止和替代不能当成 required。同一任务内才允许把动作和工具拼在一起筛选。

本机资料库的「分层标签」直接列出当前有匹配记录的标签值。旧任务标签可以从完整的任务索引查找。选两个标签值时，勾选「同一任务内」会核对两个值是否来自同一个任务，两个值选自同一维度时也是如此。选用任意角色会包含已审核的提及和示例，「必需或条件」会缩小范围。

代表条目详情中的「标签依据」可展开查看已接受的引用及其角色。来自具体任务的引用可以直接打开对应任务，核对输入、条件和产出。

「可选或替代」和「禁止」可分别查看两类风险。规则会为覆盖文件的明确证据提供候选，审核后才会进入对应角色的筛选。模型返回的任务证据归到提供证据的任务，只有摘要支持的事实才能作为整条记录的标签。

电子表格是输入和输出词表中的类型，经审核发布后出现在筛选项中。Excel 工具标签需要有在应用内操作、调用应用接口一类的证据。报价查询和模型请求使用独立临时目录，沿用已有 OpenCode 登录。

历史作用域可以用 `library/tag_scope_repair.py` 修正。对同一份来源清单和本地运行目录依次执行 `prepare`、`review`、`publish`。准备阶段从原运行账本核对会话，只把可唯一定位到某项任务的旧标签交给新会话。发布预览会逐条列出可修正的事实和待处理原因。加 `--apply` 后写入本机快照，保留其他事实、原资料等级和前一版回滚索引。

场景词表包括发布前、线上故障、迁移存量数据和新项目初始化。风险词表补充文件覆盖、数据删除、公开发布、向外部服务传输和产生费用。模型需要引用摘要或相应任务中的明确表述，经过逐事实审核后，条目才会出现在标签筛选结果中。

没有当前独立审核时资料等级是 U，不是低分。审核必须是同一固定模型的另一个 session 和另一份上下文，记为 `same_model_new_session`。历史审核账本缺失是 `untracked`，不是 `not_run`。

```bash
python3 library/enrichment.py --help
python3 library/enrichment.py taxonomy --out /tmp/atlas-taxonomy.json \
  --runtime-allowlist library/fixtures/taxonomy-reconciliation-c26.safe.json
python3 library/enrichment.py map --database data/library/catalog.sqlite3 \
  --out data/library/enrichment \
  --runtime-allowlist library/fixtures/taxonomy-reconciliation-c26.safe.json \
  --dry-run
python3 library/enrichment.py pilot --database data/library/catalog.sqlite3 --limit 48
```

`taxonomy` 和 `pilot` 不调用模型。`pilot` 只列出最多 48 条身份，`run` 不读取这份列表。代码词表是 128 对，c26 运行时快照是 163 对。多出的 35 对全部是法律专题，已由本机对照确认；代码里的 128 对都在这 163 对里。161 个已观察到的分类对也都在其中。运行时有、当前观察里还没有的是 `integration/待细分` 和 `legal/税务`。不按 155 或 163 去增删专题。

`map` 对 `skills` 和 `catalog_tasks` 各读一次。它不按代表逐条重扫任务表，也不把 `sources` 逐行读进来。`--dry-run` 不写 sidecar。标准输出里的 `complete: true` 才表示这次把目录里的全部代表都映射完了；带 `--limit` 或 `--after` 的结果是有界片段，`complete` 为 false。进度写在标准错误，每 5000 条一条 JSON。2026-11-25 那次本机全库 dry-run 在 180 秒被终止，没有覆盖统计，不能算通过。旧的 action/tool 有值覆盖由这次映射计数；八个新维度的值覆盖仍是 `unknown_not_computed`。

有界续跑使用同一次 `map` 命令，另加 `--limit` 和一个 `--after`。`--after` 的值取上一份结果里的 `next_after`，不是固定字符串。这样的结果 `complete` 为 false，不能当作全库通过。完整映射就是上面那条不带 `--after`、不带 `--limit` 的 dry-run。

`pilot` 不加 `--ids` 时只打印领域抽样，`read_by_run` 为 false，`run` 不读它。`pilot --ids` 和 `manifest --ids` 用同一选择器：按逗号输入的顺序选出这 1 到 48 个 id，重复、缺失或超过 48 个就退出，不改去取默认前 48 条。命令把清单写到 `--out`。

`source_hash` 是规范 JSON `{"summary": skills.summary, "tasks": [该代表的 catalog_tasks 行]}` 的 sha256。规范 JSON 对对象键排序、保留数组顺序，分隔符是逗号和冒号。每个任务行含 `id`、`position`、`goal`、`applicability`、`outputs`、`tags`。这不是规范化 SkillRecord 文件的 sha256。文件里的 `normalized_record_sha256` 固定为 null，不参加 `sha256`。`sha256` 是同一套规范 JSON，对象只含 `ids` 和 `records`。`records` 与 `ids` 同序，`records[i].id` 必须等于 `ids[i]`。

```bash
python3 library/enrichment.py manifest \
  --database data/library/catalog.sqlite3 \
  --ids id-1,id-2,id-3 \
  --out slice.json
```

`--ids` 里的顺序会原样写入 `ids`。`id-1,id-2,id-3` 换成这次分片的真实代表 id，`slice.json` 换成这次要保存的路径。先导出，再把刚写出的文件交给 `run`。`run` 不接受 `--ids`、`--after` 或 `--limit`。清单 sha256、顺序、缺失 id 或当前 `source_hash` 不一致时，进程在任何模型请求之前退出。

首批按 1 条、9 条、38 条三份互不重叠的清单跑。每份用自己的 `--out` 目录。三份合计最多 96 次请求。单条和 9 条用 `--workers 1`，38 条用 `--workers 10`。

```bash
python3 library/enrichment.py run \
  --opencode /Users/milin/.opencode/bin/opencode \
  --database data/library/catalog.sqlite3 \
  --manifest slice.json \
  --out slice-out \
  --phase both \
  --workers 1 \
  --max-requests 2 \
  --max-runtime-seconds 1500 \
  --cost-policy allow-missing-cost \
  --runtime-allowlist library/fixtures/taxonomy-reconciliation-c26.safe.json
```

9 条把 `--max-requests` 改为 18，`--workers` 仍为 1。38 条把 `--workers` 改为 10，`--max-requests` 改为 76。`--manifest` 和 `--out` 分别换成该分片刚导出的文件和该分片自己的目录。这三步都会调用模型。离线只做 `manifest` 导出。

生成提示带上 `canonical-value/v1` 的规范值 id。`value_id` 只能取该维度列出的 id。词表里没有的词把 `value_id` 留空，新词放在 `proposed_value`，模型不能自己写成已接受。提示里的例子标了假例子，不使用用户材料。程序只在 quote 是摘要或任务里的连续原文、作用域没有跨到别的任务、并且该维度只对应一个规范 id 时，才补上缺失的 `value_id`。审核看到候选的 `value_id`、`role`、`scope` 和 quote。某一轴通过不会把所有候选都变成可筛选标签。供给只有摘要和任务，`source_fidelity` 不会保持 pass。审核轴只能取 `unknown`、`pass`、`limited`、`fail`、`not_applicable`。能用这段摘要和任务核对候选时，`source_fidelity` 写 `limited`；只有这段供给也不足以判断忠实度时才写 `unknown`。`summary_only`、`partial`、`insufficient_evidence` 不会被收成 D1。已审定且有证据的规范值才写入维度 `values`。没有依据的维度保持 unknown。

已经生成的那一条不要自动重跑。若保存的生成响应里，quote 能无歧义对上规范 id，用下面的命令离线修复，不调用模型。写出的注解等级是 U，`prior_review_reusable` 为 false，旧的 D1 不能当作这次修复的审核。`--ids` 只放那一条代表 id，`--attempt` 是该条 `generate/response.txt`。

```bash
python3 library/enrichment.py repair \
  --database data/library/catalog.sqlite3 \
  --ids 那一条代表id \
  --attempt 该条generate/response.txt \
  --out repaired.json
```

剩下未请求的代表先取 1 条做下一道有效性门，通过后再取 8 条，然后是 38 条。三次合计仍在最初 96 次请求之内，不重置已用掉的次数。已经请求过的两条不要重跑。

可筛选值只来自逐事实 `decision` 为 `accept` 的候选。`unknown`、缺项、`reject` 和冲突都保持候选，不会因为规范值对得上或总轴通过而进入 `values`。明确写下的新词（例如 `proposed_value`）不会因为同一句里另有一个已知工具就被收成那个工具。

已保存的那一条如果把新词收成了别的规范值，候选语义已经变了。`replay` 对照 `--reviewed-annotation` 后会停在 U，不沿用旧 D1，也不接受任何事实：

```bash
python3 library/enrichment.py replay \
  --database data/library/catalog.sqlite3 \
  --ids 那一条代表id \
  --generation 该条generate/response.txt \
  --review 该条review/response.txt \
  --reviewed-annotation 当时保存的annotation.json \
  --out replayed.json
```

输出里 `replay_status` 为 `candidate_semantics_changed` 时，这份结果不能当作审核通过。

已完成独立审核的 run 目录用 `publish` 收成站点读取的 sidecar。不加 `--apply` 只预览。草稿、失败行和 `review_decision` 不是 `accept` 的事实不会变成可筛选值。等级 U 保持 U。等级 R 仍发布，但 `recommend` 为 false，不删除原文。目标里已有、这次没有带到的记录保持原样。同一条记录指纹不一致则整次不写。`--apply` 之后，`rollback --snapshot` 用发布结果里的 `previous`，先不加 `--apply` 预览，再加 `--apply` 才把 `current.json` 指回去。历史快照和账本保留。

```bash
python3 library/enrichment.py publish \
  --database data/library/catalog.sqlite3 \
  --out data/library/enrichment \
  --run 第1片run目录 --run 第7片run目录 --run 第38片run目录
python3 library/enrichment.py publish \
  --database data/library/catalog.sqlite3 \
  --out data/library/enrichment \
  --run 第1片run目录 --run 第7片run目录 --run 第38片run目录 \
  --apply
python3 library/enrichment.py rollback \
  --out data/library/enrichment \
  --snapshot 发布结果里的previous
python3 library/enrichment.py rollback \
  --out data/library/enrichment \
  --snapshot 发布结果里的previous \
  --apply
```

8 次已完成的审核请求对应 3 个 U、4 个 D1、1 个 R。这 3 个 U 是审核已经跑完、等级仍为 U，不是 3 次请求失败。另外 24 条是只生成、尚未审核的草案，也是 U，不能算进那 8 次。

38 片停在 `tool_or_transport`，但保存的工具事件是 0，3 次是 `provider.invalid-output`。工具事件、身份不可核、明确非 0 仍会停止。缺费用在 `allow-missing-cost` 下不单独造成这种停止。要继续，只审核已经生成成功的记录，不重试失败的 3 条，也不把未请求的 11 条算进完成：

```bash
python3 library/enrichment.py run \
  --opencode /Users/milin/.opencode/bin/opencode \
  --database data/library/catalog.sqlite3 \
  --manifest 该38片清单 \
  --out 该38片run目录 \
  --phase review \
  --workers 10 \
  --max-requests 24 \
  --max-runtime-seconds 1500 \
  --cost-policy allow-missing-cost \
  --resume-provider-invalid \
  --runtime-allowlist library/fixtures/taxonomy-reconciliation-c26.safe.json
```

`--resume-provider-invalid` 只解除 `tool_or_transport` 或 `provider_invalid_output`，并且已保存回合必须是该免费模型、没有工具事件、没有明确非 0。它不删除旧账，也不重跑 `phase=error` 的记录。11 条未请求要另用只含这 11 条的清单，在剩余请求额度内再跑，不能把首批 48 条说成已经全部完成。

8765 上的进程启动时加载当时的 `library/serve.py`。页面文件每次请求从磁盘读，接口要等这个进程重启才换。本机当前唯一进程是 PID 71194。这次只改事实去重和离线发布，不重启它，也不要另开第二个服务。

`--runtime-allowlist` 对 `taxonomy`、`map` 和 `run` 是同一个参数。不传时不会因为专题不在代码里的 128 对中而拒绝记录。

同一任务内对所有维度生效，不限动作和工具。两条事实的 `task_position` 不同就不能拼在一起。`level` 为 `skill` 的事实对整条 Skill 成立，所以可以和其中任意一个任务的事实组合；两条都在 skill 上时，勾不勾「同一任务内」结果相同。这不是跨任务拼出来的组合。

被卡住的那 48 条不要重跑模型。`publish` 只读 run 目录。完全相同、且原始审核对这个 `fact_id` 都是 `reject` 的候选会收成一条，`accepted` 仍为 false，其它已接受事实的决定保持原样。对不上就跳过该代表，其余照常预览或发布。`--exclude` 可显式跳过，源目录不改。

```bash
python3 library/enrichment.py publish \
  --database data/library/catalog.sqlite3 \
  --out data/library/enrichment \
  --run 该48条的run目录
python3 library/enrichment.py publish \
  --database data/library/catalog.sqlite3 \
  --out data/library/enrichment \
  --run 该48条的run目录 \
  --apply
```

预览的 `writes` 是 0，源 run 目录不改。`normalized_identical_rejects` 有那一条，就可以 `--apply` 整片 48。已发布的 142 条留在原快照里，一起进入新快照。若该条在 `skipped`，把代表 id 放进 `--exclude` 再发布其余 47。`--apply` 之后若要撤回，用计划里的 `previous`（当前指针的前一版是 `23ae4f011b0ba06f`）：

```bash
python3 library/enrichment.py rollback \
  --out data/library/enrichment \
  --snapshot 23ae4f011b0ba06f \
  --apply
```

不要新开这 48 条的审核。本观察批已请求 295，剩下 152 条最多 304 次，合计 599，不超过 600。旧的 2 条坏流水线和 4 条 provider invalid 不重试。这次不重启 8765。发布和后续 `run` 各自起进程，读磁盘上的 `enrichment.py`。正在跑的 PID 71194 继续提供已经安装的检索。

标签值的默认查询是「已审 accept 的这个规范值，任何角色」。`mentioned`、`example`、`prohibited` 都能被找到，详情里写出角色。`erole=required` 只保留 `required` 和 `conditional`。`erole=legacy` 只查旧任务标签，不把它们当成已审 accept。不带 `erole` 时，旧标签不会冒充已审值。这就是 `image` 的 mentioned 以前被漏掉、而 `sql` 仍能命中的原因：按值查询被固定成必需角色，同时 `tools`/`task_action` 的 `legacy_unverified` 又不看角色。当时那 43 条审核记录的等级是 D1 31、U 8、R 4。随后生产曾到 142/46608。2026-11-25 21:17 的只读核对是 242/46608、394 条 accepted、122 个有值代表，等级 D1 183、U 32、R 27，current `279f6eae5f2c38ce`，previous `f52ba82d5c332182`。这些等级和缺费用都不是高吞吐改造的原因。

8765 上的 PID 71194 在启动时加载了当时的 `library/serve.py`。页面文件每次请求从磁盘读取；接口代码不会热更新。这次的去重修复不需要动它。端口已被占用时再执行 `serve.py` 会直接退出，不要另开第二个服务。没有 sidecar 时，带 `edim`、`estate`、`evalue`、`edim2`、`evalue2` 或 `esame` 的列表是空的；不带这些参数的旧列表保持原样。

## 合批队列 v0.2

`run` 仍然是一条记录一次生成、一次审核。清单里有 48 条并不等于一个模型请求里有 48 条。`queue` 才把多条记录放进同一次 `opencode run`。旧的 stopped run 不会被 `queue` 接着跑。

`queue plan --by-label` 从仍有可入选代表的官方标签里组包。16 个标签都还有人选时，一包仍是 16 条，每个标签一条。某个标签已经没有可入选代表时，这一包只含还剩的标签，宽度等于剩余标签数，不为缺的标签留空位。排除名单和 `will_not_retry` 名单里的 id 不会被选中，也不会因此重试。一个标签都没有可入选代表时，`ready_to_execute` 为 false，失败原因是 `no_complete_packs`，不写可执行计划。产量门槛仍按实际审完的条数缩放，这里不改门槛，也不自动重跑。

字符数乘 2 是保守的估算 token，不是官方分词器，也不是字节数。共享词表只写一次。单条超长记录不截断正文：放不进预算就整条不送，记 `over_budget`。模型输出不是完整 JSON，或回合 `finish` 为 `length` 时，这一请求里的记录全部不接受。

规则和封闭短语只产生候选。审核接受之前，检索看不到它们。`reject`、`unknown`、缺决定、冲突、跨记录引用都不接受。否定句上的 required 会按原文改成 prohibited，不能借 required 通过。完全相同的事实仍合并。同一 `fact_id` 而角色或作用域不同则冲突，不接受。`source_fidelity` 在摘要加任务的供给上不能保持 pass。等级 R 的 `recommend` 为 false。模型写的 `task_position` 若对不上 quote，而这句话只在摘要里、或只在一个任务里，吸收时把作用域改到那个位置，再重算 `program_evidence`。摘要里也有、任务里也有，则收到技能级。一句话落在多个任务且不在摘要里时不挑选，证据保持 false。已经对得上的作用域不改。`task_action`、`tools`、`requirements`、`side_effects` 仍要 quote 提到该值。没有审核 `accept` 不会因此被接受。`deterministic_role_phrase` 不因此多一条接受路径。生成提示不改，产量门槛不降，也不自动重跑生成。

合批审核和单条审核共用同一段轴约束。轴值只有 `unknown`、`pass`、`limited`、`fail`、`not_applicable`。供给始终是摘要加任务：能核对候选就写 `limited`，只有这段供给也判断不了忠实度才写 `unknown`。供给不是全文，本身不是 `unknown`。`pass` 仍由 `finalize` 改成 `limited`。`derive_grade` 不变：在 `source_scope=summary_and_tasks` 且没有轴为 `fail` 时，只有精确的 `source_fidelity=unknown` 得到 U，其它正式非 fail 值得到 D1。缺轴仍是 D1，不改成 U。`summary_only`、`partial`、`insufficient_evidence` 以及其它未列出的词从正式 `axes` 移到 `unofficial_axes`。若被移走的是 `source_fidelity`，且没有其它轴为正式 `fail`，则不调用定级：`grade` 为 null，不是 D1 也不是 U，`model_review` 为 `axis_vocabulary_invalid`，`recommend` 为 false。现有发布只收 `model_review=completed`，因此这种审核不会进 sidecar。已有正式 `fail` 时等级仍是 R。已经落盘的生产和暂存记录不自动重判。费用、身份、halt、重试和发布条件不变。同一审核响应里至少两条记录的原始 `source_fidelity` 完全相同时，该次 ledger 事件和已审注解带上 `pack_fidelity_uniform`。这个标记不改等级。

`finish=length` 仍记为 `truncated_output`。第一回合是 `provider.invalid-output`（流在没有 finish_reason 时结束），后面又接上不超过 64 个字符、只含括号和空白的续写时，不把这段续写当成把第一回合补完。解析按回合顺序取第一回合；回合文本拆不开时，只尝试丢掉末尾那段短括号。字符串外仍开着的括号可以补上。补完后的 `records` 必须正好盖住这一包：审核行都要有 `axes` 和 `fact_decisions`，生成行都要有 `facts`。几种补法结果不同，或补不完整，错误种类是 `stream_stitch_invalid`，整包 `will_not_retry`，不是 `truncated_output`。能解析但缺 `record_id` 仍是 `missing_from_response`。已经是 `will_not_retry` 的行不会因此重试。成功救回时，ledger 事件记下 `closer_continuation_ignored`，不改等级。较长的续写若和第一回合拼起来已经是合法 JSON，仍采用拼接结果。这次不因生成事实变少而改提示，也不自动重跑生成。

一次 `execute` 或 `resume` 自己从生成走到审核，并在每个请求后写 ledger。远程会话断开不影响已经写进 ledger 的计划；机器休眠或关机不在这个保证里。ledger 跨档位、跨阶段累计。硬上限是 80 次 `opencode run`、100 个实际 assistant turn、2700 秒、同时在途 10。先到即停，不再提交新请求。换一个 `--out` 不能清空这笔账，也不能绕过 tools、非 0、错误模型、身份不可核或已经写下的 timeout halt。缺费用在 `allow-missing-cost` 下仍是 unknown，不写成 0。未知结果不自动重发。一个记录失败不把同请求里已经成立的记录打回，也不整批重跑。

事实字段只能是 `dimension`。模型若写成 `category`，即使里面的词是 `kind` 或 `task_action`，也整条拒绝，不能改名后接受。假例子里的 quote 不是任何真实记录的原文。

队列请求的进程超时是这条计划还剩的运行时间，不是单条分类客户端的 180 秒。真的超时仍是全局 halt，相关记录保持 `unknown_outcome` 且 `will_not_retry`。已经停住的 ledger 再执行不会发新的模型请求，也不会先去核价。`--workers 10` 时，同一波生成或审核可以同时在途，但不超过封存的 10，并且有待审核时先审核。2026-11-25 23:00 那次首测在 `f97` 上只跑了 b8 和 b16：8 条生成因 `category` 被全部丢弃，b16 在约 180 秒被旧的单条超时掐断。halt 原因是 `timeout`。剩余 78 次请求、98 个 turn、2374.468 秒只是算术余量，不是清掉 halt 或重跑这 16 条的许可。那次没有进入审核、对照或留出，没有选出档位，也不能拿来比较吞吐或宣称非劣。

不同 arm 的缓存按计划和 arm 分开。不能用上一档的结果冒充下一档的新测量。请求数不是耗时，也不能把同一条记录在多个 arm 里的出现次数当成覆盖率分母。

基准计划读三份已经由 `manifest` 写出的官方清单：开发 48、留出 48、对照 16。对照必须是开发集的子集。开发档和留出档不会进同一个批次。`plan` 先按真实正文长度打包，给出每个 arm 的估算请求数；这个数不是测量。封存的选择规则是 `dev-quality-then-throughput/v1`：开发集上机械错审为 0 的档位里，取每秒审完代表更多的一档，平手则请求更少，再平手则更小的档。留出集只跑这一档，用来确认，不回头改规则或阈值。另外两档留在计划里，标记为未跑，不能说成 96 条三个档都测过。若打包后开发、对照再加留出确认放不进 80 次请求，计划会从最大档开始删，并写明原因；放不进就停，不把上限加到 80 以上。

开发集来自己发布记录，留出集在否定、条件和长度上更难。留出结果不能直接外推到 46608。准备说明的 sha256 只是备注，不是可执行计划。新的 ledger 是独立预算，不读取、不清除旧 run 的 transport halt，也不启动那 52 条。

`source_hash` 仍是摘要加任务行的规范 JSON。`outputs` 保持数据库里的 JSON 文本，不先解码成数组。`tags` 用解码后的 JSON。任务行不含 `skill`。这和已经导出的官方清单一致。

用代表条目 ID 或标签组创建新队列时，可以加 `--include-task-inputs`。生成和独立审核会按任务收到对应 SkillRecord v0.1.1 的 `inputs` 原文。队列对照来源标识和任务位置，固定记录路径与文件 SHA-256。验证、续跑和发布都会重新校验这份记录。现有清单和队列仍使用各自封存的证据范围。

补查指定标签可以用 `queue --action plan --focus-file 路径.json`。文件是以代表条目 ID 为键的 JSON 对象，每条对应一组现有 `维度/值ID`，例如 `input_kind/repository`。计划固定每条的目标和原有证据。生成与审核按清单检查对应值，资料缺少支持时保留空结果。需要检查对应任务的输入原句时可同时加 `--include-task-inputs`。

同一条目含多项任务时，可用 `维度/值ID@序号` 固定复核位置，例如 `input_kind/image@2`。工作队列先核对目录里的任务序号，生成与审核只接收来自对应任务的证据。需要两个任务各自支持同一个标签时，可以在清单中分别列出两个序号。

已发布条目的补标用 `publish --append-reviewed-tasks`，配合原有预览和应用步骤。追加以当前目录中相同的来源证据为准，合入已独立接受的新任务事实，并保留原证据及其审核回执。前一版快照仍可用于回滚。

`queue` 不发布生产，也不重启 8765。预览的 `writes` 是 0。要进生产仍用原来的 `publish`，先不加 `--apply`。

下面的尖括号都是占位，不是本机路径。一次启动会先跑开发集和 16 条对照；开发集都结束后，同一进程按上面的规则决定是否继续留出集。中途退出就用 `resume`，不要换 ledger 或计划。

```bash
python3 library/enrichment.py queue --help
python3 library/enrichment.py queue \
  --action plan --benchmark \
  --database <catalog.sqlite3> \
  --dev-manifest <dev48.json> \
  --heldout-manifest <heldout48.json> \
  --control-manifest <control16.json> \
  --preparation-sha256 ee8dff6edbdb0bc63554057f6d74b8f9c63907ee5bd164998dffefdaebb92d5c \
  --cost-policy allow-missing-cost \
  --workers 10 \
  --ledger <new-benchmark-ledger> \
  --out <queue-plan.json>
python3 library/enrichment.py queue \
  --action validate \
  --database <catalog.sqlite3> \
  --plan <queue-plan.json> \
  --ledger <new-benchmark-ledger> \
  --out <validate.json>
python3 library/enrichment.py queue \
  --action execute \
  --database <catalog.sqlite3> \
  --plan <queue-plan.json> \
  --ledger <new-benchmark-ledger> \
  --out <staging-dir> \
  --opencode opencode \
  --cost-policy allow-missing-cost \
  --workers 10
```

`execute` 返回后可以用 `--action status` 看哪些 arm 实际跑过。留出档在选择之前是估算。staging 不是生产 enrichment 目录。这次没有真实模型调用，没有测 Mac 上的墙钟，也没有证明合批相对单条非劣。
