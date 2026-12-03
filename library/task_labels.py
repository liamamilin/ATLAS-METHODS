"""Multilingual task actions with phrases that identify the work being done."""
import re
from pathlib import PurePosixPath


REVIEW_MATRIX_VARIANTS = '审查或决策矩阵|审查或决定矩阵|审查/决策矩阵|核查或决策矩阵|核查/决策矩阵|prüf- oder entscheidungsmatrix'


TASK_ACTIONS = {
    'interpret_law': ('分析法律适用',
        r'(?:判断|明确|确定|审查|分析|识别|评估)(?:其|相关|所涉|本案|具体|是否|应|何种|适用的?){0,4}'
        r'(?:法律适用|法律依据|法律关系|法律责任|法律效力|法律后果|适用范围|生效时间|法条|法定要件|管辖权|请求权|民事责任|刑事责任|权利义务)'
        r'|法律分析|逐项适用.{0,12}(?:要件|条款)|\b(?:assess|determine|analy[sz]e|apply|interpret)\b[^.;]{0,34}'
        r'\b(?:applicable law|legal basis|legal requirements?|legal consequences?|liability|jurisdiction|statutory requirements?)\b'
        r'|\b(?:rechtliche würdigung|rechtliche einordnung|anspruchsgrundlage prüfen|tatbestandsmerkmale prüfen|anwendbares recht ermitteln)\b'),
    'draft_legal': ('起草法律文件',
        r'(?:起草|拟定|撰写|生成|准备|制作|形成|(?<!所需)(?<!预期)输出)[^。；，]{0,30}(?:诉状|起诉书|答辩状|抗辩书|代理词|裁定书|判决书|法律意见|法律备忘录|法律文件|法律文书|法律函|合同(?!终止|解除|届满|到期|风险|管理)|协议书|申诉书|上诉状|申报文书|答复函|披露函|授权书|同意书|异议书|送达文书|和解条款|正式申诉)'
        r'|\b(?:draft|prepare|write|generate|compose)\b[^.;]{0,42}\b(?:pleading|brief|legal memorandum|legal memo|notice of appeal|patent specification|legal opinion|petition|complaint|settlement agreement|release authorization|disclosure letter|formal notice)\b'
        r'|\b(?:klageschrift|klageerwiderung|schriftsatz|rechtsgutachten|kündigungsschreiben|widerspruchsschreiben)\b[^.;]{0,32}\b(?:entwerfen|erstellen|formulieren|vorbereiten|verfassen)\b'
        r'|\b(?:erstellt|entwirft|formuliert)\b[^.;]{0,60}\b(?:schriftsatz|klageschrift|klageerwiderung|rechtsgutachten)\b'
        r'|\b(?:redactar|elaborar|preparar|redigir|minutar|produzir)\b[^.;]{0,40}\b(?:escrito judicial|contrato|dictamen|petici[oó]n|demanda|peti[cç][aã]o|parecer jur[ií]dico|pe[cç]a processual|concepto jur[ií]dico|minuta fundamentada)\b'
        r'|(?:起草|拟定|撰写)[^。；，]{0,45}(?:雇佣协议|转让协议|重申协议|特许经营协议|履约协议|公司在职证明|正式书面陈述|notice of intent to protest\b|esi protocol agreement\b)'),
    'document_findings': ('形成审查结论',
        r'(?:形成|出具|产出|完成|输出|记录|汇总)[^。；，]{0,24}(?:审查结论|评审结论|判断结论|审查成果|审查结果|审查矩阵|审查意见|评审意见|审查清单|核查结论|核查成果|核查结果|核查意见|核查产物)'
        rf'|(?:形成|产出|完成|输出|交付)[^。；，]{{0,18}}(?:分渠道复盘|发布复盘|发布后复盘|{REVIEW_MATRIX_VARIANTS})'
        r'|\b(?:draw|document|prepare|summari[sz]e|deliver)\b[^.;]{0,30}\b(?:review findings|review conclusions?|assessment findings)\b'
        r'|\b(?:prüfprodukt|prüfergebnis|prüfungsergebnis|prüfmatrix|entscheidungsvorlage|prüf- oder entscheidungsmatrix)\b[^.;]{0,85}\b(?:erstellen|dokumentieren|ableiten|ausgeben|formulieren|aufbereiten|liefern)\b'),
    'review_agreement': ('审查协议与条款',
        r'(?:审查|评估|审核|审阅|核对|识别)[^。；，：:]{0,20}(?:合同(?:条款|文本|草案|效力)?(?!终止|解除|到期)|协议(?:的条款|草案|文本)|条款的?(?:效力|有效性)|免责条款)'
        r'|\b(?:review|analy[sz]e|assess|evaluate)\b[^.;]{0,30}\b(?:agreement|contract|contractual clauses?|terms of service)\b'
        r'|\b(?:vertrag|klauseln?|vertragsklauseln?|agb(?:-klauseln?)?)\b[^.;]{0,36}\b(?:prüfen|analysieren|bewerten|einordnen|überprüfen|auf wirksamkeit prüfen)\b'
        r'|\b(?:revisar|anali[sz]ar|avaliar)\b[^.;]{0,30}\b(?:contrato|cl[aá]usulas? contratua(?:is|les)|condi[cç][oõ]es gerais)\b'),
    'legal_research': ('查找法规与判例',
        r'(?:查询|查找|检索|定位|收集|核对|引用)[^。；，]{0,22}(?:判例|法条|法规条文|官方法规|司法解释|裁判文书|立法资料|法律规范|权威法源|官方条文)'
        r'|\b(?:research|find|retrieve|locate|search for|verify)\b[^.;]{0,26}\b(?:case law|legal sources|statutes?|precedents?|court decisions?)\b'
        r'|\b(?:rechtsprechung|normen|rechtsquellen)\b[^.;]{0,36}\b(?:recherchieren|ermitteln|finden|überprüfen)\b'
        r'|\b(?:buscar|pesquisar|encontrar|localizar)\b[^.;]{0,29}\b(?:jurisprud[eêé]ncia|jurisprudencia|ac[oó]rd[aã]os)\b'),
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
        r'(?:收集|梳理|核对|比对|审查|整理|校验|归集|评估|审阅|验证|抽取)(?!输出|结果)(?:(?!(?:纳入|包含|包括|列出|输出))[^。；，：:]){0,22}(?:争议事实|案件事实|事实材料|初始事实|关键事实材料|证据链|证据材料|支撑证据|证据清单|证据矩阵|证明材料|举证责任|可采性)'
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
        r'|\b(?:connect|install|configure|set up|initialize|enable|integrate)\b[^.;]{0,30}\b(?:mcp|connector|api key|api client|webhook|integration)\b'
        r'|\b(?:prepare rube mcp|activate|establish|verify)\b[^.;]{0,90}\b(?:active [a-z0-9_. -]{1,50}connection|toolkit connection)\b'
        r'|准备并(?:激活|建立|确认|验证)[^。；，]{0,25}mcp\b[^。；，]{0,30}连接'),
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
        r'|\b(?:compare|evaluate|assess|choose|select|rank)\b[^.;]{0,28}\b(?:options?|alternatives?|candidates?|strategies|approaches|solutions?|providers?)\b'
        r'|\b(?:alternativen|varianten|handlungsoptionen|lösungswege)\b[^.;]{0,30}\b(?:abwägen|vergleichen|prüfen|bewerten)\b'
        r'|\b(?:comparar|evaluar|avaliar|seleccionar)\b[^.;]{0,25}\b(?:op[cç][oõ]es|opciones|alternativas|estrat[eé]gias|enfoques)\b'),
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
        r'(?:(?<!结构化)(?<!指定的)设计(?!节点|数据|稿|令牌|系统(?:中|的|要求|约定)|与)|构建|规划|定义|建模)'
        r'(?:(?!(?:指定的|已有|现有|转成|转为|转换|转化|参考|对照|符合|冲突))[^。；，]){0,20}'
        r'(?:架构|数据模型|设计系统|状态机|图表|流程图|布局|模式结构)'
        r'|(?:设计|构建|创建|建立|定义|生成)[^。；，]{0,16}(?:组件库|组件体系|组件集|组件变体|可复用的?组件|组件及其[^。；，]{0,6}变体)'
        r'|\b(?:design|model|define|build|create|generate)\b(?! (?:nodes?|context|data|tokens?)\b)'
        r'(?:(?!\b(?:existing|from|based on|convert|match)\b)[^.;,]){0,30}'
        r'\b(?:architecture|data models?|design systems?|state machines?|layouts?|diagrams?|component librar(?:y|ies)|reusable components?|component variants?)\b'),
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
        r'|(?:编制|制作|生成|整理)[^。；，]{0,18}(?:案卷摘录|案卷摘要)'
        r'|\b(?:organize|structure|map|reconstruct)\b[^.;]{0,35}\b(?:case file|legal proceedings?|procedural history|case timeline)\b'
        r'|\b(?:akte|verfahren|chronologie|sachverhalt)\b[^.;]{0,60}\b(?:ordnen|strukturieren|aufarbeiten|chronologisieren)\b'
        r'|\b(?:fall|tatdynamik|akteninhalt)\b[^.;]{0,32}\b(?:aktenbasiert ordnen|rekonstruieren|strukturieren|aufarbeiten)\b'),
    'operate_commands': ('执行脚本或命令',
        r'^(?:(?:安装后)?(?:运行|执行|调用))[^。；，]{0,22}(?:脚本|命令|命令行|cli\b)|\b(?:run|execute|invoke)\b[^.;]{0,24}\b(?:scripts?|commands?|cli)\b'
        r'|(?:启动|运行)[^。；，]{0,18}(?:可执行文件|命令行程序)'),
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
    'legal_triage': ('定位法律事项与办理路径',
        r'(?:厘清|定位|识别|确定|澄清|判断)[^。；，]{0,24}(?:法律路径|主管机关|责任主体|请求权基础|主管法院|司法管辖|准据法)'
        r'|\b(?:zuständige(?:n|r)? (?:stelle|behörde|gericht)|passende(?:n|r)? spezialpfad|rechtsweg|anspruchsgrundlage)\b[^.;]{0,55}\b(?:bestimmen|ermitteln|klären|prüfen|zuordnen)\b'
        r'|\b(?:determinar|identificar|definir)\b[^.;]{0,36}\b(?:jurisdicci[oó]n|competencia judicial|v[íi]a procesal|foro competente|ju[ií]zo competente)\b'),
    'court_decision_analysis': ('分析裁判与案件适用',
        r'(?:分析|研读|解读|研究|总结|提取)[^。；，]{0,25}(?:判决|裁判|判例)(?!文书模板)'
        r'|\b(?:anali[sz]ar|resumir|interpretar|examinar)\b[^.;]{0,33}\b(?:senten[cç]a|sentencia|fallo|julgado|ac[oó]rd[aã]o|decisi[oó]n judicial)\b'
        r'|\b(?:urteil|beschluss|entscheidung)\b[^.;]{0,40}\b(?:analysieren|auswerten|einordnen)\b'),
    'prepare_legal_materials': ('准备案件材料与文书依据',
        r'(?:准备|梳理|整理|阅读|核对|审查|收集|补齐)[^。；，]{0,22}(?:缺失(?:的)?文件|缺失材料|委托材料|举证材料|诉讼材料|证明文件|现有材料)'
        r'|\b(?:fehlende dokumente|fehlende unterlagen|aktenbasis|dokumentenlücken|unterlagen und lücken)\b[^.;]{0,40}\b(?:erfassen|prüfen|schließen|auflisten|dokumentieren|ergänzen)\b'
        r'|\b(?:reunir|revisar|organizar|recopilar|conferir)\b[^.;]{0,32}\b(?:documentos probatorios|documentos del caso|pruebas|provas|documenta[cç][aã]o processual)\b'),
    'structure_review': ('按要件组织审查',
        r'(?:逐项|逐一|结构化|按要件|分层|形成)[^。；，]{0,30}(?:审查矩阵|构成要件|要件清单|核查问题|审查产物|检查产物|审查产品|逐案矩阵)'
        r'|\b(?:prüfprodukt|prüfmatrix|anspruchsmatrix|prüf- oder entscheidungsmatrix)\b[^.;]{0,45}\b(?:erstellen|aufbauen|strukturieren|entwickeln)\b'
        r'|\b(?:elaborar|preparar|construir|estruturar)\b[^.;]{0,30}\b(?:matriz de (?:an[aá]lisis|an[aá]lise|riscos?|riesgos?)|lista de verifica[cç][aã]o)\b'),
    'research_legal_matter': ('规划法律调研',
        r'(?:规划|制定|组织|设计)[^。；，]{0,20}(?:法律调研|法律检索|法律研究|法规检索)'
        r'|\b(?:elaborar|preparar|desarrollar)\b[^.;]{0,32}\b(?:hoja de ruta|plan de trabajo)\b[^.;]{0,35}\b(?:investigar|investigaci[oó]n)\b'
        r'|\b(?:planificar|planejar|organizar)\b[^.;]{0,32}\b(?:investigaci[oó]n jur[ií]dica|pesquisa jur[ií]dica)\b'),
    'tax_rules_lookup': ('查阅税制与税务规则',
        r'(?:查阅|查找|查询|检索|回查|对照|参考)[^。；，]{0,24}(?:税制|税率|税务要点|税收协定|计税规则|税务规则|预提税)'
        r'|\b(?:look up|identify|consult|compare|find)\b[^.;]{0,40}\b(?:tax rates?|tax regime|tax rules|tax provisions?|withholding rates?)\b'),
    'tax_residency': ('判定税务居民身份',
        r'(?:判定|判断|确定|核查|识别)[^。；，]{0,26}(?:税务居民|税收居民|居民[/／]非居民|居民身份|非居民身份|居民状态)'
        r'|\b(?:determine|assess|identify|establish|test)\b[^.;]{0,44}\b(?:tax residence|tax residency|residency status|resident or non[- ]resident)\b'),
    'business_registration': ('准备公司设立与登记',
        r'(?:完成|办理|准备|进行|登记|注册|创办|成立)[^。；，]{0,20}(?:公司设立|企业设立|公司注册|设立登记|工商登记|税务登记)'
        r'|\b(?:form|register|incorporate|set up|establish)\b[^.;]{0,32}\b(?:company|corporation|legal entity|business registration)\b'),
    'commercial_product_research': ('调研商品与选品',
        r'(?:研究|调研|分析|比较|筛选|寻找)[^。；，]{0,30}(?:选品|商品机会|商品品类|商品竞争|电商利基|产品类别|适合.{1,14}销售的产品)'
        r'|\b(?:product research (?:analysis|recommendations?)|conduct product research|research products? for sale|compare product opportunities|find profitable product niches)\b'),
    'commercial_sales_planning': ('规划电商销售渠道',
        r'(?:规划|制定|调整|选择|扩展)[^。；，]{0,24}(?:销售渠道|电商销售|跨渠道销售|出海策略|零售策略|批发策略)'
        r'|\b(?:planning|guidance|strategy|recommendations?)\b[^.;]{0,45}\b(?:social selling|international selling|online retail|wholesale setup|sales channels?|omnichannel)\b'),
    'commercial_pricing': ('制定定价与促销方案',
        r'(?:设计|制定|评估|分析|优化|调整|规划)[^。；，]{0,20}(?:定价|促销|折扣|佣金结构)|(?:定价|促销)[^。；，]{0,15}(?:结构化分析|策略建议|建议方案)'
        r'|\b(?:plan|create|analy[sz]e|optimi[sz]e|design|evaluate)\b[^.;]{0,28}\b(?:pricing|promotions?|discounts?)\b'
        r'|\b(?:pricing|promotions?)\b[^.;]{0,20}\b(?:strategy|analysis|recommendations?)\b'),
    'commercial_review': ('规划商品评价与售后',
        r'(?:规划|制定|优化|设计|评估)[^。；，]{0,20}(?:商品评价|买家评论|售后服务|退换货|退款策略)'
        r'|\b(?:planning|guidance|strategy)\b[^.;]{0,34}\b(?:review programs?|review encouragement|customer support|returns policy|after-sales service)\b'),
    'advertising_strategy': ('制定广告投放策略',
        r'(?:提供|规划|制定|比较|优化|调整)[^。；，]{0,30}(?:广告投放建议|投放选择|广告投放策略|投放策略|广告活动设置)'
        r'|\b(?:recommendations?|guidance|strategy|planning)\b[^.;]{0,38}\b(?:advertising|paid campaigns?|sponsored products|ad placement)\b'
        r'|\b(?:advertising|paid campaigns?|sponsored products)\b[^.;]{0,24}\b(?:strategy|guidance|recommendations?|planning)\b'),
    'optimize_performance': ('优化运行性能',
        r'(?:诊断|优化|评估|排查|改善|审计)[^。；，]{0,23}(?:运行速度|加载速度|页面性能|查询延迟|渲染性能|店铺速度|内存开销)'
        r'|\b(?:audit|assess|improve|optimi[sz]e|tune|diagnose)\b[^.;]{0,38}\b(?:page speed|store speed|application performance|rendering performance|loading speed|query latency|vector index)\b'),
    'git_workflow': ('管理代码版本与变更',
        r'(?:暂存|提交|推送|合并|回退|变基)[^。；，]{0,23}(?:git\b|代码变更|代码提交|当前改动|分支|拉取请求)'
        r'|\b(?:stage|commit|push|merge|rebase|revert)\b[^.;]{0,30}\b(?:git changes|git branch|code changes|the branch|pull requests?|commits?)\b'),
    'interface_interaction': ('设计界面交互与变体',
        r'(?:设计|打磨|改进|生成|产出)[^。；，]{0,25}(?:界面变体|界面交互|交互变体|微交互|页面变体)'
        r'|\b(?:design|generate|create|refine|prototype)\b[^.;]{0,30}\b(?:ui variants?|microinteractions?|micro-interactions?|interface interactions?)\b'),
    'legal_procedure_filing': ('办理法律申请与递交',
        r'(?:提出|递交|提交|补正|办理|准备)(?:(?!(?:前|后|材料清单))[^。；，]){0,20}(?:起诉|上诉|异议申请|仲裁申请|行政复议|救济申请|诉讼申请|诉状|管辖异议)'
        r'|\b(?:file|submit|lodge|prepare)\b[^.;]{0,33}\b(?:claim to the court|court filing|court application|formal objection|motion to the court|application for judicial review)\b'
        r'|\b(?:widerspruch|klage|antrag|rechtsmittel)\b[^.;]{0,26}\b(?:einreichen|einlegen|zustellen|beim gericht einreichen)\b'),
    'prepare_follow_up': ('拟定风险应对与下一步',
        r'(?:拟定|确定|列出|提出|给出|建议)[^。；，]{0,20}(?:后续行动|风险应对|处置建议|下一步行动|整改措施|补救措施|缓解方案)'
        r'|\b(?:risiken und nächste schritte|risiko und nächstem schritt|risiko- und handlungsempfehlung|maßnahmen zur risikominderung)\b'
        r'|\b(?:recommend|propose|outline|identify)\b[^.;]{0,32}\b(?:next steps|mitigation steps|remedial actions|corrective actions)\b'),
    'search_optimization': ('审计与优化搜索表现',
        r'(?:分析|优化|诊断|审计|检查|改进|诊断)[^。；，]{0,25}(?:搜索排名|商品页搜索|有机搜索|站内搜索表现|seo\b|搜索收录)'
        r'|(?:seo|搜索优化)[^。；，]{0,15}(?:审计|优化建议|分析)|\b(?:run|perform|conduct|prepare|do)\b[^.;]{0,24}\bseo audit\b'
        r'|\b(?:analy[sz]e|improve|optimi[sz]e|audit)\b[^.;]{0,30}\b(?:search visibility|search rankings?|organic search performance)\b'),
    'content_strategy': ('规划内容与营销素材',
        r'(?:梳理|规划|制定|设计|整理|导出|创建)[^。；，]{0,26}(?:内容策略|内容选题|内容运营|视频营销策略|营销内容计划|编辑日程)'
        r'|\b(?:plan|prepare|design|develop|create)\b[^.;]{0,28}\b(?:content strategy|editorial calendar|video marketing strategy|content brief)\b'),
    'prepare_product_spec': ('编写产品需求与规格',
        r'(?:编写|撰写|起草|组织|形成|整理|生成)[^。；，]{0,24}(?:产品需求(?!讨论)|产品规格|prd\b|产品\s*spec|用户故事)'
        r'|\b(?:write|draft|prepare|create|organize)\b[^.;]{0,27}\b(?:product requirements document|product spec|prd|user stories)\b'),
    'handle_support_requests': ('分流与跟进支持请求',
        r'(?:分流|分派|跟进|处理|回复)[^。；，]{0,18}(?:工单|客户问题|支持请求|咨询请求)|(?:工单|支持请求)[^。；，]{0,14}(?:分流|分派|分类)'
        r'|\b(?:triage|assign|route|follow up on|resolve)\b[^.;]{0,27}\b(?:support requests?|support tickets?|customer inquiries)\b'),
    'route_work': ('按请求分派任务',
        r'(?:根据|依据)[^。；，]{0,18}(?:请求|任务|意图)[^。；，]{0,18}(?:分派|路由|转交)|(?:分派|路由|转交)[^。；，]{0,18}(?:专项技能|专门流程|专门技能|子流程|专项工具)'
        r'|将[^。；，]{0,27}(?:事项|请求|任务)[^。；，]{0,14}(?:转到相应指南|分流到相应分析|转交给相关流程)'
        r'|\b(?:route|dispatch|delegate)\b[^.;]{0,25}\b(?:the request|requests|the task|tasks)\b[^.;]{0,30}\b(?:appropriate skill|specialized workflow|specialist)\b'),
    'guided_discovery': ('通过访谈澄清需求与设计',
        r'(?:通过|以|使用)[^。；，]{0,18}(?:访谈|追问|提问)[^。；，]{0,14}(?:澄清|梳理|打磨|完善)(?:.{0,12})(?:需求|计划|设计|方案)'
        r'|\b(?:interview|ask) (?:the )?(?:user|stakeholders?)\b[^.;]{0,36}\b(?:clarify requirements|refine (?:a|the) plan|refine (?:a|the) design)\b'),
    'data_partition': ('划分训练与验证数据',
        r'(?:切分|划分|分区|准备|拆分)[^。；，]{0,14}(?:训练集|验证集|测试集|数据集分区)|训练[、,/].{0,8}验证[、,/].{0,8}测试分区'
        r'|\b(?:split|partition|stratify)\b[^.;]{0,30}\b(?:dataset|training data|test set|validation set)\b'),
    'agent_design': ('设计智能体行为与记忆',
        r'(?:设计|配置|增强|定义|选择|改进)[^。；，]{0,25}(?:智能体的行为|智能体行为|主动行为模式|适合的记忆类型|智能体记忆|代理记忆|agent memory)'
        r'|\b(?:design|configure|improve|implement|choose)\b[^.;]{0,31}\b(?:agent behavior|agent memory|agent persona|memory types?|proactive agent behaviors?)\b'),
    'conversion_strategy': ('优化电商页面与转化',
        r'(?:分析|优化|评估|改善|提升|调整)[^。；，]{0,24}(?:转化率|转化问题|购物转化|店铺转化|落地页表现|结账流程|购买体验)'
        r'|\b(?:conversion optimization (?:guidance|strategy)|optimi[sz]e store conversion|identify the main conversion problem|landing-page analysis|checkout optimization)\b'),
    'inventory_planning': ('规划库存与订单履约',
        r'(?:评估|规划|安排|优化|分析|制定)[^。；，]{0,22}(?:库存管理|库存水平|库容|库存补货|订单履约|运力和库存|履约方案)'
        r'|\b(?:inventory management through strategic guidance|fulfillment setup|plan inventory|inventory replenishment strategy|optimi[sz]e order fulfillment)\b'),
    'retention_strategy': ('规划客户留存与复购',
        r'(?:整理|优化|规划|建立|制定|设计)[^。；，]{0,22}(?:客户留存|复购|会员计划|忠诚度计划|生命周期策略)'
        r'|\b(?:loyalty program strategy|guidance[^.;]{0,30}loyalty programs|plan customer retention|retention strategy|improve repeat purchases)\b'),
    'financial_workpapers': ('编制财税工作底稿',
        r'(?:编制|整理|制作|生成|形成)[^。；，]{0,20}(?:财务底稿|会计底稿|财税工作底稿|纳税工作底稿|审计工作底稿)'
        r'|\b(?:prepare|produce|compile|complete)\b[^.;]{0,35}\b(?:accounting working papers|tax working papers|audit workpapers|tax and accounting working papers)\b'),
    'coding_conventions': ('应用编码规范',
        r'(?:应用|遵循|采用|统一)[^。；，]{0,20}(?:编码约定|编码规范|代码风格|代码质量约定)'
        r'|\b(?:apply|follow|enforce)\b[^.;]{0,22}\b(?:coding conventions|coding standards|code style|language style guide)\b'),
    'author_skill': ('编写和维护 Agent Skill',
        r'(?:编写|撰写|构建|创建|生成|修订|更新|打包|迭代)[^。；，]{0,27}(?<!调用)(?:agent\s*skill\b|(?:codex|claude)\s*skill\b|新\s*skill\b|已有\s*skill\b|skill\s*包|技能定义|技能文件)(?!\s*安装)'
        r'|\b(?:author|write|create|build|package|update|validate)\b[^.;]{0,32}\b(?:new skill|agent skill|codex skill|claude skill|skill package|skill definition)\b(?!\s*安装)'),
    'compose_prompt': ('编写和优化提示词',
        r'(?:编写|撰写|构造|设计|创建|优化|改写|生成)[^。；，]{0,23}(?:提示词|系统提示|对话提示|提示模板|prompt\b)'
        r'|\b(?:author|compose|write|create|design|refine|rewrite|optimi[sz]e)\b[^.;]{0,30}\b(?:system prompts?|prompt templates?|structured prompts?)\b'),
    'evaluate_agent': ('评测模型或智能体',
        r'(?:评测|测试|衡量|核验|验证)[^。；，]{0,18}(?:模型行为|智能体能力|智能体表现|模型质量|推理质量|协作表现)'
        r'|(?:运行|建立|编写|设计)[^。；，]{0,24}(?:能力评测|回归评测|评测用例|智能体评测|模型评测)'
        r'|\b(?:run|design|prepare|execute|build)\b[^.;]{0,33}\b(?:agent evaluation|model evaluation|eval harness|evaluation suites?|regression evals?)\b'),
    'handoff_context': ('整理会话交接材料',
        r'(?:生成|写下|编写|创建|保存|整理)[^。；，]{0,20}(?:会话交接|交接摘要|交接文档|会话\s*handoff|任务交接)'
        r'|\b(?:create|write|prepare|save|produce)\b[^.;]{0,29}\b(?:handoff document|handover notes|conversation handoff|handoff summary)\b'),
    'manage_context_window': ('管理编码与模型上下文',
        r'(?:控制|管理|整理|压缩|减少|限制)[^。；，]{0,23}(?:上下文消耗|上下文窗口|上下文占用|上下文大小|上下文预算|token\s*消耗|读取.{0,8}输出.{0,8}开销)'
        r'|(?:选择|规划|维持|设定|准备)[^。；，]{0,35}(?:上下文策略|上下文预算|上下文封装|上下文包)'
        r'|\b(?:prepare|maintain|manage|compress|trim|reduce|choose)\b[^.;]{0,35}\b(?:context window|context budget|context pack|context consumption|token overhead)\b'),
    'agent_orchestration': ('编排多智能体协作',
        r'(?:协调|编排|组织|调度|分派)[^。；，]{0,24}(?:多个智能体|多智能体|多个代理|子代理|多角色独立分析|多个\s*agents?\b)'
        r'|\b(?:coordinate|orchestrate|schedule|compose|spawn)\b[^.;]{0,30}\b(?:multiple agents|agent team|parallel agents|multi-agent workflow|subagents)\b'),
    'retrieve_with_index': ('构建知识索引与检索',
        r'(?:构建|创建|生成|建立|更新|索引|转换成)[^。；，]{0,28}(?:向量索引|知识索引|可检索索引|向量检索库|文档索引|搜索索引)'
        r'|\b(?:build|create|implement|index|ingest|update)\b[^.;]{0,31}\b(?:retrieval index|search index|semantic index|retrieval-augmented generation|rag pipeline|document index)\b'),
    'train_model': ('训练或微调模型',
        r'(?:训练|微调|对齐|蒸馏)[^。；，]{0,24}(?:策略模型|分类模型|语言模型|目标模型|大模型|llm\b|模型参数)'
        r'|\b(?:train|fine[- ]tune|distill|align)\b[^.;]{0,32}\b(?:policy model|language model|classifier|llm|model weights)\b'),
    'write_recommendations': ('整理可执行建议',
        r'(?:给出|提供|提出|形成|制定|编写|整理)[^。；，]{0,19}(?:改进建议|优化建议|可执行建议|实施建议|处理建议|决策建议|结构化建议)'
        r'|\b(?:provide|produce|develop|prepare|deliver)\b[^.;]{0,33}\b(?:structured recommendations|actionable recommendations|implementation recommendations|improvement recommendations|prioritized recommendations)\b'
        r'|\b(?:handlungsempfehlung|verbesserungsvorschläge|konkrete empfehlungen)\b[^.;]{0,33}\b(?:erstellen|formulieren|ausarbeiten|ableiten)\b'),
    'compare_materials': ('比对材料与记录',
        r'(?:对照|比对|核对|交叉核验)(?!所需|需要|前准备)[^。；，]{0,20}(?:文件记录|两个版本|原始记录|原始凭证|两份文件|材料与|发票与|规定与|账目与)'
        r'|\b(?:compare|cross-check|reconcile|verify)\b[^.;]{0,31}\b(?:document versions?|source records?|invoices?|cross references?|source provisions?)\b'
        r'|\b(?:unterlagen|belege|aktenstand|dokumentversionen|rechnungen)\b[^.;]{0,26}\b(?:abgleichen|gegenprüfen|vergleichen)\b'),
    'draft_deliverable': ('起草可审阅材料',
        r'^(?:按[^。；，]{0,14})?(?:起草|拟定|撰写)[^。；，]{0,27}(?:草案|初稿|声明|条文|文稿|文书|备忘|准则|公函|章程|决议|来信|信函|批复|通知|意见书|意见稿|答复|说明稿)'
        r'|\b(?:draft|write|prepare|compose)\b[^.;]{0,35}\b(?:written statement|draft text|proposed wording|decision memo|draft response|statement for review|submission draft)\b'
        r'|\b(?:schriftlichen entwurf|textbaustein|stellungnahme|kurzvermerk|aktenvermerk|ausformulierten text|vertragsentwurf|mandantenbrief)\b[^.;]{0,45}\b(?:erstellen|entwerfen|formulieren|ausarbeiten|verfassen)\b'),
    'inspect_defined_scope': ('核查指定事项',
        r'^(?:审查|核查|逐项审核|逐项核实|复查|核对)[^。；，]{0,22}(?:权利义务|要件|措施|证据|资格|争点|事实|行使条件|执行情况|工作结果|交易记录|用量|流程|审核决定|前提|限制|约束)'
        r'|\b(?:voraussetzungen|einordnung|sachverhalt|wirksamkeit|anforderungen|rechtsfolgen|beschränkungen)\b[^.;]{0,38}\b(?:prüfen|sichten|überprüfen|verifizieren|gegenprüfen)\b'
        r'|\b(?:verify|review|inspect|check)\b[^.;]{0,23}\b(?:case facts|legal conditions|stated limits|stated requirements|procedure status|implementation findings|documented constraints)\b'),
    'compute_quantities': ('计算数值与指标',
        r'(?:计算|求出|评估|估算|复核)[^。；，]{0,17}(?:计数|差值|变化率|比率|指标值|加权平均|实际数值|边际值|合计|持续时间|数值结果)'
        r'|\b(?:compute|calculate|estimate|measure|quantify)\b[^.;]{0,27}\b(?:total|rate|ratio|difference|average|duration|change percentage|numeric value|metric)\b'
        r'|\b(?:summe|kennzahl|betrag|aufwand|dauer|quote)\b[^.;]{0,26}\b(?:berechnen|ermitteln|quantifizieren|messen)\b'),
    'migrate_system': ('迁移系统、数据或版本',
        r'(?:迁移|转换|移植|升级)[^。；，]{0,24}(?:数据库|存量数据|数据结构|应用程序|项目|集群|系统|运行框架|并发模型)'
        r'|\b(?:migrate|upgrade|port|move)\b[^.;]{0,23}\b(?:existing data|database|application|existing project|runtime|schema|infrastructure)\b'
        r'|\b(?:planlamak|uygulamak)\b[^.;]{0,30}\bmigration\b|\bmigration\b[^.;]{0,35}\b(?:planlamak|uygulamak)\b'),
    'compress_model': ('剪枝、量化或压缩模型',
        r'(?:剪枝|量化|压缩)[^。；，]{0,20}(?:语言模型|模型权重|目标模型|大模型|llm\b)|对[^。；，]{0,22}(?:模型|llm\b)进行(?:剪枝|量化|压缩)'
        r'|\b(?:compress|prune|quantize|quantise)\b[^.;]{0,24}\b(?:llm|model|model weights|language model|transformer)\b'),
    'run_model_inference': ('运行模型推理',
        r'(?:加载|准备|运行|启动|部署)[^。；，]{0,27}(?:gguf\s*模型|本地推理|模型推理|推理服务)'
        r'|\b(?:run|start|launch|serve|load)\b[^.;]{0,28}\b(?:local model inference|inference server|local inference|gguf model)\b'),
    'style_artifact': ('应用品牌视觉规范',
        r'(?:应用|套用|遵循)[^。；，]{0,22}(?:品牌颜色|品牌配色|品牌视觉规范|品牌字体|品牌视觉样式)'
        r'|\b(?:apply|use|follow)\b[^.;]{0,28}\b(?:brand colors?|brand colours?|brand typography|brand visual guidelines|brand styling)\b'),
    'import_data': ('导入或批量加载数据',
        r'(?:导入|批量加载|加载到)[^。；，]{0,22}(?:数据|文件|数据集|仓库|数据库|图存储)|将[^。；，]{0,19}(?:数据|文件|数据集)加载到'
        r'|\b(?:import|load|bulk[- ]load|ingest)\b[^.;]{0,28}\b(?:dataset|data files?|rdf files?|records?)\b'),
    'clarify_intent': ('澄清用户意图与需求',
        r'(?:询问|提出)[^。；，]{0,15}(?:澄清问题|必答问题)|(?:澄清|确认|对齐)[^。；，]{0,18}(?:用户的?真实意图|用户意图|用户请求|业务需求|用户要求|关键问题)'
        r'|\b(?:ask|raise)\b[^.;]{0,22}\bclarifying questions\b|\bclarify\b[^.;]{0,22}\b(?:user intent|user request|user requirements|the brief|unclear requirements)\b'),
    'accounting_treatment': ('确定会计处理与披露',
        r'(?:编制|确定|应用|完成|分析|选择)[^。；，]{0,26}(?:初始会计处理|会计政策|会计确认|财务列报|会计披露|财务披露|财务报表编制)'
        r'|\b(?:apply|determine|select|prepare|perform)\b[^.;]{0,38}\b(?:accounting treatment|financial statement disclosures?|accounting recognition|accounting measurement|financial reporting treatment)\b'
        r'|\b(?:bilanzierung|bilanzielle behandlung|ansatz und bewertung)\b[^.;]{0,35}\b(?:bestimmen|festlegen|prüfen|ermitteln)\b'),
    'process_payroll': ('办理工资扣缴与社保',
        r'(?:办理|履行|计算|执行|处理|确定|汇缴|核对)[^。；，]{0,22}(?:工资.{0,8}(?:个税|代扣|扣缴)|薪资.{0,8}(?:代扣|扣缴)|社保缴费|雇主供款|员工供款|养老金供款|工资预扣所得税)'
        r'|\b(?:prepare|compute|process|calculate|withhold|remit|record)\b[^.;]{0,34}\b(?:payroll run|payroll withholding|payroll tax|social insurance contributions?|social security contributions?|employer contributions?)\b'),
    'assess_tax_obligations': ('确定纳税与申报义务',
        r'(?:判断|确定|核查|识别|审查)[^。；，]{0,22}(?:纳税义务|扣缴义务|税务身份|申报义务|缴税义务|应税范围|是否须缴|是否必须申报)'
        r'|\b(?:determine|identify|assess|verify|establish)\b[^.;]{0,36}\b(?:tax obligations?|filing obligations?|tax liability|withholding obligations?|registration requirements?|taxable status)\b'),
    'vat_treatment': ('处理增值税交易',
        r'(?:分析|分类|准备|审核|核对|整理|识别)[^。；，]{0,22}(?:增值税交易|vat\s*申报交易|iva\s*交易|进项税|销项税|增值税(?:抵扣|处理))'
        r'|\b(?:classify|assess|review|prepare|apply)\b[^.;]{0,32}\b(?:vat treatment|vat transactions?|gst transactions?|iva transactions?|input tax|output tax)\b'),
    'issue_invoice': ('开具或报送发票',
        r'(?:生成|开具|报送|提交|上传|作废|更正)[^。；，]{0,18}(?:发票|电子发票|发票数据|发票记录)'
        r'|\b(?:generate|issue|create|report|submit|upload|cancel|correct)\b[^.;]{0,24}\b(?:invoices?|invoice records?|invoice data|tax invoice)\b'
        r'|\b(?:emitir|reportar|enviar)\b[^.;]{0,26}\b(?:facturas?|faturas?|facturaci[oó]n electr[oó]nica)\b'),
    'design_interface_layout': ('设计页面布局与响应式结构',
        r'(?:设计|实现|创建|调整|组织|规划)[^。；，]{0,22}(?:页面布局|视图布局|响应式布局|界面布局|栅格布局)'
        r'|\b(?:design|implement|create|adjust|structure)\b[^.;]{0,30}\b(?:web layout|page layout|responsive layout|grid layout|interface layout)\b'),
    'design_motion': ('设计与制作界面动效',
        r'(?:设计|制作|创建|实现|调整)[^。；，]{0,24}(?:界面动效|交互动效|滚动动效|滚动显现动画|微交互动画)'
        r'|\b(?:design|create|implement|prototype)\b[^.;]{0,29}\b(?:interface animation|ui animation|scroll-driven animation|scroll reveal animation)\b'),
    'improve_accessibility': ('检查与改进界面可访问性',
        r'(?:评估|审计|修复|检查|测试|改进|改善)[^。；，]{0,22}(?:可访问性|无障碍(?:性|兼容|体验|支持))'
        r'|\b(?:audit|test|fix|improve|evaluate)\b[^.;]{0,29}\b(?:accessibility|keyboard navigation|screen reader support)\b'),
    'manage_ui_state': ('实现界面状态与数据流',
        r'(?:实现|管理|组织|设计|配置)[^。；，]{0,18}(?:视图状态|界面状态|组件状态|客户端状态|状态管理|双向绑定)'
        r'|\b(?:implement|manage|design|handle)\b[^.;]{0,24}\b(?:ui state|view state|component state|client state|state management)\b'),
    'verify_source_support': ('核查关键陈述的来源依据',
        r'(?:核查|核验|核实|验证|交叉核对|查证)[^。；，]{0,20}(?:关键陈述|核心主张|引文准确性|引用是否真实|引用的原始资料)'
        r'|(?:核查|核验|核实|校验|逐条核对)(?![、，])(?:已汇编的研究材料及其来源、)?[^。；，]{0,14}'
        r'(?:(?:引文|引证|引用)(?!的?(?:格式|样式|数量))|判例出处)'
        r'|\b(?:verify|cross[- ]check|validate)\b(?: (?:the|every|all|individual|legal|case-law)){0,3} (?:citations?|quotations?)\b(?! (?:style|formatting|count))'
        r'|\b(?:tragende aussagen|tragende rechtss[aä]tze)\b[^.;]{0,65}\b(?:verifizieren|[uü]berpr[uü]fen|absichern|gegenpr[uü]fen)\b'
        r'|\b(?:verify|cross[- ]check|confirm)\b[^.;]{0,25}\b(?:citation accuracy|cited sources|supporting citations|key claims against|factual claims against)\b'),
    'review_data_protection': ('审查个人数据处理与隐私影响',
        r'(?:审查|评估|核查|识别)[^。；，]{0,22}(?:隐私影响|个人数据处理|个人信息处理活动|数据保护影响)'
        r'|\b(?:assess|review|audit)\b[^.;]{0,35}\b(?:personal data processing|data protection impacts?|privacy impacts?)\b'
        r'|\b(?:produce|prepare|produzir|elaborar)\b[^.;]{0,18}\b(?:ripd|data protection impact assessment)\b'),
    'send_message': ('发送消息或发布频道通知',
        r'(?:向|在)[^。；，]{1,27}(?:频道|群聊|工作区)[^。；，]{0,9}(?:发送|发布|投递)(?:消息|通知)'
        r'|\b(?:send|post|publish)\b[^.;]{0,20}\b(?:message|announcement|notification)\b[^.;]{0,28}\b(?:channel|chat|workspace)\b'),
    'upload_files': ('上传文件至指定服务',
        r'(?:上传|传送)[^。；，]{0,21}(?:本地文件|选定文件|指定文件|媒体文件)|将[^。；，]{0,21}(?:本地文件|选定文件|指定文件|媒体文件)上传'
        r'|\bupload\b[^.;]{0,28}\b(?:local files?|selected files?|media files?|attachments?)\b'),
    'manage_access': ('授予、共享或撤销访问权限',
        r'(?:授予|撤销|移除|调整)[^。；，]{0,24}(?:访问权限|访问权|协作权限|阅读权限)|将[^。；，]{0,24}(?:文件|文件夹|文档|看板)[^。；，]{0,24}(?:与[^。；，]{0,15}共享|共享给)'
        r'|\b(?:grant|revoke|change|manage)\b[^.;]{0,24}\b(?:access permissions?|access rights?|collaborator access)\b'
        r'|\bshare\b[^.;]{0,25}\b(?:files?|folders?|documents?|boards?)\b[^.;]{0,24}\bwith\b'),
    'security_review': ('审计和加固系统安全',
        r'(?:审查|审计|加固|扫描)[^。；，]{0,22}(?:自有代码|源码安全|安全配置|依赖漏洞|认证配置|网络暴露)'
        r'|\b(?:audit|review|harden|scan)\b[^.;]{0,27}\b(?:source code security|application security|authentication configuration|repository security)\b'),
    'forensic_analysis': ('分析和保全事件证据',
        r'(?:分析|保全|提取|整理)[^。；，]{0,20}(?:内存转储|取证痕迹|取证证据|事件证据|恶意样本的元数据)'
        r'|\b(?:analyze|inspect|preserve|collect)\b[^.;]{0,26}\b(?:memory dumps?|forensic evidence|incident evidence|malware metadata)\b'),
    'detect_incidents': ('检测与研判安全事件',
        r'(?:检测|监测|研判|识别)[^。；，]{0,20}(?:可疑进程|恶意执行|凭据转储活动|可疑认证|横向移动行为|异常登录行为)'
        r'|\b(?:detect|identify|monitor)\b[^.;]{0,25}\b(?:suspicious logins?|lateral movement|malicious execution|security incidents?)\b'),
    'prepare_food': ('烹调与制作食品',
        r'(?:烹调|烹饪|烘烤|腌制|配制)[^。；，]{0,20}(?:菜肴|食品|面包|糕点|果酱|泡菜|酸菜)|制作[^。；，]{0,20}(?:料理|餐点|面包|泡菜|酸菜)'
        r'|\b(?:cook|prepare|bake|make)\b[^.;]{0,26}\b(?:sauerkraut|bread|pickles?|pastr(?:y|ies)|meal|jam)\b'),
    'translate_text': ('翻译文本与本地化文档',
        r'(?:将|把)[^。；，]{0,25}(?:文本|文档|文稿|材料|章节)[^。；，]{0,18}(?:译成|翻译为|翻译成)|为[^。；，]{0,26}生成[^。；，]{0,16}(?:目标语言|指定语言)的?翻译'
        r'|\b(?:translate|locali[sz]e)\b[^.;]{0,25}\b(?:text|documents?|documentation|articles?|manuscripts?)\b'),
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


def fixture_path(path):
    """A file under an explicit test fixture directory represents a sample for that suite."""
    parts = [piece.casefold() for piece in PurePosixPath(path).parts]
    return any((parent in ('test', 'tests') and (child == 'fixtures' or child.endswith('-fixtures')))
               or (parent == 'evals' and child in ('skills', 'test_skills'))
               or (parent == 'mcp_servers' and child.startswith('.test-client') and 'tests' in parts[:index])
               or (parent == 'test_projects' and 'canary_specs' in parts[:index] and 'tests' in parts[:index])
               for index, (parent, child) in enumerate(zip(parts, parts[1:])))


def material_kind(skill):
    """Give an entry-level label supported by its own title, summary or saved steps."""
    title, summary = skill.get('record_title', '').strip(), skill.get('summary', '').strip()
    source_path = skill.get('record_source_path', '')
    if source_path and fixture_path(source_path):
        return 'test_fixture', 'source_path', source_path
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
