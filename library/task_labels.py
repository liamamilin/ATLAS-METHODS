"""Multilingual task actions with phrases that identify the work being done."""
import re


TASK_ACTIONS = {
    'interpret_law': ('分析法律适用',
        r'(?:判断|明确|确定|审查|分析|识别|评估)(?:其|相关|所涉|本案|具体|是否|应|何种|适用的?){0,4}'
        r'(?:法律适用|法律依据|法律关系|法律责任|法律效力|法律后果|适用范围|生效时间|法条|法定要件|管辖权|请求权|民事责任|刑事责任|权利义务)'
        r'|法律分析|逐项适用.{0,12}(?:要件|条款)|\b(?:assess|determine|analy[sz]e|apply|interpret)\b[^.;]{0,34}'
        r'\b(?:applicable law|legal basis|legal requirements?|legal consequences?|liability|jurisdiction|statutory requirements?)\b'
        r'|\b(?:rechtliche würdigung|rechtliche einordnung|anspruchsgrundlage prüfen|tatbestandsmerkmale prüfen|anwendbares recht ermitteln)\b'),
    'draft_legal': ('起草法律文件',
        r'(?:起草|拟定|撰写|生成|准备|制作|形成|(?<!所需)(?<!预期)输出)[^。；，]{0,30}(?:诉状|起诉书|答辩状|抗辩书|代理词|裁定书|判决书|法律意见|法律备忘录|法律文件|法律文书|法律函|合同(?!终止|解除|届满|到期|风险|管理)|协议书|申诉书|上诉状|申报文书|答复函|披露函|正式申诉)'
        r'|\b(?:draft|prepare|write|generate|compose)\b[^.;]{0,38}\b(?:pleading|brief|legal memorandum|legal memo|notice of appeal|patent specification|legal opinion|petition|complaint|settlement agreement)\b'
        r'|\b(?:klageschrift|klageerwiderung|schriftsatz|rechtsgutachten|kündigungsschreiben|widerspruchsschreiben)\b[^.;]{0,32}\b(?:entwerfen|erstellen|formulieren|vorbereiten|verfassen)\b'
        r'|\b(?:erstellt|entwirft|formuliert)\b[^.;]{0,60}\b(?:schriftsatz|klageschrift|klageerwiderung|rechtsgutachten)\b'),
    'document_findings': ('形成审查结论',
        r'(?:形成|出具|产出|完成|输出|记录|汇总)[^。；，]{0,22}(?:审查结论|评审结论|判断结论|审查成果|审查结果|审查矩阵|审查意见|评审意见|审查清单)'
        r'|\b(?:draw|document|prepare|summari[sz]e|deliver)\b[^.;]{0,30}\b(?:review findings|review conclusions?|assessment findings)\b'
        r'|\b(?:prüfprodukt|prüfergebnis|prüfungsergebnis|prüfmatrix|entscheidungsvorlage|prüf- oder entscheidungsmatrix)\b[^.;]{0,85}\b(?:erstellen|dokumentieren|ableiten|ausgeben|formulieren|aufbereiten|liefern)\b'),
    'review_agreement': ('审查协议与条款',
        r'(?:审查|评估|审核|审阅|核对|识别)[^。；，：:]{0,20}(?:合同(?:条款|文本|草案|效力)?(?!终止|解除|到期)|协议(?:的条款|草案|文本)|条款的?(?:效力|有效性)|免责条款)'
        r'|\b(?:review|analy[sz]e|assess|evaluate)\b[^.;]{0,30}\b(?:agreement|contract|contractual clauses?|terms of service)\b'
        r'|\b(?:vertrag|klauseln|vertragsklauseln|agb)\b[^.;]{0,30}\b(?:prüfen|analysieren|bewerten)\b'),
    'legal_research': ('查找法规与判例',
        r'(?:查询|查找|检索|定位|收集|核对|引用)[^。；，]{0,22}(?:判例|法条|法规条文|官方法规|司法解释|裁判文书|立法资料)'
        r'|\b(?:research|find|retrieve|locate|search for|verify)\b[^.;]{0,26}\b(?:case law|legal sources|statutes?|precedents?|court decisions?)\b'
        r'|\b(?:rechtsprechung|normen|rechtsquellen)\b[^.;]{0,36}\b(?:recherchieren|ermitteln|finden|überprüfen)\b'),
    'case_strategy': ('制定争议处理策略',
        r'(?:制定|形成|设计|选择|拟定|梳理|评估)[^。；，]{0,25}(?:诉讼策略|抗辩策略|应诉方案|争议解决方案|上诉策略|谈判策略|辩护策略|索赔方案|救济路径|救济途径|诉讼路径|申请路径|程序路径)'
        r'|\b(?:develop|choose|plan|assess|outline)\b[^.;]{0,38}\b(?:litigation strategy|appeal strategy|defen[sc]e strategy|remedies|procedural options)\b'
        r'|\b(?:prozessstrategie|verteidigungsstrategie|rechtsbehelf)\b[^.;]{0,28}\b(?:entwickeln|prüfen|wählen|bestimmen)\b'),
    'compliance_review': ('评估合规要求',
        r'(?:审查|检查|评估|核对|判断|确定|识别|梳理)[^。；，]{0,22}(?:合规|监管义务|披露义务|申报义务|法定义务)'
        r'|\b(?:assess|check|determine|review|identify)\b[^.;]{0,36}\b(?:compliance|regulatory obligations?|reporting obligations?)\b'
        r'|\b(?:compliance-pflichten|meldepflicht|offenlegungspflichten|aufsichtsrechtliche pflichten)\b[^.;]{0,33}\b(?:prüfen|ermitteln|bewerten)\b'),
    'deadlines': ('核对时限',
        r'(?:核对|确认|确定|计算|检查|判断|识别|跟踪|跟进|记录)[^。；，]{0,22}(?:期限|时效|时限|截止日|截止日期)'
        r'|\b(?:check|calculate|track|determine|identify|verify)\b[^.;]{0,27}\b(?:deadline|deadlines|limitation period|filing date|due dates?)\b'
        r'|\b(?:fristen?|verjährungsfrist|klagefrist|einspruchsfrist)\b[^.;]{0,25}\b(?:prüfen|berechnen|ermitteln|überwachen)\b'),
    'evidence_review': ('核对证据与事实',
        r'(?:收集|梳理|核对|比对|审查|整理|校验|归集|评估|审阅|验证|抽取)(?!输出|结果)(?:(?!(?:纳入|包含|包括|列出|输出))[^。；，：:]){0,22}(?:争议事实|案件事实|事实材料|证据链|证据材料|支撑证据|证据清单|证据矩阵|证明材料|举证责任|可采性)'
        r'|\b(?:collect|review|verify|assess|organize)\b[^.;]{0,35}\b(?:evidence|evidentiary record|case facts|supporting documents?)\b'
        r'|\b(?:sachverhalt|beweismittel|beweislast)\b[^.;]{0,36}\b(?:prüfen|aufbereiten|bewerten|sammeln|strukturieren)\b'),
    'financial_calculation': ('计算财税金额',
        r'(?:计算|测算|估算|重算|复算|分摊|核算)[^。；，]{0,24}(?:税(?:款|负|额|基|金|率)|总金额|赔偿|总价|费用|利息|净额|(?:财务|资金|货币|实际|直接|合规)成本|收益|营业额|利润|工资|估值|折旧|处置损益|扣除额|补贴)'
        r'|\b(?:calculate|compute|estimate|recalculate|allocate)\b[^.;]{0,38}\b(?:tax|vat|gst|fee|fees|interest|salary|payroll withholding|income|deduction|expenses?|monetary costs?|depreciation|net income)\b'
        r'|\b(?:steuerlast|steuerbetrag|steuer|forderung|kosten|zinssatz|abzüge)\b[^.;]{0,25}\b(?:berechnen|ermitteln|kalkulieren)\b'),
    'tax_filing': ('准备税务申报',
        r'(?:提交|完成|准备|编制|填写|办理|更正|核对)[^。；，]{0,26}(?:纳税申报|税务申报|增值税申报|税表|所得税申报|退税申请|税款申缴)'
        r'|\b(?:file|submit|prepare|complete|amend)\b[^.;]{0,32}\b(?:tax returns?|vat returns?|tax filings?|income tax declaration)\b'
        r'|\b(?:steuererklärung|umsatzsteuervoranmeldung)\b[^.;]{0,28}\b(?:erstellen|einreichen|abgeben|ausfüllen)\b'),
    'bookkeeping': ('记账与对账',
        r'银行对账(?!单)|账单对账|匹配银行流水|(?:编制|录入|复核|核对|生成)[^。；，]{0,22}(?:会计分录|记账凭证|会计凭证|银行对账单)'
        r'|\b(?:reconcile|post|record|match)\b[^.;]{0,36}\b(?:transactions?|journal entr(?:y|ies)|ledgers?|bank statements?)\b'),
    'risk_assessment': ('评估风险',
        r'(?:识别|判断|衡量|评估|分级|量化|排查|标记|分析)[^。；，]{0,18}(?:风险敞口|合规风险|法律风险|财务风险|潜在风险|主要风险|关键风险|安全风险|实施风险|风险)'
        r'|\b(?:identify|assess|evaluate|analy[sz]e|quantify|rate)\b[^.;]{0,30}\b(?:risks?|risk exposure)\b'
        r'|\b(?:risiken|haftungsrisiken)\b[^.;]{0,30}\b(?:prüfen|identifizieren|bewerten|einschätzen)\b'),
    'configure_integration': ('设置工具集成',
        r'(?:安装|接入|连接|集成|配置|启用|添加|设置|初始化)[^。；，]{0,26}(?:mcp\b|webhook|api key|api 密钥|api 连接|插件|连接器|集成能力|外部服务)'
        r'|\b(?:connect|install|configure|set up|initialize|enable|integrate)\b[^.;]{0,30}\b(?:mcp|connector|api key|api client|webhook|integration)\b'),
    'invoke_api': ('调用 API 或工具',
        r'(?:调用|执行|发起|发送)[^。；，]{0,20}(?:api\b|http 请求|mcp 工具|工具调用|工具操作|接口请求)(?![^。；，]{0,8}前(?:了解|确认|检查|确定))'
        r'|\b(?:call|invoke|execute|send)\b[^.;]{0,30}\b(?:api requests?|api calls?|api operations?|mcp tools?|http requests?|tool calls?)\b'),
    'query_records': ('查询与获取记录',
        r'(?:查询|检索|查看|搜索|读取|提取|获取|列出)[^。；，]{0,18}(?:记录|列表|历史|交易|商品|数据|订单|日志|反馈|账号|联系人|账户|资源|指标|状态)(?!集成)'
        r'|\b(?:list|query|fetch|retrieve|search for|get|read)\b[^.;]{0,30}\b(?:records?|data|metrics|items?|orders?|contacts?|logs|resources?|transactions?|events?)\b'),
    'manage_records': ('新增或更新记录',
        r'(?:新增|修改|更新|写入|批量导入|录入|创建|保存)(?!条目$)[^。；，]{0,20}(?:记录|订单|客户|联系人|商品|条目|工单|事件|日程|日历)'
        r'|\b(?:create|update|edit|save|import|add)\b[^.;]{0,35}\b(?:records?|orders?|contacts?|customers?|entries|calendar events?|products?|tickets?)\b'),
    'build_software': ('实现软件功能',
        r'(?:编写|创建|建立|开发|实现|构建|修复|重构)(?:(?!路由到)[^。；，]){0,24}(?:客户端|后端服务|前端组件|功能模块|应用程序|界面组件|组件|插件|脚本|接口|服务端|处理器|适配器|自动化工具|工作流)'
        r'|\b(?:build|implement|create|write|develop|refactor|fix)\b[^.;]{0,32}\b(?:applications?|programs?|modules?|components?|handlers?|clients?|scripts?|adapters?|endpoints?|libraries|web apps?)\b'),
    'configure_system': ('配置运行环境',
        r'(?:配置|安装|设置|初始化|启用|搭建|准备)[^。；，]{0,22}(?:运行环境|开发环境|项目环境|服务环境|测试环境|服务器|集群|运行时|容器|工具链|命令行工具)'
        r'|\b(?:install|configure|set up|bootstrap|initialize)\b[^.;]{0,36}\b(?:runtime|environment|server|cluster|toolchain|command[- ]line tool)\b'),
    'validate_results': ('检查与验证结果',
        r'(?:检查|核验|核对|验证|确认|校验)[^。；，]{0,18}(?:结果|行为|输出|配置|可用性|一致性|完整性|性能|正确性|运行状态|功能|有效性)'
        r'|\b(?:check|verify|validate|inspect|confirm)\b[^.;]{0,32}\b(?:results?|behavior|output|configuration|availability|consistency|completeness|performance|correctness)\b'),
    'diagnose_fix': ('诊断并修复问题',
        r'(?:排查|定位|诊断|修复|(?<!争议)解决)[^。；，]{0,21}(?:异常|故障|失败|错误|问题|卡住|冲突|阻塞|缺陷|漂移)'
        r'|\b(?:diagnose|troubleshoot|fix|debug|resolve)\b[^.;]{0,30}\b(?:failures?|errors?|issues?|incidents?|bugs?|problems?|conflicts?)\b'),
    'evaluate_options': ('评估与比较方案',
        r'(?:比较|评估|对比|权衡|选择|筛选)[^。；，]{0,22}(?:方案|策略|候选|替代项|适用路径|工具|服务商)(?!是否|性能)'
        r'|\b(?:compare|evaluate|assess|choose|select|rank)\b[^.;]{0,28}\b(?:options?|alternatives?|candidates?|strategies|approaches|solutions?|providers?)\b'),
    'plan_work': ('制定执行计划',
        r'(?:制定|拟定|设计|编排|整理|制作|建立)[^。；，]{0,18}(?:行动计划|工作计划|排期|路线图|内容日历|实施方案|运行手册|执行清单)'
        r'|\b(?:draft|build|prepare|develop|create|design)\b[^.;]{0,30}\b(?:roadmap|work plan|action plan|content calendar|runbook|implementation plan)\b'),
    'write_content': ('撰写和编辑内容',
        r'(?:撰写|编写|起草|改写|润色|校订|制作)[^。；，]{0,17}(?:文案|新闻稿|文章|剧本|稿件|邮件|博客|脚本大纲|通知|报告|规范|说明|教程|文档)'
        r'|\b(?:write|draft|rewrite|edit|revise|proofread)\b[^.;]{0,32}\b(?:articles?|posts?|reports?|copy|press release|email|documentation|specification)\b'),
    'summarize_material': ('整理与摘要材料',
        r'(?:总结|汇总|提炼|整理|归纳|概括)(?:(?!(?:包含|包括|纳入))[^。；，：:]){0,18}(?:资料|要点|证据|核心内容|记录|需求|事实|意见|结果|材料|问题|业务流程)'
        r'|\b(?:summari[sz]e|consolidate|synthesi[sz]e|extract)\b[^.;]{0,28}\b(?:findings|notes|materials?|requirements?|key points|results?|feedback)\b'),
    'render_media': ('剪辑和渲染媒体',
        r'(?:(?<!的)剪辑|渲染|生成|合成|编排|导出|制作)[^。；，]{0,20}(?:视频|动画|静帧|镜头|音频|音轨|字幕|图像|插画)'
        r'|\b(?:render|edit|produce|generate|export|compose)\b[^.;]{0,30}\b(?:videos?|audio|keyframes?|captions?|animations?|images?)\b'),
    'structure_design': ('设计结构与架构',
        r'(?:设计|构建|规划|定义|建模)[^。；，]{0,20}(?:架构|数据模型|设计系统|状态机|图表|流程图|布局|模式结构)'
        r'|\b(?:design|model|define|build)\b[^.;]{0,30}\b(?:architecture|data models?|design system|state machine|layouts?|diagrams?)\b'),
    'research_market': ('调研市场与用户',
        r'(?:调研|研究|分析|调查|评估|比较)[^。；，]{0,19}(?:用户需求|客户反馈|竞争对手|竞品|市场机会|交易趋势|市场表现|广告表现|内容趋势)'
        r'|\b(?:research|analy[sz]e|survey|evaluate|compare)\b[^.;]{0,24}\b(?:competitors?|customer feedback|market trends|user needs|ad performance)\b'),
    'teach_practice': ('设计教学与练习',
        r'(?:设计|编写|创建|准备|规划|生成)(?:(?!(?:并进行|并参加|后进行|报告))[^。；，]){0,19}(?:课程(?!考试)|教案|练习题|训练材料|学习路径|教学活动|教学方案|课堂活动|测验)'
        r'|\b(?:design|write|create|prepare|plan|develop)\b[^.;]{0,26}\b(?:lessons?|quizzes|curriculum|exercises?|classroom activities|learning objectives)\b'),
    'classify_items': ('给条目分类',
        r'^(?:分类|分组|归类)|(?:明确|确定|判断|判定|识别|确认|区分)[^。；，]{0,20}(?:分类|类型|类别)'
        r'|\b(?:classify|categori[sz]e|segment)\b|\b(?:determine|identify|check|assess)\b[^.;]{0,36}\b(?:classification|categories)\b'),
    'check_eligibility': ('核查适用条件',
        r'^(?:确定|判断|核实|确认|检查|审查)[^。；，]{0,13}(?:是否(?:满足|符合|可适用|可以适用|具备|属于|需要|适用)|适用性|受理条件|资格)'
        r'|\b(?:determine|check|verify|assess) (?:whether|if)\b'
        r'|\b(?:determine|identify|check|assess)\b[^.;]{0,36}\b(?:eligibility|applicability|qualification)\b'
        r'|^\s*(?:prüf(?:e|en)(?: sie)?|ermitteln(?: sie)?|bestimmen(?: sie)?)\s*,?\s*ob\b'),
    'review_material': ('审查材料与记录',
        r'(?:审查|审阅|对照|逐项检查|复查|复核)[^。；，]{0,22}(?:材料|记录|台账|文书|案卷|文件|表格|请求|申请|变更内容)'
        r'|\b(?:review|inspect|audit|validate|check)\b[^.;]{0,36}\b(?:documents?|records?|materials?|submissions?|files?|applications?|requests?)\b'
        r'|\b(?:unterlagen|dokumente|anlagen|einträge|sachverhalt|verfahrensakte|antrag|vorlage)\b[^.;]{0,28}\b(?:prüfen|abgleichen|sichten|überprüfen)\b'),
    'review_requirements': ('梳理要求与义务',
        r'(?:梳理|查阅|识别|确认|列出|确定|明确|核对|提取)[^。；，]{0,22}(?:要求|义务|限制条件|申请条件|法定要件|业务需求|准备事项)'
        r'|\b(?:identify|list|determine|outline|extract|review)\b[^.;]{0,34}\b(?:requirements?|obligations?|constraints?|criteria)\b'
        r'|\b(?:anforderungen|pflichten|voraussetzungen|kriterien)\b[^.;]{0,30}\b(?:prüfen|ermitteln|identifizieren|zusammenstellen|darstellen)\b'),
    'explain_concepts': ('解释概念与做法',
        r'^(?:解释|说明|讲解|介绍|阐释|解读|用.{0,12}(?:语言|方式)解释)|(?:向用户|向客户|向读者)(?:解释|说明)'
        r'|^(?:explain|describe|introduce|walk through|clarify)\b'
        r'|^\s*(?:erläutere[n]?|erkläre[n]?|beschreibe[n]?)\b'),
    'organize_case': ('梳理案件与程序',
        r'(?:梳理|整理|组织|还原|拆解|明确)[^。；，]{0,23}(?:案情|案件脉络|案件材料|案卷|审理阶段|诉讼程序|申诉程序|争议焦点)'
        r'|\b(?:organize|structure|map|reconstruct)\b[^.;]{0,35}\b(?:case file|legal proceedings?|procedural history|case timeline)\b'
        r'|\b(?:akte|verfahren|chronologie|sachverhalt)\b[^.;]{0,60}\b(?:ordnen|strukturieren|aufarbeiten|chronologisieren)\b'),
    'operate_commands': ('执行脚本或命令',
        r'^(?:(?:安装后)?(?:运行|执行|调用))[^。；，]{0,22}(?:脚本|命令|命令行|cli\b)|\b(?:run|execute|invoke)\b[^.;]{0,24}\b(?:scripts?|commands?|cli)\b'),
    'configure_settings': ('安装与配置',
        r'^(?:安装|设置|配置|启用|搭建)[^。；，]{1,26}|^(?:install|configure|set up|enable)\b'),
    'market_operation': ('设置和优化营销活动',
        r'(?:设置|配置|投放|优化|创建|启动|管理)(?:(?!(?:获取|查询|列出|读取))[^。；，]){0,26}(?:广告活动|广告系列|营销活动|广告投放|促销计划)'
        r'|\b(?:configure|set up|manage|launch|optimi[sz]e|run)\b[^.;]{0,50}\b(?:ad campaigns?|advertising campaigns?|sponsored products campaigns?|marketing campaigns?)\b'),
    'model_analysis': ('分析模型行为',
        r'(?:分析|解释|理解|评估|验证)[^。；，]{0,25}(?:模型行为|特征归因|模型预测|模型输出|可解释性|预测表现)'
        r'|\b(?:interpret|explain|evaluate|analy[sz]e|understand)\b[^.;]{0,35}\b(?:model behavior|model predictions?|model outputs?|feature attribution)\b'),
    'convert_formats': ('转换文件与格式',
        r'(?:转换|转成|转为|转码|重排)[^。；，]{0,20}(?:格式|文件类型)|(?:图片|图像|视频|音频|文档|文件)[^。；，]{0,12}(?:转成|转为|格式转换)'
        r'|\b(?:convert|transcode|transform)\b[^.;]{0,30}\b(?:formats?|files?|documents?|images?|video|audio)\b'),
    'inspect_files': ('读取与检查文件',
        r'(?:读取|检查|核对|验证|列出|统计)[^。；，]{0,22}(?:文件内容|文件名|文件扩展名|目录内容|本地文件)'
        r'|\b(?:read|inspect|validate|list|check)\b[^.;]{0,26}\b(?:local files?|filenames?|file extensions?|file contents?|directory contents?)\b'),
    'build_project': ('编译与构建项目',
        r'(?:编译|打包|构建)[^。；，]{0,18}(?:项目|产物|制品|安装包|二进制|分发包)'
        r'|\b(?:compile|package|build)\b[^.;]{0,30}\b(?:source files?|binaries|build artifacts?|distribution package|project)\b'),
}

ACTION_PATTERNS = {key: re.compile(pattern, re.I) for key, (_, pattern) in TASK_ACTIONS.items()}

MATERIAL_KINDS = {
    'deprecated_redirect': r'(?:该|此|当前|本)(?:技能|条目|入口|材料|\s*skill)\s*(?:已弃用|已被替代|仅重定向)|^\s*\[?(?:deprecated|已弃用)\b|\b(?:this skill|this entry)\s+(?:is deprecated|redirects? to)\b',
    'placeholder': r'(?:翻译)?占位(?:材料|条目|入口|示例|页|文件)|入口占位|翻訳進行中|测试夹具|仅用于测试|用于测试.{0,12}校验|\bplaceholder (?:entry|file|skill|page)\b|\btest fixture\b|\bstub entry\b|\btranslation in progress\b',
    'document_template': r'(?:文书|文档|文件|备忘录|表格|报告|合同|信函|清单)模板(?!生成)|\b(?:document|letter|contract|report|memo|checklist|form) template\b(?!\s+(?:generator|generation))',
    'scaffold': r'项目脚手架|脚手架模板|项目骨架|\b(?:project scaffold|starter project|project skeleton|starter template)\b',
    'connector_integration': r'\b(?:automation|integration) via [^。；]{1,32}\bmcp\b|\b(?:mcp connector|sdk integration|api integration|connector integration)\b|mcp\s*(?:连接器|集成)|工具集成|开放平台\s*api',
    'router_or_orchestrator': r'路由到.{0,18}(?:技能|工作流|模块)|技能路由|工作流编排器|\b(?:agent router|skill router|workflow orchestrator)\b',
    'reference_guide': r'参考(?:指南|记录|手册)|技术参考|规则汇总|规范汇编|税务概览|税制概览|\b(?:reference guide|reference material|tax overview|tax reference|source-cited (?:draft )?(?:overview|reference))\b',
}
KIND_PATTERNS = {key: re.compile(pattern, re.I) for key, pattern in MATERIAL_KINDS.items()}
SUBJECT_INTRO = re.compile(
    r'^(?:(?:这是|(?:本|该|此)(?:材料|文件|条目|技能)(?:是|为))\s*(?:一[份个套篇])?\s*|'
    r'(?:(?:this (?:skill|entry|file|material) is|this is)\s+)?(?:a|an)\s+)', re.I)
REFERENCE_NOTE = re.compile(
    r'概览|速查|规范|指导材料|说明文件|简介|\b(?:overview|guidelines?|technical reference|reference notes?)\b', re.I)
EMPTY_STUB = re.compile(
    r'(?:仅|只)(?:有|包含|提供)链接|仅包含关联文档链接|未提供(?:任何)?(?:具体做法|实际做法|实质内容)|'
    r'没有描述实际工作流程|(?:缺少|未展开)具体方法|未说明任务内容|仅有用途声明|'
    r'仅(?:提供|包含|有)一[行条][^。；]{0,10}(?:路径|链接)|'
    r'\b(?:description|metadata|links?) only\b|\bno (?:actual|concrete) (?:procedure|method|workflow)\b', re.I)


def material_kind(skill):
    """Give an entry-level label supported by its own title, summary or saved steps."""
    title, summary = skill.get('record_title', '').strip(), skill.get('summary', '').strip()
    for label, pattern in KIND_PATTERNS.items():
        if pattern.search(title):
            return label, 'title', title
        if label in ('placeholder', 'deprecated_redirect') and pattern.search(summary):
            return label, 'summary', summary
        intro = SUBJECT_INTRO.match(summary)
        if intro and pattern.match(summary, intro.end()):
            return label, 'summary', summary
    for task in skill['tasks']:
        steps = task.get('steps') or []
        if len(set(steps)) >= 2:
            return 'execution_workflow', 'steps', steps[0]
    if EMPTY_STUB.search(summary):
        return 'placeholder', 'summary', summary
    if skill.get('has_reference_rules') and summary:
        return 'reference_guide', 'summary', summary
    if REFERENCE_NOTE.search(title) and summary:
        return 'reference_guide', 'title', title
    return None
