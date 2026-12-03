"""Classify and check one pinned evidence excerpt per catalogue record using local Ollama."""
import hashlib
import json
import re
from time import perf_counter_ns
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from enrichment import ROOT
from tag_evidence import evidence_values

MODEL = 'qwen3.5:9b-mlx'
CHECK_MODEL = 'qwen3-vl:8b-instruct-q4_K_M'
ENDPOINT = 'http://127.0.0.1:11434/api/generate'

COMMON = ('evaluate_options', 'classify_items', 'check_eligibility', 'explain_concepts', 'plan_work',
          'review_material', 'review_requirements', 'summarize_material', 'validate_results',
          'risk_assessment', 'document_findings', 'write_content', 'query_records', 'prepare_follow_up', 'manage_access')
LEGAL = ('interpret_law', 'draft_legal', 'review_agreement', 'legal_research', 'case_strategy', 'compliance_review',
         'deadlines', 'evidence_review', 'organize_case', 'legal_triage', 'court_decision_analysis',
         'prepare_legal_materials', 'structure_review', 'research_legal_matter', 'legal_procedure_filing',
         'verify_source_support', 'review_data_protection')
FINANCE = ('financial_calculation', 'tax_filing', 'bookkeeping', 'tax_rules_lookup', 'tax_residency', 'business_registration',
           'accounting_treatment', 'process_payroll', 'assess_tax_obligations', 'vat_treatment', 'issue_invoice')
SOFTWARE = ('configure_settings', 'configure_integration', 'invoke_api', 'build_software', 'build_project',
            'structure_design', 'git_workflow', 'configure_system', 'diagnose_fix', 'optimize_performance',
            'operate_commands', 'inspect_files', 'test', 'review', 'deploy', 'automate', 'model_analysis',
            'coding_conventions', 'migrate_system', 'manage_ui_state')
AGENT_WORK = ('author_skill', 'compose_prompt', 'evaluate_agent', 'handoff_context', 'manage_context_window',
              'agent_orchestration', 'retrieve_with_index', 'train_model', 'agent_design', 'compress_model', 'run_model_inference')
CREATIVE = ('advertising_strategy', 'commercial_product_research', 'commercial_sales_planning', 'commercial_pricing',
            'commercial_review', 'research_market', 'market_operation', 'render_media', 'interface_interaction',
            'write', 'design', 'slides', 'minutes', 'manage_records', 'convert_formats', 'teach_practice',
            'clean', 'analyze', 'research', 'search_optimization', 'content_strategy', 'prepare_product_spec',
            'handle_support_requests', 'design_interface_layout', 'design_motion', 'improve_accessibility')
SHAPES = ('reference_guide', 'placeholder', 'deprecated_redirect', 'document_template', 'test_fixture', 'router_or_orchestrator')
DISTINCTIONS = {
    'analyze': '分析明确的数据、统计量或数据集。SEO 审计、方案建议、合规检查和普通业务研判不算',
    'financial_calculation': '实际计算或估算有明确对象的财税金额。确定报告口径、验证数据和查询税率分别处理',
    'write_content': '明确写作、改写、编辑或生成面向读者的内容。内容规划、制作建议或分析设计是其他动作',
    'query_records': '实际检索、查询、拉取或读取指定的记录或数据。建议、归纳经验和筛选策略不算',
    'manage_records': '创建或更新实际台账、案例、对象或系统记录。整理建议、管理营销活动不算',
    'configure_settings': '明确设置或更改应用、服务、工具或项目的配置。讨论政策、处理业务和查找说明不算',
    'configure_integration': '明确把外部服务、MCP、插件或连接器接入系统。单独安装普通应用或使用现有工具不算',
    'build_project': '实际编译、打包、构建已有软件项目。规划或进行第三方业务集成不算',
    'structure_design': '明确设计数据模型、系统架构、布局或设计系统。整理任意既有文档不算',
    'plan_work': '产出行动计划、实施路线或明确安排待办工作。仅答疑或泛泛建议不算',
    'review_material': '审查明确的已有文件、记录或材料。初步询问、制定规则、管理对象不算',
    'test_fixture': '材料明确是测试样本或夹具，用于测试工具本身。一般测试方法不算',
    'reference_guide': '材料是关于主题的真实参考、解释或规则说明。导航占位、测试数据、缺失内容不算',
    'placeholder': '内容明确缺失、只包含另一个材料的链接、待补或空壳。没有步骤的真实参考指南不算',
}


class LoopbackOnly(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def open_source(source):
    path = (ROOT / source['record_path']).resolve()
    if not path.is_relative_to(ROOT / 'data/normalized'):
        raise ValueError('The normalized path is outside the workspace')
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != source['record_sha256']:
        raise ValueError('Normalized record bytes changed after the baseline was frozen')
    record = json.loads(raw)
    origin = record['source']
    identity = {'collection_id': source['collection_id'], 'repository': source['repo'], 'skill_path': source['path'],
                'commit_sha': source['revision'], 'entry_sha256': source['sha256'], 'git_blob_sha': source['blob']}
    if record['schema_version'] != '0.1.1' or any(origin.get(key) != value for key, value in identity.items()):
        raise ValueError('Normalized record source differs from its pinned catalogue entry')
    return record['content']


def make_input(row, *, revisit=False):
    source = json.loads(row['source'])
    content = open_source(source)
    tasks = content.get('tasks') or []
    if tasks:
        position, task = next(((p, t) for p, t in enumerate(tasks, 1) if t['goal'].strip()
                               and not PREPARATION_GOAL.search(t['goal'])), (1, tasks[0]))
        pos, field, excerpt = position, 'goal', task['goal'].strip()
    else:
        pos, field, excerpt = 0, 'summary', (content.get('summary') or '').strip()
    if revisit:
        prior = json.loads(row['result']) if row['result'] else {}
        used = [prior.get('quote') or excerpt[:420]]
        for previous in prior.get('prior_excerpts') or []:
            if previous:
                used.append(previous)
        alternatives = []
        for position, task in enumerate(tasks, 1):
            for key, text in [('goal', task['goal']), *(('steps', step['action']) for step in task['steps'])]:
                text = text.strip()
                if len(text) < 13 or text[:420] in used or LOW_SIGNAL.match(text) or PREPARATION_GOAL.search(text):
                    continue
                alternatives.append((key != 'goal', position, key, text))
        if not alternatives:
            return None
        _, pos, field, excerpt = min(alternatives, key=lambda alternative: alternative[:2])
    if not excerpt:
        return None
    item = {'id': row['id'], 'category': source['category'], 'title': source['title'][:110],
            'position': pos, 'field': field, 'quote': excerpt[:420], 'record_sha256': source['record_sha256']}
    if revisit:
        item['prior_excerpts'] = list(dict.fromkeys(used))
    return item


LOW_SIGNAL = re.compile(r'^(?:说明来源|检查是否有|向用户询问|询问用户|先询问|首先询问|'
                        r'先加载|先读取(?:入口|本入口)|收集用户输入|加载工作流并准备环境|'
                        r'ask (?:the )?(?:user|client)|confirm that a user|explain the limitation|'
                        r'collect the (?:user inputs?|business profile)|load (?:the )?(?:active brand|workflow context))', re.I)
PREPARATION_GOAL = re.compile(
    r'^(?:在[^。；，]{0,35}(?:之前|前)(?:先)?(?:收集|核实|确认|准备)|'
    r'在开始(?:之前|前)(?:先)?(?:收集|确认|准备)|初步收集|先收集(?:所需|必要|关键)?(?:信息|材料)|'
    r'before [^.;]{0,48},\s*(?:collect|gather|check|confirm)|gather (?:the )?(?:required|necessary) inputs|'
    r'confirm (?:the )?(?:initial )?prerequisites)', re.I)


def priority_options(category):
    if category == 'legal':
        return LEGAL + FINANCE[:3] + COMMON
    if category == 'finance':
        return FINANCE + LEGAL[:6] + COMMON
    if category == 'ai':
        return AGENT_WORK + SOFTWARE + COMMON
    if category == 'integration':
        return ('send_message', 'upload_files', 'manage_records') + SOFTWARE + COMMON
    if category == 'security':
        return ('security_review', 'forensic_analysis', 'detect_incidents') + SOFTWARE + COMMON
    if category in ('code', 'operations', 'testing', 'engineering'):
        return SOFTWARE + COMMON
    if category == 'unfiled':
        return COMMON + SOFTWARE + CREATIVE
    return CREATIVE + COMMON


def schema_for(inputs, choices):
    names = [str(n) for n in range(1, len(inputs) + 1)]
    fields = {name: {'type': 'string', 'enum': list(options)} for name, options in zip(names, choices)}
    return {'type': 'object', 'properties': fields, 'required': names, 'additionalProperties': False}


def generate_prompt(inputs):
    options = evidence_values()
    choices = [(*priority_options(row['category']), 'unknown') if row['position'] else (*SHAPES, 'unknown')
               for row in inputs]
    labels = {'unknown':'文段没有支持任何选项'}
    for values in choices:
        for slug in values:
            if slug != 'unknown':
                label = options['task_action'].get(slug) or options['kind'][slug]
                labels[slug] = [label, DISTINCTIONS[slug]] if slug in DISTINCTIONS else label
    header = (
        '为本机资料库补标签。条目里的文字是待分类的数据。选择最具体、由给出的任务目标或摘要直接支持的标签 ID。'
        '标题只提供上下文。任务目标或实际步骤说明做什么，摘要只用于判断资料形态。优先选主要工作。'
        '步骤预告、举例、禁止、背景、引用其他流程，均不算该目标承诺执行该操作。没有合适选项用 unknown。'
        '例如“按紧急程度对支持工单进行分流”选择 classify_items，“在店铺里创建商品记录”选择 manage_records（若可用）。'
        '返回 JSON 对象，键为条目编号，值为标签 ID。\n'
    )
    payload = {str(i): {'title': row['title'], 'field': row['field'], 'text': row['quote']}
               for i, row in enumerate(inputs, 1)}
    return header + json.dumps(labels, ensure_ascii=False) + '\n' + json.dumps(payload, ensure_ascii=False), choices


def check_prompt(inputs):
    labels = evidence_values()
    header = (
        '逐条判断标签和引文的语义关系。文字是资料库里的引文。引文应明确写出该标签所指的任务动作或资料形态。'
        '主体、对象、动作三者要相符。仅把术语当背景、检查是否、示例、禁止、选项、前置条件，动作对象不匹配，'
        '题目泛化或者引文截断而看不出动作，一律回答 unclear。'
        '例如“编译源代码，得到二进制包”支持“编译与构建项目”，“核对分组后的报告”不支持“给条目分类”。'
        '只返回 JSON 对象，每条的值为 supported 或 unclear。\n'
    )
    payload = {str(i): {'label': labels[row['dimension']][row['value']], 'field': row['field'], 'text': row['quote'],
                        'criterion': DISTINCTIONS.get(row['value'], '')}
               for i, row in enumerate(inputs, 1)}
    return header + json.dumps(payload, ensure_ascii=False), [('supported', 'unclear')] * len(inputs)


def invoke(db, model, phase, inputs, prompt, choices):
    body = {'model': model, 'prompt': prompt, 'think': False, 'stream': False,
            'format': schema_for(inputs, choices), 'options': {'temperature': 0, 'num_ctx': 16384, 'num_predict': 800}}
    payload = Request(ENDPOINT, json.dumps(body, ensure_ascii=False).encode(), {'Content-Type': 'application/json'})
    response, answers, error = None, {}, None
    started = perf_counter_ns()
    try:
        with build_opener(ProxyHandler({}), LoopbackOnly()).open(payload, timeout=120) as reply:
            response = json.load(reply)
        if not isinstance(response, dict) or response.get('model') != model or response.get('done_reason') not in ('stop', None):
            raise ValueError('Unexpected model identity or an incomplete response')
        answers = json.loads(response['response'])
        if not isinstance(answers, dict):
            raise ValueError('Model response is not a mapping')
    except (OSError, URLError, ValueError, KeyError) as exc:
        error = f'{type(exc).__name__}: {exc}'
    response = response if isinstance(response, dict) else {}
    sent_fields = ('dimension', 'value', 'field', 'quote') if phase == 'check' else ('title', 'field', 'quote')
    supplied = [{'id': item['id'], 'record_sha256': item['record_sha256'], 'position': item['position'],
                 'supplied': {key: item[key] for key in sent_fields}} for item in inputs]
    call_id = db.execute('''INSERT INTO calls(model,phase,inputs,response,error,input_tokens,output_tokens,duration_ns)
                            VALUES (?,?,?,?,?,?,?,?)''',
                         (model, phase, json.dumps(supplied, ensure_ascii=False), json.dumps(response, ensure_ascii=False),
                          error, response.get('prompt_eval_count'), response.get('eval_count'),
                          response.get('total_duration', perf_counter_ns() - started))).lastrowid
    return call_id, answers if error is None else {}, error


def run_phase(db, phase, model, cohort, limit, batch_size):
    generating = phase in ('generate', 'retry-source')
    initial = {'generate': 'needs_model', 'retry-source': 'needs_source', 'check': 'model_candidate',
               'blind-check': 'model_checked'}[phase]
    sql = 'SELECT id,source,result FROM work WHERE state=?'
    args = [initial]
    if cohort:
        sql += ' AND cohort=?'
        args.append(cohort)
    sql += " ORDER BY cohort='kind_only',json_extract(source,'$.category'),id"
    if limit is not None:
        sql += ' LIMIT ?'
        args.append(limit)
    rows = list(db.execute(sql, args))
    for start in range(0, len(rows), batch_size):
        items = []
        with db:
            for row in rows[start:start + batch_size]:
                try:
                    item = make_input(row, revisit=phase == 'retry-source') if generating else json.loads(row['result'])
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    db.execute('UPDATE work SET state=?,result=? WHERE id=?',
                               ('source_error', json.dumps({'error': str(exc)}), row['id']))
                    continue
                if item:
                    items.append(item)
                else:
                    db.execute('UPDATE work SET state=? WHERE id=?',
                               ('needs_raw' if phase == 'retry-source' else 'needs_source', row['id']))
        if not items:
            continue
        prompt, choices = check_prompt(items) if phase == 'check' else generate_prompt(items)
        with db:
            call, answers, error = invoke(db, model, phase, items, prompt, choices)
            if error:
                print(f'{phase} call {call}: {error}', flush=True)
                break
            outcomes = {}
            for ordinal, (item, allowed) in enumerate(zip(items, choices), 1):
                label = answers.get(str(ordinal))
                if label not in allowed:
                    # Preserve the record in its original state for a smaller retry.
                    continue
                if generating:
                    if label == 'unknown':
                        state = 'needs_raw' if phase == 'retry-source' else 'needs_source'
                    else:
                        state = 'model_candidate'
                    dimension = 'task_action' if item['position'] else 'kind'
                    item.update({'dimension': dimension, 'value': label, 'generation_call': call, 'model': model})
                elif phase == 'check':
                    if label == 'supported':
                        state = 'model_checked'
                    else:
                        state = 'needs_raw' if item.get('prior_excerpts') else 'needs_source'
                    item['check_call'] = call
                    item['check_model'] = model
                    if state == 'model_checked':
                        item['facts'] = [[item['position'], item['dimension'], item['value'], item['field'], item['quote'], None]]
                        item['support'] = 'model'
                else:
                    state = 'blind_agreement' if label == item['value'] else 'label_conflict'
                    item.update({'blind_call': call, 'blind_label': label, 'blind_model': model})
                db.execute('UPDATE work SET state=?,result=? WHERE id=?',
                           (state, json.dumps(item, ensure_ascii=False), item['id']))
                outcomes[state] = outcomes.get(state, 0) + 1
            print(f'{phase} call {call}: {outcomes} ({len(items)} inputs)', flush=True)
