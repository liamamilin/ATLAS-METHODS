"""Build and query the task evidence index for the local catalogue."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing, contextmanager
import json
from pathlib import Path
import re
import sqlite3
from tempfile import NamedTemporaryFile

from enrichment import (
    ADDITIONAL_PATTERNS, EXCEL_APPLICATION, SPREADSHEET_PATTERN, attach_normalized_inputs, connect_readonly,
    file_overwrite_evidence, load_catalog, quote_mentions, satisfies, tool_role_from_text, value_catalog, value_label,
)
from task_labels import ACTION_PATTERNS as MORE_ACTIONS, REVIEW_MATRIX_VARIANTS, TASK_ACTIONS, material_kind
from task_search import FOCUS_TERMS, TAG_PATTERNS, TOOL_TAGS
from taxonomy import term_pattern

VERSION = 'task-evidence/v3'
COMPATIBLE_VERSIONS = {'task-evidence/v2', VERSION}
FILENAME = 'tag-evidence.sqlite3'
NEGATION = re.compile(r'无需|无须|不(?:必|需要|支持|提供|适用|接受|使用|允许|加载)|并非|不要|禁止|\b(?:not required|no need|without|does not|do not|instead of|not applicable)\b', re.I)
NEGATED_ACTION = re.compile(
    r'^\s*(?:本(?:概览|资料|任务|流程|技能|步骤|指南|材料)\s*)?'
    r'(?:也|且|并|均|从)?(?:不得|不应|不必|不要|不会|无需|无须|避免|不)'
    r'(?:另外|实际|直接|自行|自动|任何|再|也不)?'
    r'(?:创建|新增|修改|删除|更新|计算|复算|核算|填写|验证|发布|提交|支付|发送|上传|执行|写入|运行)'
    r"|^\s*(?:never|do not|don't|must not|should not|without)\s+"
    r'(?:create|modify|change|edit|delete|update|calculate|compute|submit|send|upload|publish|file|execute|run)\b', re.I)
POSITIVE_CONTINUATION = re.compile(
    r'[，,；;。\n]|但|而是|改为|地(?:检查|核验|验证|查看|观察|读取)|[）)]\s*(?:记录|检查|汇总|生成)'
    r'|并(?:保留|记录|列出|生成|提供|加入)|\b(?:instead|rather|but|then)\b', re.I)
OPTIONAL_EVIDENCE = re.compile(
    r'^\s*(?:可选(?:的|地)?|按需(?:生成|提供|获取|输出)|optional(?:ly)?\b)'
    r'|[（(]\s*(?:可选|optional)\s*[）)]\s*[。.]?$', re.I)
DOCUMENT_ADDRESS = re.compile(r'^\s*(?:api\s*)?文档地址(?:与搜索入口)?\s*$', re.I)
DOCUMENT_CITATION = re.compile(r'按文档所述|[（(]\s*由(?:脚本|工具)生成[，,]\s*文档所述\s*[）)]')
FLAG_LIST = re.compile(r'^\s*(?:可选(?:的)?(?:参数|选项)|optional\s+(?:flags?|options?|arguments?))[^\n]*--[a-z]|'
                       r'^\s*(?:(?:optional|可选)\s*[:：]?\s*)?--[a-z][\w-]*\s*$', re.I)
FORMAT_REQUEST = re.compile(
    r'(?:输出|导出|返回|结果|目标)(?:的)?(?:文件)?格式|(?:输出|导出)(?:的)?(?:文件)?(?:路径|名)|'
    r'期望产出|需生成的格式|\b(?:output|export)(?: file)? (?:format|path|name)|desired output|'
    r'--(?:format|out(?:put)?)\b|(?:^|[、,，]\s*)format\s*[(（:：=]', re.I)
REQUESTED_ARTIFACT_TYPE = re.compile(
    r'^\s*(?:benötigter output[- ]typ|所需(?:的)?输出(?:形态|形式|类型)|期望(?:的)?输出(?:形态|形式|类型)|'
    r'requested (?:output type|format)|desired output (?:type|format))\s*[:：]', re.I)
OUTPUT_ALTERNATIVE = re.compile(r'或者|可选产出|或|\b(?:or|oder|alternatively)\b', re.I)
BACKGROUND = re.compile(r'是否(?:需要|应|要|生成)|询问用户是否|评估是否|计划是否|仅评估|分析是否|建议如何|\b(?:whether to|consider whether|assess whether|ask whether|suggest strategies)\b', re.I)
CLAUSE_BREAK = re.compile(r'[。；;\n]+')

INPUT_TERMS = {
    'text': '待处理文本|待分析文本|待翻译文本|待转换文本|原始文本|用户提供的文本|输入文本|文本内容|纯文本|提示词|source text|input text|plain text|text to translate|text prompt',
    'document': '原始文档|文档文件|word 文档|合同文本|协议文本|证据材料|电子文档|pdf|docx|source document|document file|input document|contract document|supporting documents',
    'url': 'url|网址|网页链接',
    'repository': '代码仓库|git 仓库|仓库路径|git repository|repository path|source repository|local repository',
    'structured_data': 'json|jsonl|csv|tsv|yaml|parquet|结构化数据',
    'image': '图片文件|图像文件|截图|参考图|png|jpeg|jpg|webp|image file|image url|screenshot|reference image',
    'audio': '音频文件|音频路径|音频片段|录音文件|录音路径|wav|mp3|flac|m4a|audio file|audio path|audio chunks',
    'video': '视频文件|视频路径|视频链接|mp4|mov|webm|video file|video url',
    'database': '数据库连接|数据库实例|database connection|database instance|database dump',
    'api_payload': '请求体|API 请求参数|request body|request payload|api payload',
    'user_constraints': '用户约束|用户指定的限制|用户提供的约束|user constraints|user-supplied constraints',
    'case_material': '案件事实|案卷|案件材料|交易文件|证明材料|陈述材料|证据清单|case file|case facts|transaction documents|verfahrensakte|beweismittel|documentos del caso|documentos probatorios',
    'source_reference': '适用法条|法律条文|适用规范文本|参考原文|来源材料|官方税表说明|参考资料文件|source material|reference documentation|governing statute|reference files|rechtsquellen|aktuelle normfassung|textos normativos',
    'project_context': '现有项目结构|当前系统状态|目标使用场景与约束|用户提供的项目背景|已有方案与约束|project context|current system configuration|existing project structure|project background',
    'research_question': '用户的研究问题|明确的研究问题|研究问题与范围|research question|research questions|specific research objective',
}
OUTPUT_TERMS = {
    'report': '报告|report|reports',
    'document': '文档|说明书|操作手册|备忘录|法律意见书|诉状草稿|答辩状草稿|合同草案|协议草案|税表草稿|docx|readme|documentation|document draft|markdown document|legal memo|legal memorandum|draft contract|draft pleading',
    'code': '源代码|完整代码|可运行代码|实现代码|代码文件|界面组件代码|前端页面代码|source code|working code|code patch|component and layout code|runnable implementation|program source files',
    'dataset': '数据集|清洗后的数据|dataset|parquet|jsonl|csv|tsv',
    'visualization': '图表|可视化图|chart|charts|visualization|plot',
    'image': '图像文件|图片文件|截图文件|生成的图片|生成的图像|png|jpeg|jpg|webp|image file|screenshot',
    'audio': '音频文件|wav|mp3|flac|m4a|audio file',
    'video': '视频文件|生成的视频|mp4|webm|video file',
    'configuration': '配置文件|生成的配置|已更新的配置|config file|configuration file|generated configurations|updated configuration|dockerfile|compose.yaml',
    'decision_or_plan': '实施计划|项目计划|迁移计划|发布计划|测试计划|行动计划|决策记录|诉讼策略|争议处置方案|申报路线图|可执行路线图|implementation plan|project plan|test plan|decision record|litigation strategy',
    'agreement_draft': '合同文本|合同条款草案|协议文本|协议草稿|协议草案|合同模板|担保协议文本|期权协议草案|vendor agreement template|agreement draft|contract draft|settlement agreement draft|vollständiger vertrag|vertragsfassung|vertragsentwurf|vereinbarungsentwurf|reusable vendor agreement template|minuta de contrato',
    'filing_draft': '诉状草稿|书面起诉状|起诉书|答辩状|抗辩书|上诉状|异议书|代理词|申请书草稿|判决书草案|court filing draft|draft pleading|pleading template|schriftsatz mit bestimmtem antrag|klageschrift|klageerwiderung|widerspruchsschreiben|ausformulierter kostenfestsetzungsantrag|motivo de apelación|petição inicial|minuta fundamentada',
    'assessment_findings': '核查结论|核查结果|审查成果|审查报告|审查结论|审查产物|评审结论|合规结论|审计发现|风险评级|检查结果清单|prüfungsergebnis|prüfprodukt|prüfergebnis|klauselampel|risikoampel|prüfvermerk|einreichungsreife-ampel|review findings|audit findings|assessment findings|score de risco',
    'assessment_matrix': '审查矩阵|案件矩阵|构成要件矩阵|要件矩阵|举证矩阵|事实矩阵|风险矩阵|合规矩阵|争点矩阵|prüfmatrix|tatbestandsmatrix|tatsachenmatrix|anspruchsmatrix|fallbezogene matrix|belegmatrix|quellenmatrix|risikomatrix|norm / tatsache / beleg / wertung / gegenargument|risk matrix|assessment matrix|evidence matrix|matriz de riesgos|matriz de riscos|matriz de análisis|' + REVIEW_MATRIX_VARIANTS,
    'checklist': '核查清单|检查清单|提交清单|申请材料清单|验收清单|核验清单|备查清单|准备清单|审查清单|prüfcheckliste|checkliste|review checklist|filing checklist|validation checklist|checklist|lista de verificación|lista de verificação',
    'tax_computation': '应纳税额|应纳税所得额|预扣税额|预提税额|缴费金额|税款计算|预缴金额|雇员缴费金额|雇主缴费总额|salary tax|taxable salary|taxable income|tax due|tax computation|tax amount|withheld tax amount|employer contribution amount|employee contribution total|steuerbetrag|steuerberechnung|impuesto calculado|cálculo del impuesto',
    'implementation_artifact': '已编译的|编译所得|可执行二进制|安装包|编译产物|wasm 文件|compiled binary|compiled artifact|compiled module|distribution package',
    'scope_determination': '适用性判断|是否适用的结论|合规性判断|身份认定结论|会计分类结论|税务处理意见|applicability determination|eligibility determination|residency analysis|tax treatment determination|zuständigkeitsentscheidung|verfassungswidrig oder verfassungsgemäß|anwendbarkeitsprüfung',
    'follow_up_recommendations': '后续行动建议|后续开示建议|优先行动项|下一步行动|行动优先级|整改措施清单|可执行步骤与建议|prioritized action items|recommended next steps|actionable recommendations|implementation recommendations|handlungs­empfehlung|handlungsempfehlung|konkrete nächste schritte|recomendaciones prioritarias',
    'missing_materials': '缺失材料清单|缺件清单|缺失文件清单|材料缺口清单|待补材料列表|证据缺口清单|证据缺口说明|fehlende unterlagen liste|lückenliste|nachforderungsliste|missing documents list|list of missing evidence',
    'written_reply': '书面答复|回应草稿|回函草案|客户通知文案|客户答复模板|客户信函草稿|回复模板|通知草稿|rückfrageschreiben|antwortentwurf|mandantenbrief|draft reply|written response|response template|draft notice',
    'connection_status': '连接状态|经验证的连接|已核验的连接状态|账号连接状态|connection status|verified rube mcp availability|connection confirmed|active connector status',
    'technical_design': '技术设计方案|界面设计方案|设计规格|架构设计图|自动化架构|系统上下文图|表结构设计|数据模型图|接口契约|technical design specification|design specification|architecture diagram|automation architecture|system context map|database schema design',
    'requirements_brief': '需求说明|产品需求文档|用户故事|验收标准清单|需求摘要|范围与非目标|clarified brief|decision boundaries|product requirements document|user stories with acceptance criteria|requirements brief',
    'edited_copy': '改写文本|重写文本|简化重讲文本|润色稿|审定文案|已编辑副本|变更摘要|shortened response|revised text|rewritten copy|edited copy|change summary|simplified version',
    'clause_revision': '条款修订稿|条款替代文本|合同红线版|红线修订|条款替代措辞|合同条款对照|ersatzformulierung|änderungsfassung|vertragsredline|redline|contract revisions|replacement clauses|revised contract wording',
    'negotiation_position': '谈判立场|谈判底线|谈判备选方案|和解条件区间|verhandlungsposition|verhandlungsstrategie|negotiation position|settlement range|negotiation alternatives',
    'legal_reasoning': '法律论证摘要|简明法律理由|审查理由|可提交的法律论证|gerichtsfeste kurzbegründung|rechtliche begründung|kurzbegründung|landesrechtliche stellungnahme|legal reasoning summary|reasoned legal position',
    'validation_result': '验证结果|校验结果|测试验收结果|通过或失败的判定|测试执行结果|validation results|verification results|test outcome|completed test results|validierungsergebnis',
    'structured_minutes': '会议纪要|董事会纪要|股东会纪要|表决记录|会议记录|besprechungsprotokoll|sitzungsprotokoll|会议决议记录|meeting minutes|board minutes|voting record',
    'open_questions': '需确认事项清单|待确认问题清单|待补查问题|未解决问题清单|offene punkte|offene fragen|open questions list|unresolved issues list|points to verify',
    'inventory_list': '资料清单|材料清单|组件清单|资源清单|内容清单|假设清单|启动清单|候选清单|问题清单|证据清单|变更清单|变量列表|链接列表|条目列表|项目列表|附件列表|页面清单|页面列表|项目清单|地址清单|文件清单|结果列表|目录清单|维护清单|记录清单|附件目录|anlagenverzeichnis|quellenverzeichnis|dokumentenverzeichnis|tabellarisches verzeichnis|inventory list|list of records|list of files|list of links|asset inventory|component inventory|item inventory',
    'brief_or_memo': '备忘录|简报|简要陈述|决策备忘|摘要说明|briefing note|written brief|memo|aktenvermerk|kurzvermerk|research brief|decision brief|case brief',
    'comparison_table': '对照表|比较表|映射表|对比矩阵|比较矩阵|步骤映射|comparison table|mapping table|comparison matrix|vergleichstabelle|zuordnungstabelle',
    'diagram': '架构示意图|流程图|关系图|网络拓扑图|交互流程图|diagram file|flow diagram|data flow diagram|sequence diagram|mermaid diagram|plantuml diagram|flussdiagramm',
    'issue_draft': '工单草稿|问题单草稿|缺陷工单|github issue draft|bug report draft|draft issue body|draft bug ticket',
}
ARTIFACTS = {
    'input_kind': {**{key: term_pattern(terms.casefold()) for key, terms in INPUT_TERMS.items()},
                   'spreadsheet': SPREADSHEET_PATTERN},
    'output_kind': {**{key: term_pattern(terms) for key, terms in OUTPUT_TERMS.items()},
                    'spreadsheet': SPREADSHEET_PATTERN},
}
INPUT_EXCLUSIONS = {
    'spreadsheet': re.compile(r'(?:电子表格|表格|spreadsheet|workbook)[\s_-]*(?:id|标识|编号)|'
                              r'^表格文件[（(](?:如\s*)?(?:fits|hdf5|votable)|可用计算器[、，,]\s*电子表格', re.I),
    'repository': re.compile(r'(?:git\s*)?(?:代码)?仓库(?:状态|历史|元数据)|repository\s+(?:state|status|metadata)|独立于.{0,12}仓库', re.I),
    'image': re.compile(r'图片格式|图像格式|截图能力|image format|svg rendering', re.I),
}
OUTPUT_EXCLUSIONS = {'document': re.compile(r'文档(?:链接|入口|位置)|interactive api documentation at', re.I),
                     'assessment_matrix': re.compile(r'^\s*(?:作为|供|用于)(?:生成|编制)?\s*(?:后续|进一步)', re.I),
                     'filing_draft': re.compile(r'起诉书(?:期限|送达日期|名称|编号)|答辩状(?:期限|提交日期)|自动检索的', re.I),
                     'checklist': re.compile(r'(?:核查|检查|提交|审查|办理)清单的?(?:模板位置|链接)|checklist (?:link|url|location)', re.I),
                     'inventory_list': re.compile(r'(?:清单|列表)(?:的)?(?:链接|路径|下载地址)|list (?:link|location|url)', re.I),
                     'brief_or_memo': re.compile(r'(?:备忘录|简报)的?(?:链接|路径|下载地址)|(?:memo|brief) (?:link|level|location|url)', re.I),
                     'structured_minutes': re.compile(r'会议记录的?(?:采集权限|录音设置)|meeting minutes (?:url|link|location)', re.I),
                     'issue_draft': re.compile(r'草稿的?(?:链接|找到位置)|issue draft (?:url|link|location)', re.I)}
ACTION_EXPLICIT = {key: re.compile(pattern, re.I) for key, pattern in {
    'test': r'(?:编写|撰写|生成|新增|补充|设计|实现)[^，。；]{0,24}(?:测试|用例)(?!报告|结果|总结|清单|统计)|\b(?:write|create|generate|add|implement)\b[^.;]{0,32}\btests?\b(?!\s+(?:report|results?|summary|statistics))',
    'ci': r'(?:配置|设置|搭建|创建|设计|接入)[^，。；]{0,18}(?:(?<![a-z0-9])ci(?![a-z0-9])|持续集成|自动化测试流水线)|\b(?:set up|configure|create|generate|build)\b[^.;]{0,28}\bci\b',
    'slides': r'(?:制作|生成|创建|设计|编排)[^，。；]{0,14}(?:演示文稿|幻灯片)|\b(?:create|generate|build|design)\b[^.;]{0,28}\b(?:slides|slide deck|presentation)\b',
    'analyze': r'(?:^|[，。；,;：:]\s*|并|再)分析数据|对[^，。；]{0,18}数据进行分析|开展数据分析|进行探索性分析|\b(?:analyze|analyse|explore)\b[^.;]{0,24}\bdata\b|\b(?:perform|run|conduct)\b[^.;]{0,28}\bdata analysis\b',
}.items()}
ACTION_PATTERNS = {**TAG_PATTERNS['action'], **{key: term_pattern(terms) for key, terms in FOCUS_TERMS.items()},
                   **ACTION_EXPLICIT}
ACTION_CLAUSES = re.compile(r'[^。；;\n]+')
BACKGROUND_ACTION = re.compile(r'^\s*(?:如果|倘若|当.|若.|避免|警惕|防止|无需|不必|不应|禁止|作为参考|示例|提议|考虑是否|(?:列出|说明)(?:擅长项|可做事项)|(?:所需|预期)输出|\bwhen\b|\bif\b|\bavoid\b|\bfor example\b)', re.I)
ACTION_EXAMPLE = re.compile(r'^\s*(?:例如|比如|示例|作为参考|\bfor example\b|\be\.g\.)', re.I)
COMMA = re.compile(r'[^，,]+')
MORE_TOOLS = {
    'rube_mcp': ('Rube MCP', 'rube mcp'),
    'composio': ('Composio', 'composio'),
    'aws': ('AWS', 'aws|amazon web services'),
    'azure': ('Azure', 'azure|microsoft azure'),
    'gcp': ('Google Cloud', 'google cloud|gcp'),
    'terraform': ('Terraform', 'terraform'),
    'nodejs': ('Node.js', 'node.js|nodejs|node js'),
    'typescript': ('TypeScript', 'typescript'),
    'git': ('Git', 'git'),
    'ffmpeg': ('FFmpeg', 'ffmpeg'),
    'github': ('GitHub', 'github'),
    'feishu': ('飞书', '飞书|lark developer'),
    'gdrive': ('Google Drive', 'google drive|谷歌云端硬盘'),
    'microsoft_word': ('Microsoft Word', 'microsoft word|ms word'),
    'claude_code': ('Claude Code', 'claude code'),
    'codex': ('Codex', 'codex|codex cli'),
    'opencode': ('OpenCode', 'opencode'),
    'cursor': ('Cursor', 'cursor editor|cursor ide|cursor agent|cursor rules|cursor project|cursor rules file'),
    'gmail': ('Gmail', 'gmail'),
    'google_calendar': ('Google Calendar', 'google calendar|谷歌日历'),
    'remotion': ('Remotion', 'remotion'),
    'rust': ('Rust', 'rust'),
    'kotlin': ('Kotlin', 'kotlin'),
}
SCENARIOS = {
    'case_intake': ('受理新事项时',
        r'在(?:准备|开始|首次)?(?:受理|接收|接手)(?:新)?(?:委托|案件|客户事项)(?:之前|时|后)|新委托.{0,8}(?:入档|初筛)|\b(?:at intake|new matter intake|on receiving a new case|mandatsannahme|erstaufnahme)\b'),
    'before_court_filing': ('向法院或机构递交前',
        r'向.{0,16}(?:法院|主管机关|行政机关)(?:提交|递交)[^。；，]{0,20}(?:之前|前)|(?:提交|递交)(?:诉状|起诉书|异议书|申报材料)前|\b(?:before filing (?:a claim|an appeal|a tax return)|before submitting to the court|vor klageerhebung|vor einreichung (?:der klage|des antrags))\b'),
    'contract_negotiation': ('合同谈判或签订阶段',
        r'(?:合同|协议)(?:拟定|签订|签署|谈判|协商)(?:前|期间|阶段|时)|(?:谈判|签署|签订)(?:合约|合同|协议)(?:前|时)|\b(?:during contract negotiations?|before signing (?:an agreement|a contract)|vertragsverhandlungen|vor vertragsabschluss)\b'),
    'dispute_and_appeal': ('有争议或需要救济时',
        r'(?:发生|出现|处理|面临)(?:具体)?(?:争议|诉讼|行政申诉)|收到(?:起诉状|行政决定|裁定|异议通知)(?:时|后)|需要(?:申诉|提起诉讼|上诉|行政复议)|\b(?:when disputing|when facing a claim|after receiving (?:a complaint|an administrative decision)|wenn ein widerspruch|bei streitigkeiten)\b'),
    'tax_reference_check': ('查询税率与申报规则时',
        r'(?:需要|当用户|在).{0,18}(?:查询|了解|核实|确认|查阅).{0,22}(?:税率|税制|申报期限|税务规则)|\b(?:when seeking|when looking up|when checking)\b[^.;]{0,42}\b(?:tax rates?|tax rules|tax overview|tax year|withholding rates?|filing obligations?)\b'),
    'financial_close': ('期末结账阶段',
        r'(?:月末|月结|年末|年结|财年末|期末)(?:结账|对账|汇总|关账|封账)|在关账前|\b(?:month-end close|year-end close|period-end close|monatsschluss|jahresabschlussprüfung)\b'),
    'after_change': ('变更、修复或升级后',
        r'(?:升级|改版|发布|变更|迁移|修复|版本更新)(?:完成)?后(?:的|进行|需要|先|再次|重新|核验|复查|回归|观察)|\b(?:after deployment|after a change|after an upgrade|after migration|after applying a fix|after upgrading)\b'),
    'first_setup': ('首次配置或接入时',
        r'首次(?:安装|部署|配置|接入|连接|初始化)(?:前|时|后)?|第一次(?:启用|接入|配置|安装)|\b(?:on first setup|during initial setup|initial configuration|first installation|when connecting for the first time)\b'),
    'performance_issue': ('出现性能问题时',
        r'(?:出现|遇到|遇见)(?:明显|严重)?(?:性能回退|性能退化|运行缓慢|延迟升高|延迟飙升|内存异常)|(?:定位|评估|验证)(?:性能回退|性能退化)|\b(?:when performance degrades|performance regression|high latency symptoms|slow response times)\b'),
}
EXTRA_REQUIREMENTS = {
    'human_confirmation': ('需要明确确认',
        r'(?:须|必须|需要)(?:先)?(?:取得|获取|得到)(?:用户|负责人|人工)(?:明确)?(?:确认|批准|授权)|经(?:用户|人工|负责人)(?:明确)?(?:确认|批准|授权)后|在获得(?:用户|人工|负责人)(?:明确)?(?:确认|批准|授权)后|\b(?:after explicit approval|once the user confirms|requires explicit approval|only after human approval|only with user approval)\b'),
}
SCENARIO_PATTERNS = {key: re.compile(source, re.I) for key, (_, source) in SCENARIOS.items()}
EXTRA_REQUIREMENT_PATTERNS = {key: re.compile(source, re.I) for key, (_, source) in EXTRA_REQUIREMENTS.items()}
EVIDENCE_TOOL_PATTERNS = {**TAG_PATTERNS['tool'], **{key: term_pattern(aliases) for key, (_, aliases) in MORE_TOOLS.items()}}
EVIDENCE_TOOLS = {**TOOL_TAGS, **MORE_TOOLS}
TOOL_EXCLUSIONS = {
    'feishu': re.compile(r'飞书报告(?!\s*(?:api|机器人))', re.I),
    'git': re.compile(r'\bgit-cliff\b', re.I),
}
TOOL_USE = re.compile(r'使用|借助|通过|依赖|需要|必须|配置|调用|操作|运行|安装|以.{0,18}为基础|\b(?:use[sd]?|using|via|with|requires?|install|run|configure|built with|depends on)\b', re.I)
TOOL_CONTEXT = re.compile(r'(?:项目|环境|依赖|运行时|客户端|集群|\b(?:runtime|environment|dependency|fixture|cluster|cli)\b)', re.I)
FIGMA_WORKSPACE = re.compile(r'(?:在|于)\s*figma\s*(?:中|内|里)|\bin figma\b', re.I)
TOOL_BACKGROUND = re.compile(r'兼容|迁移自|替代|示例|^目标使用场景|\b(?:compatible with|compatibility with|alternative to|for example)\b', re.I)
TOOL_CLAUSE = re.compile(r'[，,；;。]+')


def tool_evidence(text, label, field):
    for clause in TOOL_CLAUSE.split(text):
        folded = clause.casefold()
        if not EVIDENCE_TOOL_PATTERNS[label].search(folded) or TOOL_BACKGROUND.search(clause):
            continue
        excluded = TOOL_EXCLUSIONS.get(label)
        if excluded and not EVIDENCE_TOOL_PATTERNS[label].search(excluded.sub('', folded)):
            continue
        if tool_role_from_text(clause, label, EVIDENCE_TOOLS) in ('example', 'prohibited'):
            continue
        if label == 'excel':
            if EXCEL_APPLICATION.search(clause):
                return clause.strip()
        elif (TOOL_USE.search(clause) or TOOL_CONTEXT.search(clause)
              or (label == 'figma' and field == 'goal' and FIGMA_WORKSPACE.search(clause))
              or (label == 'playwright' and re.search(r'测试|tests?', clause, re.I))
              or (field == 'inputs' and EVIDENCE_TOOL_PATTERNS[label].fullmatch(folded.strip()))):
            return clause.strip()
    return None


def evidence_values():
    values = {dimension: {tag: value_label(dimension, tag) for tag in tags}
              for dimension, tags in value_catalog().items()}
    values['task_action'].update({key: label for key, (label, _) in TASK_ACTIONS.items()})
    values['tools'].update({key: label for key, (label, _) in MORE_TOOLS.items()})
    values['scenario'].update({key: label for key, (label, _) in SCENARIOS.items()})
    values['requirements'].update({key: label for key, (label, _) in EXTRA_REQUIREMENTS.items()})
    values['kind']['test_fixture'] = '测试样本'
    values['kind']['capability_overview'] = '能力说明'
    values['kind']['security_evaluation'] = '安全评估材料'
    values['input_kind']['case_material'] = '案件或审查材料'
    values['input_kind'].update({'source_reference': '原始规范或参考资料', 'project_context': '现有项目背景与环境信息',
                                 'research_question': '研究问题与目标'})
    values['output_kind'].update({
        'agreement_draft': '协议或合同草案', 'filing_draft': '诉讼或申请文书',
        'assessment_findings': '审查结论或发现', 'assessment_matrix': '审查或证据矩阵',
        'checklist': '检查或办理清单', 'tax_computation': '税务或缴费计算结果',
        'implementation_artifact': '编译或打包产物',
        'scope_determination': '适用性或范围判定', 'follow_up_recommendations': '后续行动建议',
        'missing_materials': '待补材料清单', 'written_reply': '书面答复或通知',
        'connection_status': '集成连接状态', 'technical_design': '技术设计与接口规格',
        'requirements_brief': '需求说明与验收要求', 'edited_copy': '改写或编辑文稿',
        'clause_revision': '条款或文本修订对照', 'negotiation_position': '谈判立场与条件',
        'legal_reasoning': '审查或法律论证', 'validation_result': '验证或测试结果',
        'structured_minutes': '会议纪要或表决记录', 'open_questions': '待核对问题清单',
        'inventory_list': '结构化条目清单', 'brief_or_memo': '简报或备忘录',
        'comparison_table': '对照或映射表', 'diagram': '关系或流程图', 'issue_draft': '工单或缺陷报告草稿',
    })
    return values


def more_action_evidence(goal):
    for sentence in ACTION_CLAUSES.findall(goal):
        if ACTION_EXAMPLE.match(sentence):
            continue
        for part in COMMA.findall(sentence):
            clause = part.strip()
            if NEGATION.search(clause) or NEGATED_ACTION.match(clause) or BACKGROUND_ACTION.match(clause):
                continue
            for label, pattern in MORE_ACTIONS.items():
                if pattern.search(clause):
                    yield label, clause
        # German uses a comma between the request to check and the condition.
        opening = sentence.strip()
        eligibility = MORE_ACTIONS['check_eligibility'].match(opening)
        if eligibility and ',' in eligibility[0] and not NEGATION.search(opening):
            yield 'check_eligibility', opening


def only_references_document(text):
    if DOCUMENT_ADDRESS.fullmatch(text):
        return True
    remainder, references = DOCUMENT_CITATION.subn('', text)
    return references > 0 and not ARTIFACTS['output_kind']['document'].search(remainder.casefold())


def task_evidence(task):
    """Yield one literal clue per tag and task. Input and output use separate source fields."""
    rows = {}

    def add(dimension, label, field, text, role=None):
        rows.setdefault((dimension, label), (dimension, label, field, text, role))

    goal = task['goal'].strip()
    when = task['applicability'].strip()
    for dimension, field, items in (('input_kind', 'inputs', task.get('inputs') or []),
                                    ('output_kind', 'outputs', json.loads(task['outputs']))):
        for item in items:
            if NEGATION.search(item) or (field == 'inputs' and FORMAT_REQUEST.search(item)):
                continue
            if field == 'outputs' and REQUESTED_ARTIFACT_TYPE.search(item):
                continue
            folded = item.casefold()
            role = None
            if OPTIONAL_EVIDENCE.search(item):
                role = 'optional'
            elif field == 'outputs' and OUTPUT_ALTERNATIVE.search(item):
                role = 'alternative'
            for label, pattern in ARTIFACTS[dimension].items():
                exclusion = (INPUT_EXCLUSIONS if field == 'inputs' else OUTPUT_EXCLUSIONS).get(label)
                if field == 'outputs' and label == 'document' and only_references_document(item):
                    continue
                if field == 'inputs' and label == 'structured_data' and FLAG_LIST.search(item):
                    continue
                if pattern.search(folded) and not (exclusion and exclusion.search(item)):
                    add(dimension, label, field, item, role)

    if goal and not (NEGATED_ACTION.match(goal) or NEGATION.search(goal) or BACKGROUND.search(goal)):
        folded = goal.casefold()
        for label, pattern in ACTION_PATTERNS.items():
            if pattern.search(folded):
                add('task_action', label, 'goal', goal)
    for label, clause in more_action_evidence(goal):
        add('task_action', label, 'goal', clause)
    if not any(dimension == 'task_action' for dimension, _ in rows):
        for step in task.get('steps') or []:
            for label, clause in more_action_evidence(step):
                add('task_action', label, 'steps', clause)

    for text, field in ((goal, 'goal'), *((item, 'inputs') for item in task.get('inputs') or [])):
        if not text or NEGATION.search(text) or BACKGROUND.search(text) or FORMAT_REQUEST.search(text):
            continue
        folded = text.casefold()
        for label, pattern in EVIDENCE_TOOL_PATTERNS.items():
            if pattern.search(folded) and (quote := tool_evidence(text, label, field)):
                add('tools', label, field, quote, 'optional' if OPTIONAL_EVIDENCE.search(quote) else None)

    for clause in CLAUSE_BREAK.split(when):
        if NEGATION.search(clause):
            continue
        for label, pattern in SCENARIO_PATTERNS.items():
            if pattern.search(clause):
                add('scenario', label, 'applicability', clause.strip(), 'conditional')
        for (dimension, label), pattern in ADDITIONAL_PATTERNS.items():
            if dimension == 'scenario' and pattern.search(clause.casefold()):
                add(dimension, label, 'applicability', clause.strip(), 'conditional')
    for text, field in ((goal, 'goal'), (when, 'applicability')):
        if text and not NEGATION.search(text):
            for label in ('authentication', 'network', 'permission'):
                if quote_mentions('requirements', label, text):
                    add('requirements', label, field, text)
            for label, pattern in EXTRA_REQUIREMENT_PATTERNS.items():
                if pattern.search(text):
                    add('requirements', label, field, text, 'conditional')
        for quote, role in file_overwrite_evidence(text):
            add('side_effects', 'file_overwrite', field, quote, role)
    return rows.values()


def refresh_literal_evidence(index, catalogue):
    """Apply precise quote-based corrections when replaying a previously generated index."""
    remove, optional = [], []
    rows = index.execute('''SELECT E.skill,E.task_position,E.dimension,E.value_id,E.quote,E.role
                            FROM evidence E LEFT JOIN completion_evidence P
                            USING (skill,task_position,dimension,value_id)
                            WHERE P.skill IS NULL AND E.dimension IN ('task_action','input_kind','output_kind','tools')''')
    for skill, task, dimension, value, quote, role in rows:
        key = skill, task, dimension, value
        if (dimension == 'task_action' and NEGATED_ACTION.match(quote)
                and not POSITIVE_CONTINUATION.search(quote.rstrip(' 。.'))):
            remove.append(key)
        elif dimension == 'output_kind' and value == 'document' and only_references_document(quote):
            remove.append(key)
        elif dimension == 'input_kind' and value == 'structured_data' and FLAG_LIST.search(quote):
            remove.append(key)
        elif dimension != 'task_action' and role is None and OPTIONAL_EVIDENCE.search(quote):
            optional.append(key)
    key_sql = ' WHERE skill=? AND task_position=? AND dimension=? AND value_id=?'
    index.executemany('DELETE FROM evidence' + key_sql, remove)
    index.executemany("UPDATE evidence SET role='optional'" + key_sql, optional)
    affected = {row[0] for row in remove if not index.execute(
        "SELECT 1 FROM evidence WHERE skill=? AND dimension<>'kind'", (row[0],)).fetchone()}
    restored = set()
    if affected:
        skills, _ = load_catalog(catalogue, ids=sorted(affected))
        errors = attach_normalized_inputs(catalogue, skills)
        for skill in skills:
            rid = skill['id']
            expected = index.execute('SELECT record_sha256 FROM input_sources WHERE skill=?', (rid,)).fetchone()
            if rid in errors or not expected or skill.get('input_evidence', {}).get('record_sha256') != expected[0]:
                raise ValueError(f'Cannot verify updated task evidence for {rid}')
            facts = [(rid, task['position'], *fact) for task in skill['tasks'] for fact in task_evidence(task)]
            index.executemany('INSERT OR IGNORE INTO evidence VALUES (?,?,?,?,?,?,?)', facts)
            if facts:
                restored.add(rid)
    return {'removed': len(remove), 'explicit_optional': len(optional), 'recovered_task_evidence': len(restored),
            'material_only': len(affected - restored)}


def refresh_search_evidence(index, catalogue):
    """Replay improved search clues from saved tasks against a completion snapshot."""
    design = ('task_action', 'structure_design')
    tool = ('tools', 'figma')
    citation = ('task_action', 'verify_source_support')
    findings = ('task_action', 'document_findings')
    matrix = ('output_kind', 'assessment_matrix')
    matrix_aliases = term_pattern(REVIEW_MATRIX_VARIANTS)
    targets = defaultdict(set)
    with closing(connect_readonly(catalogue)) as source:
        rows = source.execute('SELECT skill,position,goal,outputs FROM catalog_tasks')
        for rid, position, goal, outputs in rows:
            if EVIDENCE_TOOL_PATTERNS['figma'].search(goal.casefold()):
                targets[rid, position].update((design, tool))
            if MORE_ACTIONS[citation[1]].search(goal):
                targets[rid, position].add(citation)
            if matrix_aliases.search(outputs.casefold()):
                targets[rid, position].update((findings, matrix))
    ids = sorted({rid for rid, _position in targets})
    added = removed = 0
    for start in range(0, len(ids), 512):
        skills, _ = load_catalog(catalogue, ids=ids[start:start + 512])
        errors = attach_normalized_inputs(catalogue, skills, include_material_kind=True)
        for skill in skills:
            rid = skill['id']
            expected = index.execute('SELECT record_sha256 FROM input_sources WHERE skill=?', (rid,)).fetchone()
            if rid in errors or (expected and expected[0] != skill['input_evidence']['record_sha256']):
                raise ValueError(f'Cannot verify updated search evidence for {rid}')
            for task in skill['tasks']:
                position = task['position']
                refresh = targets.get((rid, position))
                if not refresh:
                    continue
                facts = [fact for fact in task_evidence(task) if fact[:2] in refresh]
                if design in refresh and not any(fact[:2] == design for fact in facts):
                    removed += index.execute('''DELETE FROM evidence WHERE skill=? AND task_position=?
                        AND dimension=? AND value_id=? AND NOT EXISTS (
                            SELECT 1 FROM completion_evidence P WHERE P.skill=evidence.skill
                            AND P.task_position=evidence.task_position AND P.dimension=evidence.dimension
                            AND P.value_id=evidence.value_id)''', (rid, position, *design)).rowcount
                added += index.executemany('INSERT OR IGNORE INTO evidence VALUES (?,?,?,?,?,?,?)',
                                           [(rid, position, *fact) for fact in facts]).rowcount
                if facts and not expected:
                    index.execute('INSERT OR IGNORE INTO input_sources VALUES (?,?)',
                                  (rid, skill['input_evidence']['record_sha256']))
    return {'added': added, 'removed': removed}


def catalogue_stamp(con):
    row = con.execute("SELECT value FROM meta WHERE key = 'as_of'").fetchone()
    return row[0] if row else None


def build_index(catalogue, destination):
    catalogue, destination = Path(catalogue).resolve(), Path(destination).resolve()
    if catalogue == destination:
        raise ValueError('Choose a separate path for the evidence index')
    with closing(connect_readonly(catalogue)) as source:
        stamp = catalogue_stamp(source)
    if not stamp:
        raise ValueError('The catalogue has no version stamp')
    skills, _ = load_catalog(catalogue)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=destination.parent, delete=False) as pending:
        staged = Path(pending.name)
    counts = Counter()
    try:
        with closing(sqlite3.connect(staged)) as con, con:
            con.executescript('''
                CREATE TABLE meta (version TEXT, catalogue_stamp TEXT, report TEXT);
                CREATE TABLE input_sources (skill TEXT PRIMARY KEY, record_sha256 TEXT) WITHOUT ROWID;
                CREATE TABLE evidence (
                    skill TEXT, task_position INTEGER, dimension TEXT, value_id TEXT,
                    field TEXT, quote TEXT, role TEXT,
                    PRIMARY KEY (skill, task_position, dimension, value_id)
                ) WITHOUT ROWID;
            ''')
            for start in range(0, len(skills), 512):
                batch = skills[start:start + 512]
                failed = attach_normalized_inputs(catalogue, batch, include_material_kind=True)
                counts['input_source_errors'] += len(failed)
                for skill in batch:
                    counts['scanned_tasks'] += len(skill['tasks'])
                    rows = [(skill['id'], task['position'], *item) for task in skill['tasks'] for item in task_evidence(task)]
                    if rows:
                        counts['with_task_tags'] += 1
                    kind = material_kind(skill) if skill['id'] not in failed else None
                    if kind:
                        label, field, quote = kind
                        rows.append((skill['id'], 0, 'kind', label, field, quote, None))
                    if rows:
                        counts['tagged'] += 1
                        counts['facts'] += len(rows)
                        con.executemany('INSERT INTO evidence VALUES (?,?,?,?,?,?,?)', rows)
                        if skill.get('input_evidence'):
                            con.execute('INSERT INTO input_sources VALUES (?,?)',
                                        (skill['id'], skill['input_evidence']['record_sha256']))
            con.execute('CREATE INDEX evidence_by_tag ON evidence (dimension, value_id, skill, task_position)')
            report = {'version': VERSION, 'catalogue_as_of': json.loads(stamp), 'representatives': len(skills),
                      'scanned_tasks': counts['scanned_tasks'], 'tagged': counts['tagged'], 'facts': counts['facts'],
                      'input_source_errors': counts['input_source_errors'], 'with_task_tags': counts['with_task_tags'],
                      'by_dimension': dict(con.execute(
                          'SELECT dimension, COUNT(DISTINCT skill) FROM evidence GROUP BY dimension'))}
            con.execute('INSERT INTO meta VALUES (?, ?, ?)', (VERSION, stamp, json.dumps(report)))
        with closing(connect_readonly(catalogue)) as source:
            if catalogue_stamp(source) != stamp:
                raise ValueError('The catalogue changed while the evidence index was built')
        staged.replace(destination)
        return report
    finally:
        staged.unlink(missing_ok=True)


@contextmanager
def open_index(catalogue_connection, path):
    if not path.is_file():
        yield None
        return
    index = None
    try:
        index = connect_readonly(path)
        row = index.execute('SELECT version, catalogue_stamp FROM meta').fetchone()
        if not row or row['version'] not in COMPATIBLE_VERSIONS or row['catalogue_stamp'] != catalogue_stamp(catalogue_connection):
            index.close()
            index = None
    except sqlite3.Error:
        if index:
            index.close()
        index = None
    try:
        yield index
    finally:
        if index:
            index.close()


def rejected_evidence(annotations):
    rejected = set()
    for annotation in annotations:
        for fact in annotation.get('facts', []):
            if fact.get('review_decision') != 'reject':
                continue
            scope = fact.get('scope') or {}
            position = scope.get('task_position')
            if scope.get('level') == 'skill' or type(position) is int:
                rejected.add((annotation['record_id'], fact.get('dimension'), fact.get('value_id'), position))
    return rejected


def unrejected_evidence(rows, rejected):
    for row in rows:
        key = (row['skill'], row['dimension'], row['value_id'])
        if (*key, row['task_position'] or None) not in rejected and (*key, None) not in rejected:
            yield row


def match_evidence(index, annotations, filters, same_task):
    """Return one matching position, joining across sources only at the same position."""
    clauses = []
    known = evidence_values()
    rejected = rejected_evidence(annotations) if index is not None else set()
    for dimension, value in filters:
        if dimension not in known or value not in known[dimension]:
            return {}
        locations = defaultdict(set)
        if index is not None:
            rows = index.execute('SELECT skill, task_position, dimension, value_id FROM evidence '
                                 'WHERE dimension = ? AND value_id = ?', (dimension, value))
            for row in unrejected_evidence(rows, rejected):
                locations[row['skill']].add(row['task_position'] or None)
        for annotation in annotations:
            for fact in annotation.get('facts', []):
                if satisfies(fact, dimension, {value}, 'any'):
                    scope = fact.get('scope') or {}
                    if scope.get('level') == 'skill':
                        locations[annotation['record_id']].add(None)
                    elif type(scope.get('task_position')) is int:
                        locations[annotation['record_id']].add(scope['task_position'])
        clauses.append(locations)
    if not clauses:
        return {}
    result = {}
    for skill in set.intersection(*(set(locations) for locations in clauses)):
        positions = [locations[skill] for locations in clauses]
        required = [group for group in positions if None not in group]
        common = (set.intersection(*required) if required else set.union(*positions)) if same_task else set.union(*positions)
        if common:
            result[skill] = min((position for position in common if position is not None), default=None)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, default=Path('data/library/catalog.sqlite3'))
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    print(json.dumps(build_index(args.database, args.out or args.database.with_name(FILENAME)), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
