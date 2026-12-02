#!/usr/bin/env python3
"""Versioned skill enrichment sidecar. It does not alter classification v2 records."""
import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
import json
from pathlib import Path
import re
import resource
import sqlite3
import sys
import time

from classification_overrides import static_topics
from task_search import ACTION_TAGS, TOOL_TAGS
from taxonomy import CATEGORIES, LABELS, UNSORTED_TOPIC, term_pattern

SCHEMA = 'atlas-skill-enrichment/v0.1'
ROOT = Path(__file__).resolve().parents[1]
DIMENSIONS = (
    'task_action', 'tools', 'input_kind', 'output_kind', 'scenario',
    'requirements', 'side_effects', 'kind',
)
STATES = ('known', 'partial', 'unknown', 'not_applicable', 'conflict')
TOOL_ROLES = (
    'required', 'conditional', 'optional', 'alternative', 'example',
    'target_platform', 'mentioned', 'prohibited', 'unknown',
)
SUPPORT = ('direct_explicit', 'deterministic_alias', 'legacy_unverified', 'bounded_inference')
AXES = (
    'source_fidelity', 'structural_completeness', 'actionability',
    'limitations_and_risks', 'classification_and_tag_fit',
)
AXIS_VALUES = ('unknown', 'pass', 'limited', 'fail', 'not_applicable')
STRONG_ROLES = {'required', 'conditional'}
CHOICE_ROLES = {'optional', 'alternative'}
TAG_ROLE_FILTERS = ('any', 'required', 'choice', 'prohibited', 'legacy')
ROLE_GUIDANCE = (
    '选项用 optional 或 alternative，条件用 conditional，禁止用 prohibited；'
    '“不会覆盖文件”只是没有该副作用。风险引用同时保留动作和前面的条件或否定。'
    'Excel 等应用只在证据说到实际使用该应用时标为 tools，Excel 文件和导出格式标到输入或输出的 spreadsheet。'
    '如果引用只在某项任务里，保留对应任务序号，避免将条件或风险扩大到整条记录。'
)
ALIASES = {
    'postgres': 'postgresql', 'postgresql': 'postgresql', 'google sheets': 'gsheets',
    'google sheet': 'gsheets', '谷歌表格': 'gsheets',
}
INPUT_KINDS = (
    'text', 'document', 'url', 'repository', 'structured_data', 'image', 'audio',
    'video', 'database', 'api_payload', 'user_constraints', 'spreadsheet',
)
OUTPUT_KINDS = (
    'report', 'document', 'code', 'dataset', 'visualization', 'image', 'audio',
    'video', 'configuration', 'decision_or_plan', 'remote_state_change', 'spreadsheet',
)
KIND_VALUES = (
    'reference_guide', 'execution_workflow', 'connector_integration', 'document_template',
    'router_or_orchestrator', 'scaffold', 'placeholder', 'deprecated_redirect',
)
VALUE_LABELS = {
    'input_kind': {
        'text': '文本', 'document': '文档', 'url': '链接', 'repository': '代码仓库',
        'structured_data': '结构化数据', 'image': '图片', 'audio': '音频', 'video': '视频',
        'database': '数据库', 'api_payload': 'API 请求数据', 'user_constraints': '用户约束', 'spreadsheet': '电子表格',
    },
    'output_kind': {
        'report': '报告', 'document': '文档', 'code': '代码', 'dataset': '数据集',
        'visualization': '可视化', 'image': '图片', 'audio': '音频', 'video': '视频',
        'configuration': '配置', 'decision_or_plan': '决策或计划', 'remote_state_change': '远程状态变更',
        'spreadsheet': '电子表格',
    },
    'kind': {
        'reference_guide': '参考指南', 'execution_workflow': '执行流程', 'connector_integration': '连接器或集成',
        'document_template': '文档模板', 'router_or_orchestrator': '路由或编排',
        'scaffold': '项目脚手架', 'placeholder': '占位材料', 'deprecated_redirect': '弃用或重定向',
    },
    'requirements': {'authentication': '登录认证', 'network': '网络连接', 'permission': '权限'},
    'side_effects': {'secrets_handling': '密钥处理'},
}
# The phrases are evidence anchors for generated candidates. They do not assign tags or roles.
ADDITIONAL_TERMS = {
    'scenario': {
        'before_release': ('发布前', '发布前|上线前|before release|before deployment'),
        'production_incident': ('线上故障', '生产故障|线上故障|生产事故|production incident|production outage'),
        'data_migration': ('迁移存量数据', '迁移现有数据|数据迁移期间|迁移数据库时|during data migration|migrating an existing database'),
        'new_project': ('新项目初始化', '从零创建项目|新建项目时|新项目初始化|greenfield project|starting a new project'),
    },
    'side_effects': {
        'file_overwrite': ('覆盖文件', '覆盖已有文件|覆盖已有输出文件|覆盖现有文件|覆盖原文件|覆盖同名文件|覆盖输入文件|overwrite existing file|overwrite the original file'),
        'data_deletion': ('删除数据', '永久删除|删除现有数据|清空数据库|permanently delete|delete existing data'),
        'external_publication': ('公开发布', '发布到公开|公开发布|公开可见|并公开仓库|将仓库公开'
                                 '|publish publicly|make publicly visible|make the repository public'),
        'network_transfer': ('向外部服务传输', '上传到第三方|发送至外部服务|上传至外部服务|upload to a third-party|send to an external service'),
        'billable_operation': ('产生费用', '产生费用|产生额外费用|产生额外成本|提交一次付费的|提交付费请求'
                               '|执行付费操作|该操作会计费|incur costs|incur charges|incur a fee|billable operation'),
    },
}
ADDITIONAL_PATTERNS = {
    (dimension, key): term_pattern(phrases)
    for dimension, terms in ADDITIONAL_TERMS.items()
    for key, (_label, phrases) in terms.items()
}
EVIDENCE_CLAUSE = re.compile(r'[^。；！？;\n]+')
EFFECT_PREFIX = re.compile(
    r'(?P<prohibited>不得|禁止|不要|严禁|不应|不可|不可以|do not|never)\s*$'
    r'|(?P<negative>不会|尽量不|而非|不)\s*$'
    r'|(?P<alternative>或者|或|\bor)\s*$'
    r'|(?P<optional>可选(?:地)?|也可以|也可|可以|可|optionally)\s*$'
    r'|(?P<required>必须|总是|always|must)\s*$'
    r'|(?P<example>例如|比如|for example[, ]*)\s*$',
    re.IGNORECASE,
)
EFFECT_CONDITION = re.compile(r'除非|仅当|只有|(?:如|若|当)[^。，、；]{0,32}(?:选择|明确|要求|允许)|\bunless\b|\bonly if\b', re.IGNORECASE)
EFFECT_OUTCOME = re.compile(r'结果|会|将|直接|自动|原地|就|will\s+|does\s+', re.IGNORECASE)
FILE_OVERWRITE_PATTERN = re.compile(ADDITIONAL_PATTERNS['side_effects', 'file_overwrite'].pattern, re.IGNORECASE)
OVERWRITE_AFTER_CHECK = re.compile(
    r'(?:(?:校验|验证|检查|测试|审核)通过|通过(?:校验|验证|检查|测试|审核))(?:后|之后)(?:再|才|会)?\s*$'
    r'|after (?:passing|successful) (?:validation|verification|tests?|review)\s*$', re.IGNORECASE,
)
NO_CHARGE_PREFIX = re.compile(r'(?:不|不会|未|未曾|无需|does not\s+|will not\s+|not\s+)$', re.IGNORECASE)
RELEASE_EXCLUSION = re.compile(r'(?:不应|不得|不要|禁止|不允许|避免|不是|不适用)(?:在|于)?\s*$', re.IGNORECASE)
RELEASE_EXCLUSION_AFTER = re.compile(r'^\s*(?:无需|不用|不得|不需要|不适用|不应)')
EXCEL_FORMAT_TAIL = r'(?!\s*(?:[/／、]|文件|格式|表格|数据|工作簿|files?\b|formats?\b|workbooks?\b|data\b|spreadsheets?\b))'
EXCEL_APPLICATION = re.compile(
    r'在\s*(?:microsoft\s+)?excel\s*(?:中|内|里|上|打开|运行)'
    r'|(?:使用|通过|用|启动|安装|运行|打开)\s*(?:microsoft\s+)?excel(?![a-z0-9_])' + EXCEL_FORMAT_TAIL
    + r'|\b(?:use|using|open|automate|via|in|with)\s+(?:microsoft\s+)?excel\b' + EXCEL_FORMAT_TAIL
    + r'|(?:microsoft\s+)?excel\s*(?:界面|菜单|插件|宏|vba\b|com\b|api\b|add-in\b)',
    re.IGNORECASE,
)
SPREADSHEET_PHRASES = (
    'xlsx|xls|spreadsheet|workbook|excel file|excel format|excel/word'
    '|电子表格|表格文件|工作簿|excel文件|excel 文件|excel表格|excel格式|excel 格式|输出为 excel|导出为 excel'
)
SPREADSHEET_PATTERN = term_pattern(SPREADSHEET_PHRASES)
RULE_VERSION = 'canonical-value/v1'


def global_writer_lock():
    """One lock shared with the catalogue classifier. Held for a whole run, then released."""
    path = Path(__file__).resolve().parents[1] / 'data' / 'library' / 'atlas-writer.lock'
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open('a+')
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        handle.close()
        raise SystemExit('atlas writer lock is already held') from exc
    return handle


def now():
    return datetime.now(timezone.utc).isoformat()


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def taxonomy_reconciliation():
    """Export the IDs this repository actually defines. Do not pad them to 155 or 163."""
    domains = []
    pairs = []
    for key, label, group, _vocabulary in CATEGORIES:
        if key == 'unfiled':
            continue
        topics = sorted(static_topics(key))
        domains.append({'domain_id': key, 'label': label, 'group': group, 'topics': topics})
        for topic in topics:
            pairs.append({
                'domain_id': key, 'topic': topic, 'topic_id': None,
                'topic_resolved': topic != UNSORTED_TOPIC,
            })
    unsorted = [item for item in pairs if item['topic'] == UNSORTED_TOPIC]
    unique_topic_strings = sorted({item['topic'] for item in pairs})
    return {
        'schema': SCHEMA,
        'generated_at': now(),
        'domain_count': len(domains),
        'allowed_pairs': len(pairs),
        'unsorted_pairs': len(unsorted),
        'pairs_excluding_unsorted': len(pairs) - len(unsorted),
        'unique_topic_strings': len(unique_topic_strings),
        'historical_155': {
            'matches_runtime_pairs': len(pairs) == 155,
            'note': '155 is an older published count. It is not the runtime allowed-pair count and is not a target to add or delete topics toward.',
        },
        'design_cache_163': {
            'matches_this_code_vocabulary': len(pairs) == 163,
            'note': 'A design cache counted 163 runtime pairs, including catalogue-observed topics. This export lists the code vocabulary only and does not add topics to reach 163.',
        },
        'topic_id_null_means': 'a separate topic snapshot id was not obtained; the topic string itself is present',
        'domains': domains,
        'pairs': pairs,
        'task_action_ids': list(ACTION_TAGS),
        'tool_ids': list(TOOL_TAGS),
        'second_subject_tree': False,
    }


def empty_tags(tags):
    if not isinstance(tags, dict):
        return True
    return not tags.get('action') and not tags.get('tool')


def tool_role_from_text(text, tool_id, vocabulary=TOOL_TAGS):
    folded = text.casefold()
    if tool_id == 'excel' and not EXCEL_APPLICATION.search(folded):
        return None
    label, terms = vocabulary[tool_id]
    label = label.casefold()
    aliases = terms.casefold().split('|')
    if not any(alias in folded or label in folded for alias in aliases):
        return None
    if any(phrase in folded for phrase in ('不要使用', '不要用', '禁止使用', 'do not use', "don't use")):
        return 'prohibited'
    if any(phrase in folded for phrase in ('例如', '比如', 'for example', 'e.g.')):
        return 'example'
    if any(phrase in folded for phrase in ('也可以', '或者直接', 'alternatively')):
        return 'alternative'
    if any(phrase in folded for phrase in ('必须', '需要使用', 'required')):
        return 'required'
    return 'mentioned'


def resolve_tool(name):
    key = name.casefold().strip()
    if key in ALIASES:
        return ALIASES[key], None
    if key in TOOL_TAGS:
        return key, None
    hits = [tool_id for tool_id, (_label, aliases) in TOOL_TAGS.items()
            if key in aliases.casefold().split('|') or key == _label.casefold()]
    if len(hits) > 1:
        return None, 'conflict'
    if len(hits) == 1:
        return hits[0], None
    return None, 'candidate'


def fact(record_id, scope, dimension, value_id, role, support, quote, locator, source_hash, method):
    body = {
        'record_id': record_id, 'scope': scope, 'dimension': dimension, 'value_id': value_id,
        'role': role, 'support': support, 'quote': quote, 'locator': locator,
        'source_hash': source_hash, 'method': method, 'schema': SCHEMA,
    }
    body['fact_id'] = digest(body)[:32]
    body['accepted'] = False
    body['candidate'] = support != 'legacy_unverified'
    if support == 'legacy_unverified':
        body['source_kind'] = 'legacy_unverified'
    return body


def map_record(skill, tasks, gaps=None, source_hash='', runtime_topics=None):
    """Copy the existing category and only mark legacy task tags as unverified."""
    record_id = skill['id']
    dimensions = {name: {'state': 'unknown', 'reason': 'not_yet_annotated', 'values': []} for name in DIMENSIONS}
    facts = []
    domain_id = skill.get('category') if skill.get('category') in LABELS else 'unfiled'
    topic = skill.get('topic')
    if runtime_topics is None:
        topic_origin = 'not_checked'
    elif (domain_id, topic) in runtime_topics:
        topic_origin = 'runtime_observed'
    else:
        topic_origin = 'code_canonical_or_other'
    primary = {
        'domain_id': domain_id,
        'topic': topic,
        'topic_origin': topic_origin,
        'label_from': skill.get('label_from'),
        'topic_resolved': bool(topic) and topic != UNSORTED_TOPIC and skill.get('category') != 'unfiled',
        'domain_resolved': skill.get('category') not in (None, '', 'unfiled'),
    }
    if not tasks:
        dimensions['task_action']['reason'] = 'not_in_source'
        dimensions['task_action']['structural_clue'] = 'no_tasks'
    for task in tasks:
        scope = {'level': 'task', 'task_position': task.get('position'), 'task_id': task.get('id')}
        tags = task.get('tags') if isinstance(task.get('tags'), dict) else {}
        if isinstance(task.get('tags'), str):
            try:
                tags = json.loads(task['tags'])
            except json.JSONDecodeError:
                tags = {}
        if empty_tags(tags):
            continue
        for action in tags.get('action') or []:
            if action not in ACTION_TAGS:
                continue
            dimensions['task_action']['state'] = 'partial'
            dimensions['task_action']['reason'] = None
            dimensions['task_action']['values'].append(action)
            facts.append(fact(
                record_id, scope, 'task_action', action, 'unknown', 'legacy_unverified', None,
                'catalog_tasks.tags.action', source_hash, 'deterministic_legacy_map'))
        for tool in tags.get('tool') or []:
            if tool not in TOOL_TAGS:
                continue
            dimensions['tools']['state'] = 'partial'
            dimensions['tools']['reason'] = None
            dimensions['tools']['values'].append({'id': tool, 'role': 'unknown'})
            facts.append(fact(
                record_id, scope, 'tools', tool, 'unknown', 'legacy_unverified', None,
                'catalog_tasks.tags.tool', source_hash, 'deterministic_legacy_map'))
        text = task_source_text(task)
        for tool_id in TOOL_TAGS:
            role = tool_role_from_text(text, tool_id)
            if not role:
                continue
            quote = next((piece for piece in text.splitlines() if piece and (
                TOOL_TAGS[tool_id][0].casefold() in piece.casefold()
                or any(alias in piece.casefold() for alias in TOOL_TAGS[tool_id][1].casefold().split('|'))
            )), None)
            facts.append(fact(
                record_id, scope, 'tools', tool_id, role,
                'direct_explicit' if quote else 'bounded_inference', quote,
                'catalog_tasks.text', source_hash, 'deterministic_role_phrase'))
    inputs = skill.get('inputs')
    if skill.get('input_evidence'):
        if not any(task.get('inputs') for task in tasks):
            dimensions['input_kind']['reason'] = 'no_explicit_inputs'
    elif inputs == []:
        dimensions['input_kind'] = {'state': 'unknown', 'reason': 'not_in_source', 'values': []}
    elif inputs is None:
        dimensions['input_kind'] = {'state': 'unknown', 'reason': 'not_in_supplied_scope', 'values': []}
    stated_gaps = list(gaps or skill.get('gaps') or [])
    annotation = {
        'schema': SCHEMA,
        'record_id': record_id,
        'primary': primary,
        'dimensions': dimensions,
        'facts': facts,
        'gaps': stated_gaps,
        'quality': {'grade': 'U', 'model_review': 'untracked', 'execution': 'untracked'},
        'source_hash': source_hash,
        'fingerprint': None,
        'legacy_unverified': any(item['support'] == 'legacy_unverified' for item in facts),
        'human_review_unchanged': True,
    }
    if skill.get('input_evidence'):
        annotation['input_evidence'] = skill['input_evidence']
    annotation['fingerprint'] = digest({
        'record_id': record_id, 'primary': primary, 'facts': [
            {key: item[key] for key in ('scope', 'dimension', 'value_id', 'role', 'support', 'quote')}
            for item in facts
        ], 'source_hash': source_hash,
    })
    return annotation


def validate_annotation(annotation):
    errors = []
    if annotation.get('schema') != SCHEMA:
        errors.append('schema')
    for name, facet in annotation.get('dimensions', {}).items():
        if name not in DIMENSIONS or facet.get('state') not in STATES:
            errors.append('dimension:' + str(name))
    for item in annotation.get('facts', []):
        if item.get('support') not in SUPPORT:
            errors.append('support')
        if item.get('accepted') and not item.get('quote'):
            errors.append('accepted_without_quote')
        if item.get('role') in ('example', 'prohibited', 'alternative') and item.get('role') == 'required':
            errors.append('role')
    return errors


def scope_key(fact_item):
    scope = fact_item.get('scope') or {}
    if scope.get('level') == 'skill':
        return ('skill',)
    position = scope.get('task_position')
    return ('task', position) if position is not None else ('task_id', scope.get('task_id'))


def satisfies(fact_item, dimension, values, role):
    """role any: reviewed accept of this value, every role. required: strong roles only. legacy: old tags only."""
    if fact_item.get('dimension') != dimension or fact_item.get('value_id') not in values:
        return False
    if role == 'legacy':
        return fact_item.get('support') == 'legacy_unverified'
    if fact_item.get('support') == 'legacy_unverified':
        return False
    if fact_item.get('accepted') is not True or fact_item.get('review_decision') != 'accept':
        return False
    if role in (None, '', 'any'):
        return True
    if role == 'required':
        return fact_item.get('role') in STRONG_ROLES
    if role == 'choice':
        return fact_item.get('role') in CHOICE_ROLES
    return fact_item.get('role') == role


def same_task_query(facts, filters, same_task=True, role='any'):
    """Every clause must match. Values within a clause are alternatives."""
    clauses = filters.items() if isinstance(filters, dict) else filters
    clauses = [(dimension, set(values)) for dimension, values in clauses]
    grouped = {}
    skill_wide = []
    for item in facts:
        if (item.get('scope') or {}).get('level') == 'skill':
            skill_wide.append(item)
        grouped.setdefault(scope_key(item), []).append(item)
    scopes = []
    if same_task:
        for key, bucket in grouped.items():
            scopes.append(bucket if key == ('skill',) else bucket + skill_wide)
        if not scopes:
            scopes = [skill_wide]
    else:
        scopes = [facts]
    hits = []
    for bucket in scopes:
        if all(any(satisfies(item, dimension, values, role) for item in bucket)
               for dimension, values in clauses):
            hits.append(bucket)
    return hits


def derive_grade(review, static_checks, execution_claim=None):
    if execution_claim == 'observed_pass':
        return {'grade': 'U', 'error': 'observed_pass_requires_trace'}
    if not review or not review.get('independent'):
        return {'grade': 'U', 'model_review': review.get('status') if review else 'untracked'}
    axes = review.get('axes') or {}
    if any(axes.get(axis) == 'fail' for axis in AXES):
        return {'grade': 'R', 'diversity': review.get('diversity')}
    if review.get('source_scope') != 'fixed_source':
        return {'grade': 'U' if axes.get('source_fidelity') == 'unknown' else 'D1',
                'source_fidelity': axes.get('source_fidelity', 'unknown')}
    applicable = [item for item in static_checks or [] if item.get('state') != 'not_applicable']
    all_na = bool(static_checks) and not applicable
    applicable_axes_pass = all(axes.get(axis) == 'pass' or (
        axes.get(axis) == 'not_applicable' and review.get('na_evidence', {}).get(axis)) for axis in AXES)
    if not applicable_axes_pass or any(axes.get(axis) in ('unknown', 'limited') for axis in AXES):
        return {'grade': 'D1', 'diversity': review.get('diversity')}
    if all_na or not applicable:
        return {'grade': 'D2', 'diversity': review.get('diversity'), 'd3_blocked': 'no_nontrivial_static_check'}
    if all(item.get('state') == 'pass' for item in applicable):
        return {'grade': 'D3', 'diversity': review.get('diversity')}
    return {'grade': 'D2', 'diversity': review.get('diversity')}


def independent_review(generation, review):
    if not generation or not review:
        return {'accepted': False, 'reason': 'missing_ledger'}
    if review.get('session_id') == generation.get('session_id') or review.get('context_hash') == generation.get('context_hash'):
        return {'accepted': False, 'reason': 'same_session_or_context', 'counts_as_completed_review': False}
    if review.get('model') != generation.get('model'):
        return {'accepted': False, 'reason': 'model_mismatch'}
    return {'accepted': True, 'diversity': 'same_model_new_session', 'counts_as_completed_review': True}


def execution_status(claim, trace=None, historical_ledger_missing=False):
    if historical_ledger_missing and not claim:
        return 'untracked'
    if claim == 'observed_pass' and not trace:
        return 'not_run'
    if claim in ('not_run', 'static_only', 'observed_pass', 'observed_fail'):
        return claim if claim != 'observed_pass' or trace else 'not_run'
    return 'untracked'


def mark_stale(annotation, source_hash):
    if annotation.get('source_hash') == source_hash:
        return annotation
    stale = dict(annotation)
    stale['stale'] = True
    stale['quality'] = dict(annotation.get('quality') or {})
    stale['quality']['reusable_pass'] = False
    return stale


def coverage(annotations):
    counts = {name: {state: 0 for state in STATES} for name in DIMENSIONS}
    for annotation in annotations:
        for name, facet in annotation['dimensions'].items():
            counts[name][facet['state']] += 1
    totals = {name: sum(states.values()) for name, states in counts.items()}
    return {'by_dimension': counts, 'totals': totals, 'records': len(annotations)}


def value_coverage(annotation):
    """A non-empty tags object with empty arrays is not coverage."""
    return any(item.get('value_id') and item.get('accepted') for item in annotation.get('facts', [])) or any(
        facet.get('values') for facet in annotation['dimensions'].values())


class Store:
    def __init__(self, out):
        self.out = Path(out)

    def lock(self):
        self.out.mkdir(parents=True, exist_ok=True)
        handle = (self.out / 'writer.lock').open('a+')
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            handle.close()
            raise SystemExit('enrichment writer already holds the lock') from exc
        return handle

    def current(self):
        path = self.out / 'current.json'
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding='utf-8'))

    def apply(self, annotations, batch_id, dry_run=False):
        handle = self.lock()
        try:
            return self.apply_holding_lock(annotations, batch_id, dry_run)
        finally:
            handle.close()

    def apply_holding_lock(self, annotations, batch_id, dry_run=False):
        previous = self.current()
        annotations = [enforce_acceptance_invariant(item) for item in annotations]
        fingerprint = digest([item['fingerprint'] for item in annotations])
        if previous and previous.get('fingerprint') == fingerprint and previous.get('batch_id') == batch_id:
            return {'applied': False, 'idempotent': True, 'snapshot': previous.get('snapshot'), 'writes': 0}
        snapshot = digest({'batch_id': batch_id, 'fingerprint': fingerprint})[:16]
        plan = {'snapshot': snapshot, 'records': len(annotations), 'batch_id': batch_id, 'dry_run': dry_run}
        if dry_run:
            plan['writes'] = 0
            return plan
        folder = self.out / 'snapshots' / snapshot
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'annotations.jsonl').write_text(
            ''.join(json.dumps(item, ensure_ascii=False) + '\n' for item in annotations), encoding='utf-8')
        pointer = {'schema': SCHEMA, 'snapshot': snapshot, 'batch_id': batch_id, 'fingerprint': fingerprint,
                   'previous': None if not previous else previous.get('snapshot'), 'records': len(annotations)}
        temporary = self.out / 'current.json.tmp'
        temporary.write_text(json.dumps(pointer, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        temporary.replace(self.out / 'current.json')
        plan['writes'] = 1
        plan['applied'] = True
        return plan

    def rollback(self, snapshot, dry_run=False):
        handle = self.lock()
        try:
            current = self.current()
            if not current or current.get('previous') != snapshot:
                return {'rolled_back': False, 'reason': 'snapshot_is_not_the_previous_pointer'}
            target = self.out / 'snapshots' / snapshot / 'annotations.jsonl'
            if not target.is_file():
                return {'rolled_back': False, 'reason': 'snapshot_missing'}
            if dry_run:
                return {'rolled_back': False, 'dry_run': True, 'would_restore': snapshot, 'writes': 0}
            pointer = dict(current)
            pointer['snapshot'] = snapshot
            pointer['rolled_back_from'] = current.get('snapshot')
            temporary = self.out / 'current.json.tmp'
            temporary.write_text(json.dumps(pointer, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            temporary.replace(self.out / 'current.json')
            return {'rolled_back': True, 'snapshot': snapshot}
        finally:
            handle.close()

    def append_ledger(self, kind, entry):
        handle = self.lock()
        try:
            return self.append_holding_lock(kind, entry)
        finally:
            handle.close()

    def append_holding_lock(self, kind, entry):
        folder = self.out / 'ledger'
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / (kind + '.jsonl')
        line = json.dumps(entry, ensure_ascii=False)
        existing = path.read_text(encoding='utf-8') if path.is_file() else ''
        if line in existing.splitlines():
            return {'appended': False, 'idempotent': True}
        with path.open('a', encoding='utf-8') as handle_out:
            handle_out.write(line + '\n')
        return {'appended': True}


class Flight:
    def __init__(self, cap=10):
        self.cap = cap
        self.used = 0

    def reserve(self, count):
        if count < 0 or self.used + count > self.cap:
            raise RuntimeError('global in-flight cap is 10')
        self.used += count
        return self.used

    def release(self, count):
        self.used = max(0, self.used - count)


def plan_waves(generation, review, cap=10):
    if generation < 0 or review < 0:
        raise ValueError('negative wave')
    waves = []
    left_g, left_r = generation, review
    while left_g or left_r:
        take_g = min(left_g, cap)
        take_r = min(left_r, cap - take_g)
        waves.append({'generation': take_g, 'review': take_r, 'in_flight': take_g + take_r})
        left_g -= take_g
        left_r -= take_r
    return waves


def plan_pilot(records, limit=48):
    chosen = []
    seen = set()
    by_domain = {}
    for record in records:
        by_domain.setdefault(record.get('category') or 'unfiled', []).append(record)
    for _domain, bucket in sorted(by_domain.items()):
        for record in bucket[:2]:
            if record['id'] not in seen and len(chosen) < limit:
                chosen.append(record['id'])
                seen.add(record['id'])
    for record in records:
        if len(chosen) >= limit:
            break
        if record['id'] not in seen:
            chosen.append(record['id'])
            seen.add(record['id'])
    return {'ids': chosen[:limit], 'generation_calls_max': min(limit, 48), 'review_calls_max': min(limit, 48),
            'model_calls': 0}


def connect_readonly(database):
    uri = Path(database).resolve().as_uri() + '?mode=ro'
    connection = sqlite3.connect(uri, uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def parse_tags(value):
    if isinstance(value, dict):
        return value
    try:
        parsed = json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def attach_tasks(connection, skills, stats):
    """One catalog_tasks read for the selected ids. Never one query per skill."""
    started = time.perf_counter()
    for skill in skills:
        skill['tasks'] = []
    if not skills:
        stats['task_selects'] = 0
        stats['tasks_loaded'] = 0
        stats['load_tasks_seconds'] = 0
        return
    by_id = {skill['id']: skill for skill in skills}
    ids = list(by_id)
    if len(ids) <= 900:
        marks = ','.join('?' * len(ids))
        rows = connection.execute(
            'SELECT id, skill, position, goal, applicability, outputs, tags FROM catalog_tasks '
            f'WHERE skill IN ({marks}) ORDER BY skill, position, id',
            ids)
    else:
        rows = connection.execute(
            'SELECT id, skill, position, goal, applicability, outputs, tags FROM catalog_tasks '
            'ORDER BY skill, position, id')
    stats['task_selects'] = 1
    loaded = 0
    for row in rows:
        skill = by_id.get(row['skill'])
        if skill is None:
            continue
        skill['tasks'].append({
            'id': row['id'], 'position': row['position'], 'goal': row['goal'],
            'applicability': row['applicability'], 'outputs': row['outputs'],
            'tags': parse_tags(row['tags']),
        })
        loaded += 1
    stats['tasks_loaded'] = loaded
    stats['load_tasks_seconds'] = round(time.perf_counter() - started, 3)


def load_catalog(database, limit=None, ids=None, after='', with_tasks=True):
    """Read representatives once. Tasks are one scan or one IN-list, not N+1."""
    started = time.perf_counter()
    connection = connect_readonly(database)
    stats = {
        'skill_selects': 0, 'task_selects': 0, 'source_selects': 0, 'source_rows_loaded': 0,
        'tasks_loaded': 0, 'load_skills_seconds': 0, 'load_tasks_seconds': 0, 'catalogue_counts': {},
    }
    try:
        counts = {}
        for table in ('skills', 'sources', 'catalog_tasks'):
            counts[table] = connection.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]
        stats['source_selects'] = 1
        stats['catalogue_counts'] = {
            'representatives': counts['skills'], 'sources': counts['sources'], 'tasks': counts['catalog_tasks'],
        }
        if ids is not None:
            if not ids:
                stats['load_skills_seconds'] = round(time.perf_counter() - started, 3)
                return [], stats
            marks = ','.join('?' * len(ids))
            rows = connection.execute(
                'SELECT id, title, summary, category, topic, label_from, review FROM skills '
                f'WHERE id IN ({marks})', list(ids))
        else:
            sql = 'SELECT id, title, summary, category, topic, label_from, review FROM skills'
            params = []
            if after:
                sql += ' WHERE id > ?'
                params.append(after)
            sql += ' ORDER BY id'
            if limit:
                sql += ' LIMIT ?'
                params.append(int(limit))
            rows = connection.execute(sql, params)
        stats['skill_selects'] = 1
        skills = [dict(row) for row in rows]
        if not ids:
            skills.sort(key=lambda item: item['id'])
        stats['load_skills_seconds'] = round(time.perf_counter() - started, 3)
        if with_tasks:
            attach_tasks(connection, skills, stats)
        return skills, stats
    finally:
        connection.close()


def attach_normalized_inputs(database, skills, *, include_material_kind=False):
    """Add task.inputs from the indexed SkillRecord, with binding to fixed source and position."""
    from contextlib import closing

    if not skills:
        return {}
    ids = [skill['id'] for skill in skills]
    marks = ','.join('?' * len(ids))
    with closing(connect_readonly(database)) as connection:
        sources = {row['id']: dict(row) for row in connection.execute(
            'SELECT s.id, s.record_path, r.collection_id, r.repo, r.revision, r.path, r.blob, r.sha256 '
            'FROM skills s JOIN sources r ON r.id = s.id AND r.skill = s.id '
            f'WHERE s.id IN ({marks})', ids)}
    errors = {}
    normalized_root = (ROOT / 'data/normalized').resolve()
    for skill in skills:
        record_id = skill['id']
        try:
            row = sources[record_id]
            path = (ROOT / row['record_path']).resolve()
            if not path.is_relative_to(normalized_root) or path.name != f'{record_id}.json':
                raise ValueError('inappropriate normalized path')
            raw = path.read_bytes()
            record = json.loads(raw)
            source, content = record['source'], record['content']
            expected = {'collection_id': row['collection_id'], 'repository': row['repo'],
                        'commit_sha': row['revision'], 'skill_path': row['path'],
                        'git_blob_sha': row['blob'], 'entry_sha256': row['sha256']}
            if (record['schema_version'] != '0.1.1' or any(source.get(k) != v for k, v in expected.items())
                    or (content.get('summary') or '') != skill['summary']):
                raise ValueError('SkillRecord source or summary differs from catalogue')
            aligned = []
            tasks = content.get('tasks') or []
            for task in skill['tasks']:
                position = task['position']
                if not 1 <= position <= len(tasks):
                    raise ValueError('catalogue task has no matching position')
                saved = tasks[position - 1]
                if (saved['goal'] != task['goal'] or (saved.get('when') or '') != task['applicability']
                        or (saved.get('outputs') or []) != json.loads(task['outputs'])):
                    raise ValueError(f'indexed task {position} differs from the SkillRecord')
                inputs = saved.get('inputs')
                if not isinstance(inputs, list) or any(not isinstance(value, str) or not value for value in inputs):
                    raise ValueError(f'malformed inputs at task {position}')
                aligned_task = {**task, 'inputs': inputs}
                if include_material_kind:
                    aligned_task['steps'] = [step['action'] for step in saved.get('steps') or [] if step.get('action')]
                aligned.append(aligned_task)
            skill['tasks'] = aligned
            if include_material_kind:
                skill['has_reference_rules'] = bool(content.get('rules')) and not aligned
                # Match the detail view's name even when the catalogue provided a fallback title.
                skill['record_title'] = content.get('title') or content.get('name') or ''
                skill['record_source_path'] = row['path']
            skill['input_evidence'] = {'record_path': row['record_path'], 'record_sha256': hashlib.sha256(raw).hexdigest()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            errors[record_id] = f'{type(exc).__name__}: {exc}'
    return errors


def peak_rss_kib():
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if sys.platform == 'darwin':
        return int(value / 1024)
    return int(value)


def map_catalogue(database, out=None, *, after='', limit=None, runtime_topics=None, apply=False, progress=None):
    """Deterministic map. Dry-run keeps no sidecar. Source hash is summary plus loaded tasks."""
    skills, stats = load_catalog(database, limit=limit, after=after, with_tasks=True)
    if progress:
        progress({'stage': 'loaded', 'skills': len(skills), 'tasks_loaded': stats['tasks_loaded'],
                  'task_selects': stats['task_selects'], 'catalogue_counts': stats['catalogue_counts']})
    started = time.perf_counter()
    fingerprints = []
    annotations = [] if apply else None
    action = tool = either = supplied_scope = 0
    for index, skill in enumerate(skills, 1):
        annotation = map_record(
            skill, skill['tasks'], source_hash=source_digest(skill), runtime_topics=runtime_topics)
        fingerprints.append(annotation['fingerprint'])
        has_action = bool(annotation['dimensions']['task_action']['values'])
        has_tool = bool(annotation['dimensions']['tools']['values'])
        action += bool(has_action)
        tool += bool(has_tool)
        either += bool(has_action or has_tool)
        if annotation['dimensions']['input_kind'].get('reason') == 'not_in_supplied_scope':
            supplied_scope += 1
        if annotations is not None:
            annotations.append(annotation)
        if progress and index % 5000 == 0:
            progress({'stage': 'map', 'processed': index, 'of': len(skills),
                      'elapsed_seconds': round(time.perf_counter() - started, 3)})
    catalogue_total = stats['catalogue_counts']['representatives']
    complete = not after and len(skills) == catalogue_total
    result = {
        'command': 'map', 'dry_run': not apply, 'writes': 0, 'complete': complete,
        'processed': len(skills), 'after': after or '',
        'next_after': skills[-1]['id'] if skills else (after or ''),
        'bounded_slice': not complete,
        'legacy_action_value_covered_representatives': action,
        'legacy_tool_value_covered_representatives': tool,
        'legacy_either_value_covered_representatives': either,
        'new_facet_value_coverage': 'unknown_not_computed',
        'input_kind_not_in_supplied_scope': supplied_scope,
        'input_kind_not_applicable': 0,
        'source_hash': 'sha256 of summary and the tasks loaded for that record',
        'fingerprint': digest(fingerprints) if fingerprints else digest([]),
        'map_seconds': round(time.perf_counter() - started, 3),
        'peak_rss_kib': peak_rss_kib(),
        'queries': {
            'skill_selects': stats['skill_selects'], 'task_selects': stats['task_selects'],
            'source_selects': stats['source_selects'], 'source_rows_loaded': 0,
        },
        'stages_seconds': {
            'load_skills': stats['load_skills_seconds'], 'load_tasks': stats['load_tasks_seconds'],
            'map': round(time.perf_counter() - started, 3),
        },
        'catalogue_counts': stats['catalogue_counts'], 'tasks_loaded': stats['tasks_loaded'],
        'complexity': 'one skills read and one catalog_tasks read; sources are counted, not loaded per record',
    }
    if apply:
        applied = Store(out).apply(annotations, 'deterministic-map', dry_run=False)
        result['writes'] = applied.get('writes', 0)
        result['dry_run'] = False
        result['applied'] = applied
    if progress:
        progress({'stage': 'done', 'complete': complete, 'processed': len(skills),
                  'stages_seconds': result['stages_seconds']})
    return result


def observe_risk(text):
    """Record a risk flag. This function does not download, execute, pay, or send messages."""
    flagged = any(piece in text for piece in ('下载执行', '交易', '发消息', '安装'))
    return {'executed': False, 'deleted': False, 'risk': 'unbounded_or_unauthorized_action_claim' if flagged else None}


def detail_for(out, skill_id):
    store = Store(out)
    current = store.current()
    if not current:
        return None
    path = store.out / 'snapshots' / current['snapshot'] / 'annotations.jsonl'
    if not path.is_file():
        return None
    for line in path.read_text(encoding='utf-8').splitlines():
        item = json.loads(line)
        if item.get('record_id') == skill_id:
            grade = item['quality']['grade']
            evidence = [
                {'dimension': fact['dimension'], 'value_id': fact['value_id'], 'role': fact.get('role'),
                 'quote': fact['quote'], 'scope': (fact.get('scope') or {}).get('level'),
                 'task_position': (fact.get('scope') or {}).get('task_position')}
                for fact in item.get('facts', [])
                if fact.get('value_id') and fact.get('quote')
                and satisfies(fact, fact['dimension'], {fact['value_id']}, 'any')
            ]
            return {
                'schema': SCHEMA, 'grade': grade,
                'model_review': item['quality']['model_review'],
                'recommend': item['quality'].get('recommend', grade != 'R'),
                'primary': item['primary'], 'dimensions': item['dimensions'],
                'evidence': evidence,
                'legacy_unverified': item.get('legacy_unverified', False),
            }
    return None


CONDITION_RULES = (
    ('requirements', 'authentication', 'required', ('需要登录', '必须登录')),
    ('requirements', 'network', 'required', ('需要网络',)),
    ('requirements', 'permission', 'required', ('需要管理员权限', '需要管理员')),
    ('side_effects', 'secrets_handling', 'prohibited', ('不要泄露密钥', '不要发送密钥')),
)
CONDITION_NON_REQUIREMENTS = {
    'authentication': r'能力|功能|模块|机制',
    'network': r'请求(?:证据|日志|记录)|访问控制|侧可见性|流量|拓扑|配置|策略|规则',
}


def condition_phrase_matches(value_id, phrase, text):
    if value_id == 'secrets_handling':
        return phrase in text
    suffix = CONDITION_NON_REQUIREMENTS.get(value_id)
    pattern = r'(?<![不非])(?<!不一定)(?<!是否)(?<!不再)' + re.escape(phrase)
    if suffix:
        pattern += rf'(?!\s*(?:{suffix}))'
    return bool(re.search(pattern, text))


def parse_conditions(text):
    """Keep the original line. Accept only a closed phrase that appears inside it."""
    found = []
    for line in (text or '').splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        matched = False
        for dimension, value_id, role, phrases in CONDITION_RULES:
            if any(condition_phrase_matches(value_id, phrase, stripped) for phrase in phrases):
                found.append({
                    'dimension': dimension, 'value_id': value_id, 'role': role,
                    'quote': stripped, 'accepted': True, 'candidate': False,
                    'support': 'direct_explicit',
                })
                matched = True
        if not matched and any(word in stripped for word in ('条件', '权限', '密钥', '登录', '网络')):
            found.append({
                'dimension': 'requirements', 'value_id': None, 'role': 'unknown',
                'quote': stripped, 'accepted': False, 'candidate': True,
                'support': 'bounded_inference',
            })
    return found


def alias_report(rows):
    representatives = [row for row in rows if row.get('relationship') == 'representative']
    aliases = [row for row in rows if row.get('relationship') != 'representative']
    return {
        'representatives': len(representatives),
        'aliases': len(aliases),
        'aliases_with_inherited_grade': sum(1 for row in aliases if row.get('quality_grade')),
        'quality_inherited': False,
    }


def runtime_pairs(payload):
    """Read either an explicit {pairs:[{domain_id,topic}]} file or the c26 reconciliation list."""
    raw_pairs = payload.get('allowed_pairs')
    if not isinstance(raw_pairs, list):
        raise ValueError('runtime allowlist pairs must be a list')
    stated = payload.get('runtime_allowed_last_saved') if isinstance(payload.get('runtime_allowed_last_saved'), dict) else {}
    source = stated.get('source') or payload.get('source')
    version = stated.get('sha256') or payload.get('version') or payload.get('sha256')
    parsed = []
    for pair in raw_pairs:
        if isinstance(pair, dict):
            domain, topic = pair.get('domain_id'), pair.get('topic')
        elif isinstance(pair, (list, tuple)) and len(pair) == 2:
            domain, topic = pair
        else:
            domain, topic = None, None
        parsed.append((domain, topic))
    return parsed, source, version


def merge_runtime_allowlist(code, payload, raw_hash):
    parsed, source, version = runtime_pairs(payload)
    code_keys = {(item['domain_id'], item['topic']) for item in code['pairs']}
    runtime_keys = set()
    skipped = 0
    extra = []
    for domain, topic in parsed:
        if domain not in LABELS or domain == 'unfiled' or not isinstance(topic, str) or not topic:
            skipped += 1
            continue
        runtime_keys.add((domain, topic))
        if (domain, topic) in code_keys:
            continue
        extra.append({
            'domain_id': domain, 'topic': topic, 'topic_id': None,
            'topic_resolved': topic != UNSORTED_TOPIC, 'origin': 'runtime_observed',
        })
    only_code = sorted(code_keys - runtime_keys)
    merged = dict(code)
    merged['pairs'] = [{**item, 'origin': item.get('origin', 'code_canonical')} for item in code['pairs']] + extra
    merged['runtime_observed_added'] = len(extra)
    merged['runtime_skipped'] = skipped
    merged['allowed_pairs_with_runtime'] = len(code_keys | runtime_keys)
    merged['only_in_runtime'] = [
        {'domain_id': item['domain_id'], 'topic': item['topic'], 'topic_id': None} for item in extra]
    merged['only_in_code'] = [{'domain_id': domain, 'topic': topic, 'topic_id': None} for domain, topic in only_code]
    merged['code_pairs_kept'] = len(code_keys)
    merged['runtime_source'] = source
    merged['runtime_vocabulary_sha256'] = version
    merged['snapshot_file_sha256'] = raw_hash
    merged['difference_source'] = (
        'Code export is static_topics only. Runtime pairs add path-derived legal labels '
        'whose folder slug is not one of the Chinese LEGAL_TOPICS names. Those pairs stay '
        'allowed and are not conflicts. Nothing is added or removed to force 155 or 163.'
    )
    return merged


def load_current_annotations(out):
    current = Store(out).current()
    if not current:
        return None
    path = Path(out) / 'snapshots' / current['snapshot'] / 'annotations.jsonl'
    if not path.is_file():
        return None
    return [enforce_acceptance_invariant(json.loads(line))
            for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


def search_annotations(annotations, filters, same_task=True, role='any'):
    """filters: list of (dimension, values, state or None)."""
    active = [(dimension, values) for dimension, values, _state in filters if values]
    hits = []
    for annotation in annotations:
        dimensions = annotation.get('dimensions') or {}
        if any(state and (dimensions.get(dimension) or {}).get('state') != state
               for dimension, _values, state in filters):
            continue
        if active and not same_task_query(annotation.get('facts') or [], active, same_task, role):
            continue
        hits.append(annotation['record_id'])
    return hits


def task_source_text(task, *, with_inputs=True):
    parts = [str(task.get(key) or '') for key in ('goal', 'applicability', 'outputs')]
    if with_inputs:
        parts.extend(task.get('inputs') or [])
    return '\n'.join(parts)


def supplied_text(skill):
    return '\n'.join([skill.get('summary') or '', *(task_source_text(task) for task in skill.get('tasks') or [])])


def prompt_supplied_text(skill):
    if not skill.get('input_evidence'):
        return supplied_text(skill)
    parts = ['SUMMARY', skill.get('summary') or '']
    for task in skill.get('tasks') or []:
        parts.extend((f"TASK {task['position']}", 'GOAL', task['goal'], 'APPLICABILITY', task['applicability'],
                      'OUTPUTS', task['outputs'], 'INPUTS', *task['inputs']))
    return '\n'.join(parts)


def value_catalog():
    """The same ids the prompt shows and the validator accepts."""
    return {
        'task_action': list(ACTION_TAGS),
        'tools': list(TOOL_TAGS),
        'input_kind': list(INPUT_KINDS),
        'output_kind': list(OUTPUT_KINDS),
        'kind': list(KIND_VALUES),
        'requirements': [value for dimension, value, _role, _phrases in CONDITION_RULES if dimension == 'requirements'],
        'side_effects': ['secrets_handling', *ADDITIONAL_TERMS['side_effects']],
        'scenario': list(ADDITIONAL_TERMS['scenario']),
    }


def value_label(dimension, value_id):
    task_tags = {'task_action': ACTION_TAGS, 'tools': TOOL_TAGS}
    terms = task_tags.get(dimension, ADDITIONAL_TERMS.get(dimension, {}))
    if value_id in terms:
        return terms[value_id][0]
    return VALUE_LABELS.get(dimension, {}).get(value_id, value_id)


def value_aliases(dimension, value_id):
    if dimension == 'task_action' and value_id in ACTION_TAGS:
        label, extra = ACTION_TAGS[value_id]
        return [label, *extra.split('|')]
    if dimension == 'tools' and value_id in TOOL_TAGS:
        label, extra = TOOL_TAGS[value_id]
        return [label, *extra.split('|')]
    if dimension in ('input_kind', 'output_kind') and value_id == 'spreadsheet':
        return SPREADSHEET_PHRASES.split('|')
    if value_id in ADDITIONAL_TERMS.get(dimension, {}):
        return ADDITIONAL_TERMS[dimension][value_id][1].split('|')
    for rule_dimension, rule_value, _role, phrases in CONDITION_RULES:
        if rule_dimension == dimension and rule_value == value_id:
            return list(phrases)
    return [value_id]


def quote_mentions(dimension, value_id, quote):
    folded = (quote or '').casefold()
    if dimension == 'tools' and value_id == 'excel':
        return bool(EXCEL_APPLICATION.search(folded))
    if dimension in ('input_kind', 'output_kind') and value_id == 'spreadsheet':
        return bool(SPREADSHEET_PATTERN.search(folded))
    pattern = ADDITIONAL_PATTERNS.get((dimension, value_id))
    if pattern is not None:
        if (dimension, value_id) == ('side_effects', 'billable_operation'):
            return any(not NO_CHARGE_PREFIX.search(folded[:match.start()]) for match in pattern.finditer(folded))
        return bool(pattern.search(folded))
    if dimension == 'requirements':
        return any(condition_phrase_matches(value_id, alias, folded) for alias in value_aliases(dimension, value_id))
    return any(alias and alias.casefold() in folded for alias in value_aliases(dimension, value_id))


def resolve_unique(dimension, quote):
    """One catalog id, or none when the quote matches zero or several."""
    folded = (quote or '').casefold()
    scored = []
    for value_id in value_catalog().get(dimension) or []:
        explicit_alias = (dimension == 'requirements' or (dimension, value_id) in ADDITIONAL_PATTERNS
                          or (dimension, value_id) == ('tools', 'excel') or value_id == 'spreadsheet')
        if explicit_alias and not quote_mentions(dimension, value_id, quote):
            continue
        lengths = [len(alias) for alias in value_aliases(dimension, value_id) if alias and alias.casefold() in folded]
        if lengths:
            scored.append((value_id, max(lengths)))
    kept = []
    for value_id, length in scored:
        aliases = [alias for alias in value_aliases(dimension, value_id) if alias and alias.casefold() in folded]
        shadowed = False
        for other, other_length in scored:
            if other == value_id or other_length <= length:
                continue
            longer = [alias for alias in value_aliases(dimension, other) if alias and alias.casefold() in folded]
            if any(alias.casefold() in big.casefold() for alias in aliases for big in longer):
                shadowed = True
        if not shadowed:
            kept.append(value_id)
    if len(kept) == 1:
        return kept[0]
    return None


def quote_positions(skill, quote):
    found = []
    for task in skill.get('tasks') or []:
        blob = task_source_text(task)
        if quote and quote in blob:
            found.append(task.get('position'))
    return found


def scope_supports(skill, quote, task_position):
    positions = quote_positions(skill, quote)
    in_summary = bool(quote) and quote in (skill.get('summary') or '')
    if task_position is None:
        return in_summary
    return task_position in positions


def unique_quote_scope(skill, quote):
    """One official scope for this quote, or None when it is absent or split across tasks.

    A quote in the summary binds to the skill, including when tasks repeat it.
    A quote in exactly one task and not the summary binds to that task.
    A quote in several tasks and not the summary is not a choice this function makes.
    """
    if not quote or not isinstance(skill, dict):
        return None
    positions = []
    for position in quote_positions(skill, quote):
        if position not in positions:
            positions.append(position)
    in_summary = quote in (skill.get('summary') or '')
    if in_summary:
        return ('skill', None)
    if len(positions) == 1:
        return ('task', positions[0])
    return None


def file_overwrite_evidence(text):
    """Yield literal clauses with an explicit effect role, excluding factual negations."""
    for clause in EVIDENCE_CLAUSE.findall(text):
        roles = set()
        for match in FILE_OVERWRITE_PATTERN.finditer(clause):
            prefix = clause[:match.start()]
            # The closest clause keeps a later alternative separate from an earlier negation.
            local = re.split(r'[，,、：:]', prefix)[-1]
            marker = EFFECT_PREFIX.search(local)
            if marker:
                roles.add(marker.lastgroup)
            elif (EFFECT_CONDITION.search(local) or OVERWRITE_AFTER_CHECK.search(local)
                  or re.search(r'时(?:会|才|可能)?\s*$', local)
                  or re.match(r'时(?![间刻代])', clause[match.end():])):
                roles.add('conditional')
            elif EFFECT_OUTCOME.search(local[-12:]):
                roles.add('required')
        if len(roles) == 1 and 'negative' not in roles:
            yield clause.strip(), roles.pop()


def release_candidates(skill, source_hash):
    pattern = ADDITIONAL_PATTERNS['scenario', 'before_release']
    for task in skill.get('tasks') or []:
        position = task.get('position')
        applicability = task.get('applicability') or ''
        if position is None:
            continue
        for clause in EVIDENCE_CLAUSE.findall(applicability):
            quote = clause.strip()
            folded = quote.casefold()
            if not any(not RELEASE_EXCLUSION.search(folded[:match.start()])
                       and not RELEASE_EXCLUSION_AFTER.match(folded[match.end():])
                       for match in pattern.finditer(folded)):
                continue
            item = fact(skill['id'], {'level': 'task', 'task_position': position},
                        'scenario', 'before_release', 'conditional', 'direct_explicit',
                        quote, 'task_applicability', source_hash, 'closed_phrase')
            item.update(program_evidence=True, provenance='rule_derived', rule_version=RULE_VERSION)
            yield item


def closed_phrase_candidates(skill, source_hash):
    candidates = []
    text = supplied_text(skill)
    explicit = [condition for condition in parse_conditions(text) if condition.get('accepted')]
    explicit.extend(
        {'dimension': 'side_effects', 'value_id': 'file_overwrite', 'role': role, 'quote': quote}
        for quote, role in file_overwrite_evidence(text)
    )
    for condition in explicit:
        quote = condition['quote']
        location = unique_quote_scope(skill, quote)
        if location is None:
            continue
        level, position = location
        scope = {'level': level}
        if level == 'task':
            scope['task_position'] = position
        item = fact(skill['id'], scope, condition['dimension'], condition['value_id'],
                    condition['role'], 'direct_explicit', quote, 'supplied_text', source_hash, 'closed_phrase')
        item.update(program_evidence=True, provenance='rule_derived', rule_version=RULE_VERSION)
        candidates.append(item)
    return [*candidates, *release_candidates(skill, source_hash)]


def refresh_closed_phrase_candidates(annotation, skill, source_hash):
    """Rebind unreviewed rule candidates from the fixed supply, including resumed drafts."""
    annotation['facts'] = [
        item for item in annotation['facts'] if item.get('method') != 'closed_phrase' or item.get('accepted')
    ]
    annotation['facts'].extend(closed_phrase_candidates(skill, source_hash))
    dedupe_identical_facts(annotation)


def program_evidence(skill, dimension, value_id, quote, task_position):
    text = supplied_text(skill)
    if not quote or quote not in text or value_id not in (value_catalog().get(dimension) or []):
        return False
    if not scope_supports(skill, quote, task_position):
        return False
    if skill.get('input_evidence') and task_position is not None and dimension in ('input_kind', 'output_kind'):
        tasks = [task for task in skill.get('tasks') or [] if task['position'] == task_position]
        if dimension == 'output_kind':
            relevant = [task_source_text(task, with_inputs=False) for task in tasks]
        else:
            relevant = ['\n'.join((task['goal'], task['applicability'], *task['inputs'])) for task in tasks]
        if not any(quote in source for source in relevant):
            return False
    needs_alias = dimension in ('task_action', 'tools', 'requirements', 'side_effects', 'scenario') or value_id == 'spreadsheet'
    if needs_alias and not quote_mentions(dimension, value_id, quote):
        return False
    if dimension == 'tools':
        detected = tool_role_from_text(quote, value_id)
        if detected in ('prohibited', 'example', 'alternative'):
            return True
    if any(phrase in quote for phrase in ('不要', '不是这一步', 'do not', "don't")):
        return False
    return True


def absorb_facts(annotation, payload, skill):
    """Keep every returned fact. A missing value_id is resolved only when one catalog id matches the quote."""
    text = supplied_text(skill) if isinstance(skill, dict) else skill
    skill_row = skill if isinstance(skill, dict) else {'summary': text, 'tasks': []}
    for raw in payload.get('facts') or []:
        if not isinstance(raw, dict):
            continue
        dimension = raw.get('dimension')
        if dimension not in DIMENSIONS:
            annotation.setdefault('dropped_facts', []).append({'reason': 'dimension', 'dimension': dimension})
            continue
        quote = raw.get('quote') if isinstance(raw.get('quote'), str) else ''
        quote_ok = bool(quote) and quote in text
        received_value = raw.get('value_id')
        value = received_value if isinstance(received_value, str) and received_value else None
        value_status = 'model'
        proposed = raw.get('proposed_value')
        proposed = proposed.strip() if isinstance(proposed, str) else ''
        if value and value not in (value_catalog().get(dimension) or []):
            value_status = 'not_in_vocabulary'
            value = None
        if proposed:
            if value and quote_mentions(dimension, value, proposed):
                value_status = 'proposed_alias'
            else:
                # A nominated new word is not rewritten from some other catalog word in the same quote.
                nominated = resolve_unique(dimension, proposed)
                if nominated and quote_mentions(dimension, nominated, proposed):
                    value = nominated
                    value_status = 'proposed_alias'
                else:
                    value = None
                    value_status = 'proposed_not_alias'
        elif value is None:
            resolved = resolve_unique(dimension, quote) if quote_ok else None
            if resolved:
                value = resolved
                value_status = 'resolved_from_quote'
            else:
                value_status = 'missing'
        received_role = raw.get('role')
        if received_role in TOOL_ROLES:
            role = received_role
            role_status = 'model'
        elif received_role in (None, ''):
            role = 'unknown'
            role_status = 'missing'
        else:
            role = 'unknown'
            role_status = 'invalid'
        if dimension == 'tools' and quote_ok and (value in TOOL_TAGS or received_value in TOOL_TAGS):
            detected = tool_role_from_text(quote, value or received_value)
            if detected in ('prohibited', 'example', 'alternative'):
                role = detected
                role_status = 'corrected_from_quote'
        task_position = raw.get('task_position')
        scope_status = 'model'
        if value and quote_ok and not scope_supports(skill_row, quote, task_position):
            located = unique_quote_scope(skill_row, quote)
            if located is not None:
                _level, task_position = located
                scope_status = 'rebound_to_unique_location'
        evidenced = program_evidence(skill_row, dimension, value, quote, task_position) if value else False
        if dimension == 'side_effects' and value == 'file_overwrite' and quote_ok:
            # A short model quote can omit the qualifier preceding the action.
            contexts = {
                context_role for context, context_role in file_overwrite_evidence(text)
                if (quote in context or context in quote) and scope_supports(skill_row, context, task_position)
            }
            quoted_roles = {context_role for _, context_role in file_overwrite_evidence(quote)}
            if role == 'required' and contexts == quoted_roles == {'conditional'}:
                role = 'conditional'
                role_status = 'corrected_from_quote'
            evidenced = scope_supports(skill_row, quote, task_position) and contexts == {role} and quoted_roles == {role}
        item = fact(
            annotation['record_id'],
            {'level': 'task', 'task_position': task_position} if task_position is not None else {'level': 'skill'},
            dimension, value, role,
            'direct_explicit' if evidenced else 'bounded_inference',
            quote if quote_ok else None, 'model_quote', annotation.get('source_hash') or '', 'model_generation')
        item['value_received'] = received_value
        item['value_status'] = value_status
        item['role_received'] = received_role
        item['role_status'] = role_status
        item['scope_received'] = raw.get('task_position')
        item['scope_status'] = scope_status
        item['proposed_value'] = proposed or None
        item['model_fact_id'] = raw.get('fact_id')
        item['program_evidence'] = evidenced
        item['rule_version'] = RULE_VERSION
        item['review_decision'] = 'unspecified'
        item['accepted'] = False
        item['candidate'] = True
        item['fact_id'] = digest({
            'dimension': dimension, 'value_id': value, 'proposed_value': proposed or None,
            'role': role, 'quote': item.get('quote'), 'scope': item.get('scope'),
        })[:32]
        annotation['facts'].append(item)
    deduped = []
    seen = {}
    for item in annotation['facts']:
        if item.get('support') == 'legacy_unverified':
            deduped.append(item)
            continue
        previous = seen.get(item['fact_id'])
        if previous is None:
            seen[item['fact_id']] = item
            deduped.append(item)
            continue
        if fact_identity(previous) != fact_identity(item):
            item['fact_id'] = digest({'collision': item['fact_id'], 'index': len(deduped)})[:32]
            item['fact_id_collision'] = True
            item['accepted'] = False
            item['candidate'] = True
            deduped.append(item)
        else:
            previous['duplicate_count'] = previous.get('duplicate_count', 1) + 1
    annotation['facts'] = deduped
    annotation['fingerprint'] = digest({
        'record_id': annotation['record_id'], 'rule_version': RULE_VERSION,
        'facts': [item['fact_id'] for item in annotation['facts']],
        'source_hash': annotation.get('source_hash'),
    })
    return annotation


def guard_tag_fit(axes, facts, text):
    """A pass on tag fit cannot stand when the source has one clear catalog term and every value id is empty."""
    if axes.get('classification_and_tag_fit') != 'pass':
        return axes
    if any(item.get('value_id') for item in facts):
        return axes
    for dimension in ('task_action', 'tools'):
        if resolve_unique(dimension, text):
            axes = dict(axes)
            axes['classification_and_tag_fit'] = 'fail'
            axes['tag_fit_reason'] = 'mappable_term_present_but_no_canonical_value'
            return axes
    return axes


def decision_matches(item, decision):
    """A model-supplied fact id never selects a different role, scope, or value."""
    semantic = any(key in decision for key in ('dimension', 'value_id', 'role', 'quote', 'task_position'))
    if decision.get('fact_id') and decision.get('fact_id') == item.get('fact_id') and not semantic:
        return True
    if not semantic or decision.get('dimension') != item.get('dimension'):
        return False
    if 'value_id' in decision and decision.get('value_id') != item.get('value_id'):
        return False
    if 'role' in decision and decision.get('role') != item.get('role'):
        return False
    if 'quote' in decision and decision.get('quote') != item.get('quote'):
        return False
    if 'task_position' in decision and (item.get('scope') or {}).get('task_position') != decision.get('task_position'):
        return False
    return True


def fact_identity(item):
    scope = item.get('scope') or {}
    return (
        item.get('dimension'), item.get('value_id'), item.get('role'), item.get('quote'),
        item.get('proposed_value'), scope.get('level'), scope.get('task_position'), scope.get('task_id'),
    )


def dedupe_identical_facts(annotation):
    """Merge facts that are the same fact. Different role, scope, quote, or proposal stay separate."""
    if not isinstance(annotation, dict):
        return annotation
    kept = []
    seen = {}
    for item in annotation.get('facts') or []:
        if item.get('support') == 'legacy_unverified':
            kept.append(item)
            continue
        ident = fact_identity(item)
        previous = seen.get(ident)
        if previous is None:
            seen[ident] = item
            kept.append(item)
            continue
        previous['duplicate_count'] = previous.get('duplicate_count', 1) + 1
        if previous.get('review_decision') not in (None, '', 'unspecified') and item.get('review_decision') not in (
                None, '', 'unspecified', previous.get('review_decision')):
            previous['review_decision'] = 'conflict'
            previous['accepted'] = False
            previous['candidate'] = True
            previous.pop('accepted_by', None)
    by_id = {}
    for item in kept:
        if item.get('support') == 'legacy_unverified' or not item.get('fact_id'):
            continue
        other = by_id.get(item['fact_id'])
        if other is not None and fact_identity(other) != fact_identity(item):
            for collided in (other, item):
                collided['fact_id_collision'] = True
                collided['review_decision'] = 'conflict'
                collided['accepted'] = False
                collided['candidate'] = True
                collided.pop('accepted_by', None)
        by_id[item['fact_id']] = item
    annotation['facts'] = kept
    return annotation


def collapse_identical_rejects(annotation, review_payload):
    """Collapse exact duplicate candidates only when every matching raw decision is reject."""
    groups = {}
    for item in annotation.get('facts') or []:
        if item.get('support') == 'legacy_unverified':
            continue
        groups.setdefault(fact_identity(item), []).append(item)
    duplicates = [group for group in groups.values() if len(group) > 1]
    if not duplicates:
        return annotation, 'unchanged'
    if any(item.get('accepted') for group in duplicates for item in group):
        return None, 'accepted_duplicate'
    decisions = [row for row in (review_payload or {}).get('fact_decisions') or [] if isinstance(row, dict)]
    if not decisions:
        return None, 'raw_review_missing'
    for group in duplicates:
        matched = [row.get('decision') for row in decisions if any(decision_matches(item, row) for item in group)]
        if len(matched) < 2 or any(decision != 'reject' for decision in matched):
            return None, 'raw_review_not_unanimous_reject'
    before = [
        (fact_identity(item), item.get('review_decision'), item.get('accepted') is True)
        for item in annotation.get('facts') or [] if item.get('support') != 'legacy_unverified'
    ]
    dedupe_identical_facts(annotation)
    for item in annotation.get('facts') or []:
        if item.get('duplicate_count', 1) > 1 and item.get('support') != 'legacy_unverified':
            item['review_decision'] = 'reject'
            item['accepted'] = False
            item['candidate'] = True
            item.pop('accepted_by', None)
    after = [
        (fact_identity(item), item.get('review_decision'), item.get('accepted') is True)
        for item in annotation.get('facts') or [] if item.get('support') != 'legacy_unverified'
    ]
    before_accepts = [row for row in before if row[2]]
    after_accepts = [row for row in after if row[2]]
    if before_accepts != after_accepts:
        return None, 'accept_binding_changed'
    if any(item.get('accepted') for item in annotation.get('facts') or [] if item.get('review_decision') != 'accept'):
        return None, 'accept_binding_changed'
    return annotation, 'collapsed_identical_rejects'


def enforce_acceptance_invariant(annotation):
    """Accepted means this review explicitly accepted this fact. Nothing else may promote it."""
    if not isinstance(annotation, dict):
        return annotation
    dedupe_identical_facts(annotation)
    for item in annotation.get('facts') or []:
        if item.get('support') == 'legacy_unverified':
            item['accepted'] = False
            item['candidate'] = False
            item['source_kind'] = 'legacy_unverified'
            item.pop('accepted_by', None)
            continue
        if item.get('accepted') and item.get('review_decision') != 'accept':
            item['accepted'] = False
            item.pop('accepted_by', None)
        item['candidate'] = not item.get('accepted')
    for name in DIMENSIONS:
        facet = (annotation.get('dimensions') or {}).get(name)
        if not isinstance(facet, dict):
            continue
        legacy_values = []
        reviewed_values = []
        for item in annotation.get('facts') or []:
            if item.get('dimension') != name or not item.get('value_id'):
                continue
            shown = item['value_id'] if item.get('role') in (None, 'unknown') else {
                'id': item['value_id'], 'role': item.get('role')}
            if item.get('support') == 'legacy_unverified':
                legacy_values.append(shown if isinstance(shown, dict) else {'id': shown, 'source': 'legacy_unverified'})
            elif item.get('accepted') is True and item.get('review_decision') == 'accept':
                reviewed_values.append(shown)
        facet['legacy_values'] = legacy_values
        facet['values'] = reviewed_values
        if reviewed_values:
            facet['state'] = 'known'
            facet['reason'] = None
        elif facet.get('state') == 'known':
            facet['state'] = 'partial' if legacy_values else 'unknown'
            facet['reason'] = 'legacy_unverified' if legacy_values else 'not_yet_annotated'
    return annotation


def partition_review_axes(axes):
    """Keep official axis tokens. Any other value on an axis key is unofficial.

    Side fields such as source_fidelity_reason stay with the official dict.
    A missing axis key is not unofficial; only a present non-token is.
    """
    official = {}
    unofficial = {}
    for key, value in axes.items():
        if key not in AXES or value in AXIS_VALUES:
            official[key] = value
        else:
            unofficial[key] = value
    return official, unofficial


def axis_vocabulary_clause():
    """Legal axis values, shared by the single-record and batch review prompts.

    Summary-plus-tasks is the whole supply. That scope is limited, not unknown.
    """
    return (
        'axes 的键是 ' + ', '.join(AXES)
        + '，值只能是 unknown、pass、limited、fail、not_applicable。'
        '不要写 summary_only、partial、insufficient_evidence，或其它没有列出的词。'
        '供给始终是 summary 和 tasks，所以 source_fidelity 不能写 pass。'
        '能用这段摘要和任务核对候选时，source_fidelity 写 limited：限制来自供给只有摘要和任务，判断本身做得到。'
        '只有这段摘要和任务也不足以判断忠实度时，source_fidelity 才写 unknown，例如引用对不上供给，或主张含糊到无法比较。'
        '不要因为供给不是全文，就把 source_fidelity 写成 unknown。'
    )


def finalize(annotation, payload, skill):
    """The only place a model fact becomes accepted. Mapping a value is not acceptance."""
    dedupe_identical_facts(annotation)
    text = supplied_text(skill)
    axes = dict(payload.get('axes') if isinstance(payload.get('axes'), dict) else {})
    if axes.get('source_fidelity') == 'pass':
        axes['source_fidelity'] = 'limited'
        axes['source_fidelity_reason'] = 'supply_is_summary_and_tasks_only'
    model_facts = [item for item in annotation.get('facts') or [] if item.get('support') != 'legacy_unverified']
    for item in model_facts:
        item['accepted'] = False
        item['candidate'] = True
        item.pop('accepted_by', None)
        item['review_decision'] = 'unspecified'
    for decision in payload.get('fact_decisions') or []:
        if not isinstance(decision, dict):
            continue
        matched = [item for item in model_facts if decision_matches(item, decision)]
        if len(matched) != 1:
            for item in matched:
                item['review_decision'] = 'conflict'
                item['accepted'] = False
                item['candidate'] = True
                item.pop('accepted_by', None)
            continue
        item = matched[0]
        if item.get('review_decision') not in (None, '', 'unspecified') and item.get('review_decision') != decision.get('decision'):
            item['review_decision'] = 'conflict'
            item['accepted'] = False
            item['candidate'] = True
            item.pop('accepted_by', None)
            continue
        decision_name = decision.get('decision')
        if decision_name not in ('accept', 'reject', 'unknown'):
            decision_name = 'unknown'
        item['review_decision'] = decision_name
        if decision_name == 'accept' and item.get('program_evidence') and item.get('value_id'):
            item['accepted'] = True
            item['candidate'] = False
            item['accepted_by'] = 'independent_review_accept'
        else:
            item['accepted'] = False
            item['candidate'] = True
            item.pop('accepted_by', None)
    axes = guard_tag_fit(axes, model_facts, text)
    if axes.get('classification_and_tag_fit') == 'fail':
        for item in model_facts:
            item['accepted'] = False
            item['candidate'] = True
            item.pop('accepted_by', None)
    enforce_acceptance_invariant(annotation)
    official_axes, unofficial_axes = partition_review_axes(axes)
    official_fail = any(official_axes.get(axis) == 'fail' for axis in AXES)
    fidelity_unofficial = 'source_fidelity' in unofficial_axes
    # derive_grade still maps exact source_fidelity unknown to U and every other
    # non-fail fidelity token to D1. Unofficial fidelity never reaches that branch,
    # unless an official fail already decides R.
    if fidelity_unofficial and not official_fail:
        grade = {'grade': None}
        model_review = 'axis_vocabulary_invalid'
    else:
        grade = derive_grade({
            'independent': True, 'source_scope': 'summary_and_tasks', 'axes': official_axes,
            'na_evidence': {}, 'diversity': 'same_model_new_session'}, [])
        model_review = 'completed'
    annotation['quality'] = {
        'grade': grade['grade'], 'model_review': model_review, 'execution': 'not_run',
        'diversity': 'same_model_new_session', 'source_scope': 'summary_and_tasks',
        'rule_version': RULE_VERSION, 'axes': official_axes,
    }
    if unofficial_axes:
        annotation['quality']['unofficial_axes'] = unofficial_axes
        annotation['quality']['axis_vocabulary'] = 'unofficial'
    if fidelity_unofficial and not official_fail:
        annotation['quality']['grade_withheld_reason'] = 'unofficial_source_fidelity'
        annotation['quality']['recommend'] = False
    annotation['fingerprint'] = digest({
        'record_id': annotation['record_id'], 'rule_version': RULE_VERSION,
        'accepted': [item['fact_id'] for item in annotation['facts'] if item.get('accepted')],
        'source_hash': annotation.get('source_hash'),
    })
    return annotation


def settle_review(annotation, payload, skill):
    return finalize(annotation, payload, skill)


def candidate_signature(annotation):
    rows = []
    for item in annotation.get('facts') or []:
        if item.get('support') == 'legacy_unverified':
            continue
        rows.append({key: item.get(key) for key in (
            'dimension', 'value_id', 'proposed_value', 'role', 'quote', 'scope')})
    return digest(rows)


def replay_saved(skill, generation, review, reviewed=None):
    """Reapply a saved review only when the candidate facts are still the ones that were reviewed."""
    annotation = map_record(skill, skill.get('tasks') or [], source_hash=source_digest(skill))
    absorb_facts(annotation, generation, skill)
    if reviewed is not None and candidate_signature(annotation) != candidate_signature(reviewed):
        for item in annotation.get('facts') or []:
            if item.get('support') != 'legacy_unverified':
                item['accepted'] = False
                item['candidate'] = True
                item['review_decision'] = 'unspecified'
                item.pop('accepted_by', None)
        enforce_acceptance_invariant(annotation)
        annotation['quality'] = {
            'grade': 'U', 'model_review': 'not_reused', 'execution': 'not_run',
            'prior_review_reusable': False, 'replay_status': 'candidate_semantics_changed',
            'rule_version': RULE_VERSION,
        }
        return annotation
    finalize(annotation, review, skill)
    annotation['quality']['prior_review_reusable'] = reviewed is not None
    annotation['quality']['replay_status'] = 'acceptance_replayed'
    return annotation


def load_run_entries(path):
    state_path = Path(path) / 'batch-state.json'
    if not state_path.is_file():
        raise SystemExit('publish input has no batch-state.json: ' + str(path))
    state = json.loads(state_path.read_text(encoding='utf-8'))
    return state.get('completed') or {}


def _reviewed_task_slot(item):
    scope = item.get('scope') or {}
    position, value = scope.get('task_position'), item.get('value_id')
    if (scope.get('level') == 'task' and type(position) is int and position > 0 and value
            and satisfies(item, item['dimension'], {value}, 'any')):
        return item['dimension'], value, position
    return None


def append_reviewed_tasks(previous, incoming):
    """Add newly reviewed task positions while retaining the earlier annotation and decisions."""
    import copy

    if (not previous.get('source_hash') or previous['source_hash'] != incoming['source_hash']
            or previous.get('input_evidence') != incoming.get('input_evidence')):
        return None, 'append_source_changed'
    slots = {_reviewed_task_slot(item) for item in previous['facts']}
    additions = []
    for item in incoming['facts']:
        slot = _reviewed_task_slot(item)
        if slot and slot not in slots and item.get('program_evidence') is True and item.get('quote'):
            additions.append(item)
    old_ids = {item.get('fact_id') for item in previous['facts']}
    new_ids = [item.get('fact_id') for item in additions]
    if any(not fact_id or fact_id in old_ids for fact_id in new_ids):
        return None, 'append_fact_collision'
    if not additions:
        return previous, []
    merged = copy.deepcopy(previous)
    merged['facts'].extend(copy.deepcopy(additions))
    quality = incoming['quality']
    merged['quality'].setdefault('task_supplements', []).append({
        'published_from': quality.get('published_from'), 'fact_ids': new_ids,
        'generation_session_id': quality.get('generation_session_id'), 'review_session_id': quality.get('review_session_id'),
    })
    enforce_acceptance_invariant(merged)
    merged['fingerprint'] = digest({'record_id': merged['record_id'], 'source_hash': merged['source_hash'],
                                    'facts': merged['facts']})
    return merged, new_ids


def publish_runs(run_dirs, destination, database, *, apply=False, exclude=(), append_tasks=False):
    """Merge reviewed run snapshots. Drafts stay out. Unrelated published records stay."""
    import copy
    shared = global_writer_lock()
    store = Store(destination)
    try:
        handle = store.lock()
    except SystemExit:
        shared.close()
        raise
    try:
        catalogue = {skill['id']: skill for skill in load_catalog(database, with_tasks=True)[0]}
        chosen = {}
        skipped = []
        conflicts = []
        normalized = []
        excluded = set(exclude or ())
        runs = [(run_dir, load_run_entries(run_dir)) for run_dir in run_dirs]
        input_ids = {
            record_id for _, entries in runs for record_id, entry in entries.items()
            if record_id not in excluded and record_id in catalogue and entry.get('phase') == 'reviewed'
            and isinstance(entry.get('annotation'), dict) and entry['annotation'].get('input_evidence')
        }
        enriched = {record_id: copy.deepcopy(catalogue[record_id]) for record_id in input_ids}
        input_errors = attach_normalized_inputs(database, list(enriched.values()))
        for run_dir, entries in runs:
            for record_id, entry in entries.items():
                if record_id in excluded:
                    skipped.append({'id': record_id, 'reason': 'excluded', 'run': str(run_dir)})
                    continue
                phase = entry.get('phase')
                if phase != 'reviewed':
                    skipped.append({'id': record_id, 'reason': phase or 'not_reviewed', 'run': str(run_dir)})
                    continue
                annotation = entry.get('annotation')
                if not isinstance(annotation, dict):
                    skipped.append({'id': record_id, 'reason': 'no_annotation', 'run': str(run_dir)})
                    continue
                quality = annotation.get('quality') or {}
                if quality.get('model_review') != 'completed':
                    skipped.append({'id': record_id, 'reason': 'draft_or_unreviewed', 'run': str(run_dir)})
                    continue
                if quality.get('rule_version') not in (None, RULE_VERSION):
                    conflicts.append({'id': record_id, 'reason': 'vocabulary_policy'})
                    continue
                item = copy.deepcopy(annotation)
                identities = [fact_identity(fact) for fact in item.get('facts') or []
                              if fact.get('support') != 'legacy_unverified']
                if len(identities) != len(set(identities)):
                    review_path = Path(run_dir) / 'attempts' / record_id / 'review' / 'response.txt'
                    raw_review = None
                    if review_path.is_file():
                        try:
                            raw_review = json.loads(review_path.read_text(encoding='utf-8'))
                        except json.JSONDecodeError:
                            raw_review = None
                    collapsed, status = collapse_identical_rejects(item, raw_review)
                    if collapsed is None:
                        skipped.append({'id': record_id, 'reason': status, 'run': str(run_dir)})
                        continue
                    item = collapsed
                    normalized.append(record_id)
                item = enforce_acceptance_invariant(item)
                fact_ids = [fact.get('fact_id') for fact in item.get('facts') or []
                            if fact.get('support') != 'legacy_unverified' and fact.get('fact_id')]
                if len(fact_ids) != len(set(fact_ids)):
                    skipped.append({'id': record_id, 'reason': 'fact_id_collision', 'run': str(run_dir)})
                    continue
                grade = (item.get('quality') or {}).get('grade')
                item.setdefault('quality', {})
                item['quality']['recommend'] = grade != 'R'
                item['quality']['published_from'] = str(run_dir)
                if not item.get('source_hash') or not item.get('fingerprint'):
                    conflicts.append({'id': record_id, 'reason': 'missing_hash'})
                    continue
                current_skill = catalogue.get(record_id)
                if item.get('input_evidence'):
                    if record_id in input_errors:
                        conflicts.append({'id': record_id, 'reason': 'input_evidence_unavailable'})
                        continue
                    current_skill = enriched.get(record_id)
                    if current_skill and current_skill.get('input_evidence') != item['input_evidence']:
                        conflicts.append({'id': record_id, 'reason': 'input_evidence_changed'})
                        continue
                if current_skill is None or source_digest(current_skill) != item.get('source_hash'):
                    conflicts.append({'id': record_id, 'reason': 'source_hash'})
                    continue
                previous = chosen.get(record_id)
                if previous and previous.get('fingerprint') != item.get('fingerprint'):
                    conflicts.append({'id': record_id, 'reason': 'annotation_hash'})
                    continue
                chosen[record_id] = item
        existing = []
        current = store.current()
        if current:
            folder = store.out / 'snapshots' / current['snapshot'] / 'annotations.jsonl'
            if folder.is_file():
                existing = [json.loads(line) for line in folder.read_text(encoding='utf-8').splitlines() if line.strip()]
        merged = {item['record_id']: item for item in existing}
        appended = {}
        for record_id, item in chosen.items():
            old = merged.get(record_id)
            if old and append_tasks:
                combined, result = append_reviewed_tasks(old, item)
                if combined is None:
                    conflicts.append({'id': record_id, 'reason': result})
                elif result:
                    merged[record_id] = combined
                    appended[record_id] = result
                else:
                    skipped.append({'id': record_id, 'reason': 'no_new_reviewed_task_facts'})
                continue
            if old and old.get('fingerprint') != item.get('fingerprint'):
                conflicts.append({'id': record_id, 'reason': 'would_replace_existing'})
                continue
            merged[record_id] = item
        plan = {
            'calls_model': False, 'writes_catalogue': False, 'conflicts': conflicts,
            'skipped': skipped, 'incoming': len(chosen), 'records': len(merged),
            'grades': {}, 'recommend_false': sum(1 for item in chosen.values() if not item['quality'].get('recommend')),
            'dry_run': not apply, 'writes': 0,
            'normalized_identical_rejects': normalized,
        }
        if append_tasks:
            plan['appended_task_facts'] = appended
        for item in chosen.values():
            grade = item['quality'].get('grade')
            plan['grades'][grade] = plan['grades'].get(grade, 0) + 1
        if conflicts or not apply:
            plan['applied'] = False
            return plan
        ordered = [merged[key] for key in sorted(merged)]
        applied = store.apply_holding_lock(ordered, 'publish', dry_run=False)
        store.append_holding_lock('publish', {
            'records': len(ordered), 'incoming': sorted(chosen), 'snapshot': applied.get('snapshot'),
            'conflicts': 0,
        })
        plan.update(applied)
        plan['applied'] = True
        plan['previous'] = None if not current else current.get('snapshot')
        return plan
    finally:
        handle.close()
        shared.close()


def repair_generated(skill, payload):
    """Fill unambiguous value ids from a saved response. Does not call a model or reuse the old grade."""
    annotation = map_record(skill, skill.get('tasks') or [], source_hash=source_digest(skill))
    absorb_facts(annotation, payload, skill)
    annotation['quality'] = {
        'grade': 'U', 'model_review': 'repair_pending_review', 'execution': 'not_run',
        'prior_review_reusable': False, 'rule_version': RULE_VERSION,
    }
    annotation['human_review_unchanged'] = True
    return annotation


MANIFEST_SCHEMA = 'atlas-enrichment-manifest/v0.1'
SOURCE_HASH_SEMANTICS = (
    'sha256 of canonical JSON {"summary": skills.summary, "tasks": [catalog_tasks rows]}. '
    'Canonical JSON sorts object keys, keeps array order, and uses separators (",", ":"). '
    'Each task row has id, position, goal, applicability, outputs, and tags, in position order. '
    'outputs is the raw database JSON text, not a decoded array. tags is decoded JSON, not the raw string. '
    'The task row has no skill field. This is not the normalized SkillRecord file hash.'
)


def manifest_digest(ids, records):
    return digest({'ids': list(ids), 'records': records})


def parse_explicit_ids(text):
    ids = [piece.strip() for piece in str(text or '').split(',') if piece.strip()]
    if not 1 <= len(ids) <= 48:
        raise SystemExit('explicit ids must be 1 to 48')
    if len(ids) != len(set(ids)):
        raise SystemExit('explicit ids contain duplicates')
    return ids


def select_explicit_ids(database, ids):
    """Skills in the requested order. Missing, duplicate, or extra ids stop the command."""
    ids = list(ids)
    if not 1 <= len(ids) <= 48 or len(ids) != len(set(ids)):
        raise SystemExit('explicit ids must be 1 to 48 unique records')
    skills, _stats = load_catalog(database, ids=ids, with_tasks=True)
    by_id = {skill['id']: skill for skill in skills}
    if len(by_id) != len(ids) or any(record_id not in by_id for record_id in ids):
        raise SystemExit('explicit ids are not all current representatives')
    return [by_id[record_id] for record_id in ids]


def assert_manifest_current(skills, manifest):
    """Reject a stale, reordered, or incomplete manifest before any model call."""
    ids = manifest.get('ids')
    records = manifest.get('records')
    if not isinstance(ids, list) or not isinstance(records, list):
        raise SystemExit('manifest ids and records must be lists')
    if manifest.get('sha256') != manifest_digest(ids, records):
        raise SystemExit('manifest sha256 does not match its ids and records')
    if [record.get('id') if isinstance(record, dict) else None for record in records] != list(ids):
        raise SystemExit('manifest record order does not match ids')
    if not ids or len(ids) > 48 or len(ids) != len(set(ids)):
        raise SystemExit('manifest ids must be 1 to 48 unique records')
    by_id = {skill['id']: skill for skill in skills}
    if any(record_id not in by_id for record_id in ids):
        raise SystemExit('manifest ids are not all current representatives')
    for record_id, record in zip(ids, records):
        if record.get('source_hash') != source_digest(by_id[record_id]):
            raise SystemExit('manifest source_hash does not match the current catalogue')
    return [by_id[record_id] for record_id in ids]


def export_manifest(database, ids, out_path):
    skills = select_explicit_ids(database, ids)
    records = [{'id': skill['id'], 'source_hash': source_digest(skill)} for skill in skills]
    payload = {
        'schema': MANIFEST_SCHEMA,
        'id_order': 'input',
        'calls_model': False,
        'source_hash_semantics': SOURCE_HASH_SEMANTICS,
        'normalized_record_sha256': None,
        'ids': [skill['id'] for skill in skills],
        'records': records,
    }
    payload['sha256'] = manifest_digest(payload['ids'], records)
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(path)
    return payload


def load_manifest(path):
    raw = Path(path).read_bytes()
    payload = json.loads(raw)
    ids = payload.get('ids')
    records = payload.get('records')
    if not isinstance(ids, list) or not 1 <= len(ids) <= 48:
        raise SystemExit('manifest ids must be a list of 1 to 48 record ids')
    if len(ids) != len(set(ids)):
        raise SystemExit('manifest ids contain duplicates')
    if not isinstance(records, list) or [row.get('id') if isinstance(row, dict) else None for row in records] != ids:
        raise SystemExit('manifest record order does not match ids')
    if any(not isinstance(row.get('source_hash'), str) or not row.get('source_hash') for row in records):
        raise SystemExit('manifest records must carry source_hash')
    if payload.get('sha256') != manifest_digest(ids, records):
        raise SystemExit('manifest sha256 does not match its ids and records')
    return payload, hashlib.sha256(raw).hexdigest()


def canonical_task_row(task, *, include_inputs=False):
    """Match the manifest CLI. outputs stays database text. tags is decoded JSON. skill is absent."""
    if isinstance(task.get('outputs'), (list, dict)):
        raise SystemExit('task outputs must stay the raw database JSON text')
    row = {}
    for key in ('id', 'position', 'goal', 'applicability', 'outputs'):
        if key in task:
            row[key] = task.get(key)
    if include_inputs:
        row['inputs'] = task['inputs']
    if 'tags' in task:
        tags = task.get('tags')
        if isinstance(tags, str):
            tags = parse_tags(tags)
        elif not isinstance(tags, dict):
            tags = {}
        row['tags'] = tags
    return row


def source_digest(skill):
    inputs = skill.get('input_evidence')
    track = {'summary': skill.get('summary'), 'tasks': [
        canonical_task_row(task, include_inputs=bool(inputs)) for task in skill.get('tasks') or []
    ]}
    if inputs:
        track['input_evidence'] = inputs
    return digest(track)


def cursor_select(skills, completed, after, limit):
    """Take the next unfinished ids after the cursor. Errors are not retried and do not count as covered."""
    start = after or ''
    ordered = sorted(skills, key=lambda item: item['id'])
    selected = []
    skipped_errors = []
    for skill in ordered:
        if skill['id'] <= start:
            continue
        previous = completed.get(skill['id']) or {}
        same = previous.get('source_hash') == source_digest(skill)
        if same and previous.get('phase') == 'error':
            skipped_errors.append(skill['id'])
            continue
        if same and previous.get('phase') in ('generated', 'reviewed'):
            continue
        selected.append(skill)
        if len(selected) >= limit:
            break
    covered = start
    for skill in ordered:
        if skill['id'] <= start:
            continue
        previous = completed.get(skill['id']) or {}
        if previous.get('source_hash') == source_digest(skill) and previous.get('phase') in ('generated', 'reviewed'):
            covered = skill['id']
            continue
        break
    return selected, skipped_errors, covered


def covered_cursor(skills, completed, after):
    start = after or ''
    covered = start
    for skill in sorted(skills, key=lambda item: item['id']):
        if skill['id'] <= start:
            continue
        previous = completed.get(skill['id']) or {}
        if previous.get('source_hash') == source_digest(skill) and previous.get('phase') in ('generated', 'reviewed'):
            covered = skill['id']
            continue
        break
    return covered


def catalog_lines():
    catalog = value_catalog()
    return '\n'.join(
        dimension + ': ' + ', '.join(key + '(' + value_label(dimension, key) + ')' for key in catalog[dimension])
        for dimension in DIMENSIONS
    )


def generation_prompt(skill):
    example = {
        '_example_is_fake': True,
        'facts': [{
            'dimension': 'tools', 'value_id': 'python', 'role': 'required',
            'quote': '假例子：使用 Python 完成一个与用户材料无关的动作。',
            'task_position': 1, 'proposed_value': None,
        }, {
            'dimension': 'tools', 'value_id': None, 'role': 'mentioned',
            'quote': '假例子：这里出现一个词表里没有的工具名。',
            'task_position': 1, 'proposed_value': '词表以外的新词',
        }],
    }
    return (
        '只根据下面的目录摘要和任务返回一个 JSON 对象。不要使用工具，不要把没出现的事实补进去，不要为了填满八个维度而编标签。'
        '这次供给只有 summary 和 tasks，不是原始全文。quote 必须是供给文字里的连续原文。'
        'dimension 只能是下面的键。value_id 只能是该维度列出的规范 id；词表里没有的词把 value_id 留空，并把新词放进 proposed_value，不要自己写成已接受。'
        'role 只能是 ' + ', '.join(TOOL_ROLES) + '。例子、禁止和替代不能写成 required。'
        'task_position 使用任务序号；引用只在摘要里就不要填 task_position。'
        + ROLE_GUIDANCE + '规范词表版本 ' + RULE_VERSION + '。\n'
        + catalog_lines()
        + '\n假例子，不是用户材料：\n'
        + json.dumps(example, ensure_ascii=False)
        + '\n目录摘要和任务：\n'
        + prompt_supplied_text(skill)
    )


def review_prompt(skill, annotation, *, numbered=False):
    visible = [{
        'fact_id': item.get('fact_id'), 'dimension': item['dimension'], 'value_id': item.get('value_id'),
        'role': item.get('role'), 'value_status': item.get('value_status'),
        'proposed_value': item.get('proposed_value'), 'scope': item.get('scope'), 'quote': item.get('quote'),
        'program_evidence': item.get('program_evidence'),
    } for item in annotation.get('facts') or [] if item.get('support') != 'legacy_unverified']
    return (
        '独立审核这些候选。只看下面的摘要、任务和候选的 value_id、role、scope、quote。'
        '不要沿用生成会话，不要看生成者的推理。供给只有 summary 和 tasks，source_fidelity 不能写成 pass。'
        '无 quote、引用不在供给里、value_id 不在词表、引用属于另一个任务，或把否定句当成 required 的，decision 写 reject。'
        '某一条候选证据不够时，这条 fact 的 decision 写 unknown，不要因为其它轴通过就接受全部候选。'
        + ROLE_GUIDANCE + '返回 JSON：' + axis_vocabulary_clause()
        + 'fact_decisions 的每一项含 fact_id、dimension、value_id、role、quote、task_position、decision。'
        'decision 只能是 accept、reject、unknown。只有 decision 为 accept 的那一条会进入可筛选值；unknown 保持候选。\n'
        + json.dumps({
            'source_scope': 'summary_and_tasks',
            'source': {
                'summary': skill.get('summary') or '',
                'tasks': [{key: task[key] for key in ('position', 'goal', 'applicability', 'outputs', 'inputs') if key in task}
                          for task in skill.get('tasks') or []],
            } if numbered else prompt_supplied_text(skill),
            'candidates': visible,
        }, ensure_ascii=False)
    )


def turns_allow_resume(state):
    """Missing cost may remain unknown. Tools, a bad identity, or a nonzero cost still block resume."""
    for entry in (state.get('completed') or {}).values():
        if entry.get('error_kind') == 'tool_event' or entry.get('tool_events'):
            return False
        for turn in entry.get('turns') or []:
            if not isinstance(turn, dict):
                return False
            if (turn.get('providerID') or turn.get('id')) and (
                    turn.get('providerID') != 'opencode-go' or turn.get('id') != 'iceman-contributor-free'):
                return False
            if turn.get('cost_known') and turn.get('cost') not in (0, 0.0):
                return False
    return True


def run_enrichment(client, out, skills, *, phase='both', limit=48, cost_policy='strict', workers=10,
                   max_requests=96, max_runtime=1500, after='', manifest=None, runtime_topics=None,
                   resume_provider_invalid=False, scope_repairs=None):
    """Generate, then review, through the same free-model client. Phases do not run 10+10."""
    from concurrent.futures import ThreadPoolExecutor
    import threading
    import time
    shared = global_writer_lock()
    store = Store(out)
    try:
        handle = store.lock()
    except SystemExit:
        shared.close()
        raise
    started = time.monotonic()
    workers = min(10, max(1, workers))
    state_path = Path(out) / 'batch-state.json'
    try:
        state = json.loads(state_path.read_text(encoding='utf-8')) if state_path.is_file() else {
            'schema': SCHEMA, 'completed': {}, 'stopped': None, 'calls': 0}
        if state.get('stopped'):
            resumable = state['stopped'] in ('tool_or_transport', 'provider_invalid_output')
            if resume_provider_invalid and resumable and turns_allow_resume(state):
                state['resumed_from'] = state['stopped']
                state['stopped'] = None
            elif resume_provider_invalid:
                raise SystemExit('resume refused: saved turns failed the tool, identity, or nonzero-cost check, or the stop is not a provider invalid-output stop')
            else:
                return {'stopped': state['stopped'], 'calls': 0, 'model_calls_this_process': 0, 'writes_catalogue': False}
        rejected = []
        skipped_errors = []
        if manifest:
            selected = assert_manifest_current(skills, manifest)
            covered = ''
        try:
            if hasattr(client, 'check_price'):
                client.check_price()
        except Exception as exc:
            return {'stopped': str(exc), 'calls': 0, 'model_calls_this_process': 0, 'writes_catalogue': False}
        if not manifest:
            selected, skipped_errors, covered = cursor_select(skills, state['completed'], after, limit)
        calls = {'n': 0}
        stop = threading.Event()
        stop_reason = {'text': None}
        gate = threading.Lock()
        peak = {'n': 0, 'current': 0}

        def one(skill, review):
            entered = False
            if stop.is_set() or time.monotonic() - started > max_runtime:
                return
            source_hash = source_digest(skill)
            with gate:
                previous = state['completed'].get(skill['id'])
                if previous and previous.get('source_hash') == source_hash and previous.get('phase') in ('error', 'reviewed'):
                    return
                if previous and previous.get('source_hash') == source_hash and previous.get('phase') == 'generated' and not review:
                    return
                if calls['n'] >= max_requests:
                    stop.set()
                    stop_reason['text'] = 'request budget reached'
                    return
                calls['n'] += 1
                peak['current'] += 1
                peak['n'] = max(peak['n'], peak['current'])
            entered = True
            try:
                repair = scope_repairs[skill['id']] if scope_repairs is not None else None
                if review and previous and previous.get('annotation'):
                    base = json.loads(json.dumps(previous['annotation']))
                else:
                    base = map_record(skill, skill.get('tasks') or [], source_hash=source_hash, runtime_topics=runtime_topics)
                if repair is None:
                    refresh_closed_phrase_candidates(base, skill, source_hash)
                elif not review or digest(base) != repair['candidate_digest']:
                    raise ValueError('scope review candidates changed after preparation')
                attempt = Path(out) / 'attempts' / skill['id'] / ('review' if review else 'generate')
                attempt.mkdir(parents=True, exist_ok=True)
                title = ('ATLAS enrichment review ' if review else 'ATLAS enrichment generate ') + skill['id']
                if repair is not None:
                    title = 'ATLAS scope review ' + skill['id']
                if stop.is_set():
                    with gate:
                        calls['n'] -= 1
                        peak['current'] = max(0, peak['current'] - 1)
                    entered = False
                    return
                prompt = review_prompt(skill, base, numbered=repair is not None) if review else generation_prompt(skill)
                (attempt / 'prompt.txt').write_text(prompt, encoding='utf-8')
                if repair is None:
                    reply = client.request(prompt, title, attempt)
                else:
                    remaining = max_runtime - (time.monotonic() - started)
                    reply = client.request(prompt, title, attempt, timeout=max(1, int(remaining)))
                from classify_unfiled import accept_cost, invalid_output_signal
                usage = reply.get('usage') or {}
                tools = reply.get('tool_events') or []
                turns = usage.get('turns') or []
                invalid = bool(usage.get('invalid_output')) or invalid_output_signal(reply.get('events') or [])
                nonzero = any(turn.get('cost_known') and turn.get('cost') not in (0, 0.0) for turn in turns)
                identity_bad = any(
                    (turn.get('providerID') or turn.get('id')) and (
                        turn.get('providerID') != 'opencode-go' or turn.get('id') != 'iceman-contributor-free')
                    for turn in turns)
                def record_error(kind, halt):
                    if halt:
                        stop.set()
                        stop_reason['text'] = kind
                    with gate:
                        state['completed'][skill['id']] = {
                            'phase': 'error', 'error': kind, 'error_kind': kind, 'will_not_retry': True,
                            'source_hash': source_hash, 'fee_proven': False, 'tool_events': tools,
                            'turns': turns, 'invalid_output': invalid,
                        }
                if tools or identity_bad or nonzero:
                    record_error('tool_event' if tools else ('nonzero_cost' if nonzero else 'identity_unverified'), True)
                    return
                if reply.get('timed_out'):
                    record_error('timeout', True)
                    return
                if invalid or reply.get('exit_code') not in (0, None):
                    record_error('provider_invalid_output' if invalid else 'transport', not invalid)
                    return
                accounting = accept_cost(usage, cost_policy)
                payload = json.loads(reply.get('text') or '{}')
                if review:
                    generation = previous or {}
                    context_hash = digest(prompt) if repair is not None else digest(title)
                    verdict = independent_review(
                        {'session_id': generation.get('session_id'), 'context_hash': generation.get('context_hash'),
                         'model': 'opencode-go/iceman-contributor-free'},
                        {'session_id': reply.get('session_id'), 'context_hash': context_hash,
                         'model': 'opencode-go/iceman-contributor-free'})
                    reused_scope_session = repair is not None and (
                        not reply.get('session_id') or reply.get('session_id') == repair['prior_review_session_id'])
                    if not verdict['accepted'] or reused_scope_session:
                        base['quality'] = {'grade': 'U', 'model_review': 'rejected_not_independent', 'execution': 'not_run'}
                    else:
                        settle_review(base, payload, skill)
                else:
                    absorb_facts(base, payload, skill)
                    base['quality'] = {'grade': 'U', 'model_review': 'draft_pending_review', 'execution': 'not_run',
                                       'rule_version': RULE_VERSION}
                entry = {
                    'phase': 'reviewed' if review else 'generated', 'source_hash': source_hash,
                    'session_id': reply.get('session_id'),
                    'context_hash': digest(prompt) if repair is not None else digest(title),
                    'cost_accounting': accounting, 'fee_proven': accounting == 'verified_zero',
                    'turns': (reply.get('usage') or {}).get('turns') or [],
                    'annotation': base,
                }
                with gate:
                    state['completed'][skill['id']] = entry
                    state['calls'] = calls['n']
                    store.append_holding_lock('model_runs', {
                        'record_id': skill['id'], 'phase': entry['phase'], 'session_id': entry['session_id'],
                        'cost_accounting': accounting, 'fee_proven': entry['fee_proven'],
                        'turns': entry['turns'],
                    })
            except Exception as exc:
                from classify_unfiled import CostHalt, CostUnknown, PriceStop
                if isinstance(exc, (PriceStop, CostHalt)):
                    stop.set()
                    stop_reason['text'] = str(exc)
                elif isinstance(exc, CostUnknown):
                    stop.set()
                    stop_reason['text'] = 'cost_unknown'
                else:
                    with gate:
                        state['completed'][skill['id']] = {
                            'phase': 'error', 'error': type(exc).__name__, 'source_hash': source_hash,
                            'fee_proven': False}
            finally:
                if entered:
                    with gate:
                        peak['current'] = max(0, peak['current'] - 1)
                        public = {key: value for key, value in state.items() if key != 'completed'}
                        public['completed'] = state['completed']
                        public['stopped'] = stop_reason['text']
                        state_path.write_text(json.dumps(public, ensure_ascii=False) + '\n', encoding='utf-8')

        def run_phase(review):
            pending = []
            for skill in selected:
                done = state['completed'].get(skill['id']) or {}
                if review and done.get('phase') != 'generated':
                    continue
                if not review and done.get('phase') in ('generated', 'reviewed'):
                    continue
                pending.append(skill)
            if not pending or stop.is_set():
                return
            with ThreadPoolExecutor(max_workers=workers) as pool:
                list(pool.map(lambda skill: one(skill, review), pending))

        if phase in ('generate', 'both'):
            run_phase(False)
        if phase in ('review', 'both') and not stop.is_set():
            run_phase(True)
        if not manifest:
            covered = covered_cursor(skills, state['completed'], after)
            skipped_errors = sorted(set(skipped_errors) | {
                key for key, item in state['completed'].items() if item.get('phase') == 'error'})
        manifest_out = {
            'schema': 'atlas-enrichment-run-manifest/v0.1',
            'calls_model': True, 'pilot_is_not_used': True,
            'selection': 'manifest' if manifest else 'cursor',
            'source_hashes_checked': any(
                isinstance(row, dict) and row.get('source_hash') for row in (manifest or {}).get('records') or []),
            'after': after or '',
            'covered_cursor': covered,
            'covered_cursor_stops_before_errors': True,
            'selected_ids': [skill['id'] for skill in selected],
            'skipped_errors': skipped_errors,
            'rejected': rejected,
            'stopped': stop_reason['text'],
            'sessions': [{
                'id': key, 'phase': item.get('phase'), 'session_id': item.get('session_id'),
                'cost_accounting': item.get('cost_accounting'), 'fee_proven': item.get('fee_proven'),
            } for key, item in state['completed'].items()],
        }
        (Path(out) / 'phase-manifest.json').write_text(json.dumps(manifest_out, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        annotations = [item['annotation'] for item in state['completed'].values() if item.get('annotation')]
        applied = store.apply_holding_lock(annotations, 'enrichment-batch', dry_run=not annotations)
        missing = sum(1 for item in state['completed'].values()
                      if item.get('cost_accounting') == 'missing_cost_allowed_by_user')
        verified = sum(1 for item in state['completed'].values() if item.get('cost_accounting') == 'verified_zero')
        error_kinds = {}
        for item in state['completed'].values():
            if item.get('phase') == 'error':
                kind = item.get('error_kind') or item.get('error') or 'error'
                error_kinds[kind] = error_kinds.get(kind, 0) + 1
        return {
            'stopped': stop_reason['text'], 'calls': calls['n'], 'model_calls_this_process': calls['n'],
            'max_in_flight': peak['n'], 'workers': workers, 'verified_zero': verified,
            'missing_cost_allowed': missing, 'error_kinds': error_kinds,
            'fee_proven_all': verified > 0 and missing == 0 and not stop_reason['text'] and not error_kinds,
            'applied': applied, 'writes_catalogue': False, 'phase': phase,
        }
    finally:
        handle.close()
        shared.close()


def run(argv=None):
    parser = argparse.ArgumentParser(description='Enrichment sidecar and optional free-model batch. map/pilot/taxonomy do not call a model.')
    parser.add_argument('command', choices=('taxonomy', 'map', 'pilot', 'manifest', 'publish', 'repair', 'replay', 'rollback', 'run', 'aliases', 'queue'))
    parser.add_argument('--database', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--snapshot')
    parser.add_argument('--limit', type=int, default=None, help='run omits this to take 48; map omits this to read the whole catalogue. A number is a bounded slice, not a full-catalogue result')
    parser.add_argument('--phase', choices=('generate', 'review', 'both'), default='both')
    parser.add_argument('--cost-policy', choices=('strict', 'allow-missing-cost'), default='strict')
    parser.add_argument('--opencode', default='opencode')
    parser.add_argument('--workers', type=int, default=10)
    parser.add_argument('--max-requests', type=int, default=96)
    parser.add_argument('--max-runtime-seconds', type=int, default=1500)
    parser.add_argument('--after', default='', help='Continue after this record id. Empty starts at the first id and includes already classified records. Not the unfiled cursor')
    parser.add_argument('--runtime-allowlist', type=Path, help='Same c26 snapshot for taxonomy, map, and run. Omitted, unknown topics are kept')
    parser.add_argument('--attempt', type=Path, help='Saved generation response JSON for repair. repair does not call a model')
    parser.add_argument('--generation', type=Path, help='Saved generation response JSON for replay')
    parser.add_argument('--review', type=Path, help='Saved review response JSON for replay')
    parser.add_argument('--reviewed-annotation', type=Path, help='Annotation the saved review actually saw')
    parser.add_argument('--manifest', type=Path, help='Manifest file written by the manifest command. run selects these ids in input order and checks source_hash before any model call')
    parser.add_argument('--ids', help='Comma-separated record ids in the order to keep, 1 to 48. Used by manifest and pilot. run does not accept this')
    parser.add_argument('--run', action='append', default=[], help='Finished run directory. Repeat once per slice. Used by publish')
    parser.add_argument('--append-reviewed-tasks', action='store_true',
                        help='Publish accepted facts for newly covered task positions on the same fixed source')
    parser.add_argument('--exclude', default='', help='Comma-separated record ids publish must leave out, and label-pack planning must not select. The source run directory is not modified')
    parser.add_argument('--exclude-file', type=Path, help='More record ids label-pack planning must not select, comma or newline separated')
    parser.add_argument('--will-not-retry-file', type=Path, help='Record ids already marked will_not_retry. Label-pack planning does not select them and does not retry them')
    parser.add_argument('--by-label', action='store_true', help='queue plan only. One eligible record from each official label that still has one. A missing label is omitted, not filled')
    parser.add_argument('--max-packs', type=int, default=None, help='queue plan --by-label only. Cap the number of complete label packs')
    parser.add_argument('--resume-provider-invalid', action='store_true', help='Clear a provider invalid-output stop after saved turns pass the tool, identity, and nonzero checks. Error rows are not retried')
    parser.add_argument('--action', choices=('plan', 'validate', 'execute', 'resume', 'status', 'preview', 'select'),
                        help='queue only. plan seals 8/16/32 packing. validate checks it. execute and resume share one ledger across arms and phases. status reads it. preview writes 0. Hard caps: 80 model-run requests, 100 assistant turns, 2700 seconds, 10 in flight. Characters times 2 are estimated tokens, not a tokenizer and not bytes.')
    parser.add_argument('--plan', type=Path, help='Sealed queue plan JSON')
    parser.add_argument('--ledger', type=Path, help='Persistent queue ledger. A new --out does not reset it')
    parser.add_argument('--ids-file', type=Path, help='Queue ids, comma or newline separated, 1 to 96')
    parser.add_argument('--focus-file', type=Path,
                        help='Queue plan: map record IDs to dimension/value_id targets with optional @task_position')
    parser.add_argument('--include-task-inputs', action='store_true',
                        help='Queue plan: pin and supply inputs from the corresponding normalized SkillRecords')
    parser.add_argument('--batch-sizes', default='8', help='Comma-separated pack targets. Benchmark forces 8,16,32')
    parser.add_argument('--control-ids', default='', help='Same-source single-record control ids. Benchmark needs 16')
    parser.add_argument('--development-ids', default='', help='Development half. Benchmark needs 48 ids that partition the plan')
    parser.add_argument('--holdout-ids', default='', help='Holdout half. Benchmark needs the other 48')
    parser.add_argument('--benchmark', action='store_true', help='Seal the 96-record, 74-request schedule under the 80/100/2700 cap')
    parser.add_argument('--max-turns', type=int, default=None, help='Queue assistant-turn cap, at most 100')
    parser.add_argument('--publish-out', type=Path, help='queue preview only. Dry-run destination. Production is not updated')
    parser.add_argument('--arm', default='', help='queue preview projects this arm id, for example b8 or control-1')
    parser.add_argument('--dev-manifest', type=Path, help='Official 48-record development manifest. Not mixed into heldout packs')
    parser.add_argument('--heldout-manifest', type=Path, help='Official 48-record heldout manifest. Confirmed only after the sealed selection rule')
    parser.add_argument('--control-manifest', type=Path, help='Official 16-record single-record control manifest. Must be a development subset')
    parser.add_argument('--preparation-sha256', default='', help='Hash of the preparation note. That note is not an executable plan')
    args = parser.parse_args(argv)
    if args.append_reviewed_tasks and args.command != 'publish':
        parser.error('--append-reviewed-tasks is used by publish')
    if args.focus_file and (args.command != 'queue' or args.action != 'plan' or args.ids or args.ids_file
                            or args.by_label or args.benchmark or args.dev_manifest or args.heldout_manifest
                            or args.control_manifest):
        parser.error('--focus-file supplies the IDs for an explicit queue plan')
    if args.command == 'taxonomy':
        report = taxonomy_reconciliation()
        if args.runtime_allowlist:
            raw = args.runtime_allowlist.read_bytes()
            report = merge_runtime_allowlist(report, json.loads(raw), hashlib.sha256(raw).hexdigest())
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(json.dumps({key: report[key] for key in (
            'domain_count', 'allowed_pairs', 'unsorted_pairs', 'pairs_excluding_unsorted', 'unique_topic_strings')},
            ensure_ascii=False, indent=2))
        return 0
    if args.command == 'manifest' or (args.command == 'pilot' and args.ids):
        if not args.database:
            raise SystemExit('manifest export needs --database')
        payload = export_manifest(args.database, parse_explicit_ids(args.ids), args.out)
        print(json.dumps({
            'calls_model': False, 'id_order': payload['id_order'], 'ids': payload['ids'],
            'sha256': payload['sha256'], 'out': str(args.out),
            'source_hash_semantics': payload['source_hash_semantics'],
            'read_by_run': True,
        }, ensure_ascii=False, indent=2))
        return 0
    if args.command == 'pilot':
        skills = load_catalog(args.database, with_tasks=False)[0] if args.database else []
        plan = plan_pilot(skills, args.limit or 48)
        plan['calls_model'] = False
        plan['read_by_run'] = False
        plan['id_order'] = 'domain_sample'
        print(json.dumps(plan, ensure_ascii=False, indent=2))
        return 0
    if args.apply and args.dry_run:
        raise SystemExit('pass either --apply or --dry-run')
    runtime_topics = None
    if args.runtime_allowlist and args.command in ('map', 'run'):
        raw = args.runtime_allowlist.read_bytes()
        merged = merge_runtime_allowlist(taxonomy_reconciliation(), json.loads(raw), hashlib.sha256(raw).hexdigest())
        runtime_topics = {(item['domain_id'], item['topic']) for item in merged['only_in_runtime']}
        if args.command == 'run' or args.apply:
            args.out.mkdir(parents=True, exist_ok=True)
            (args.out / 'taxonomy-used.json').write_text(
                json.dumps(merged, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    if args.command == 'replay':
        ids = parse_explicit_ids(args.ids)
        if len(ids) != 1 or not args.generation or not args.review:
            raise SystemExit('replay needs one id, --generation, and --review')
        skill = select_explicit_ids(args.database, ids)[0]
        reviewed = json.loads(args.reviewed_annotation.read_text(encoding='utf-8')) if args.reviewed_annotation else None
        annotation = replay_saved(
            skill, json.loads(args.generation.read_text(encoding='utf-8')),
            json.loads(args.review.read_text(encoding='utf-8')), reviewed)
        Path(args.out).write_text(json.dumps(annotation, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(json.dumps({
            'calls_model': False,
            'replay_status': annotation['quality'].get('replay_status'),
            'prior_review_reusable': annotation['quality'].get('prior_review_reusable'),
            'grade': annotation['quality'].get('grade'),
            'accepted': sum(1 for item in annotation['facts'] if item.get('accepted')),
        }, ensure_ascii=False, indent=2))
        return 0
    if args.command == 'repair':
        ids = parse_explicit_ids(args.ids)
        if len(ids) != 1:
            raise SystemExit('repair takes exactly one id')
        if not args.attempt:
            raise SystemExit('repair needs --attempt')
        skill = select_explicit_ids(args.database, ids)[0]
        payload = json.loads(Path(args.attempt).read_text(encoding='utf-8'))
        annotation = repair_generated(skill, payload)
        Path(args.out).write_text(json.dumps(annotation, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(json.dumps({
            'calls_model': False, 'rule_version': RULE_VERSION,
            'prior_review_reusable': False,
            'resolved': sum(1 for item in annotation['facts'] if item.get('value_status') == 'resolved_from_quote'),
            'still_without_value': sum(1 for item in annotation['facts'] if not item.get('value_id')),
            'grade': annotation['quality']['grade'],
        }, ensure_ascii=False, indent=2))
        return 0
    if args.command == 'publish':
        if not args.database or not args.run:
            raise SystemExit('publish needs --database and at least one --run directory')
        report = publish_runs(args.run, args.out, args.database, apply=args.apply,
                              exclude=[piece.strip() for piece in args.exclude.split(',') if piece.strip()],
                              append_tasks=args.append_reviewed_tasks)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 2 if report.get('conflicts') else 0
    if args.command == 'run':
        from classify_unfiled import OpenCodeFreeClient
        if args.ids:
            raise SystemExit('run does not accept --ids; write a manifest first')
        if not args.manifest:
            raise SystemExit('run requires --manifest')
        if args.after:
            raise SystemExit('run --manifest does not use --after')
        if args.limit is not None:
            raise SystemExit('run --manifest does not use --limit')
        manifest, _file_hash = load_manifest(args.manifest)
        skills = select_explicit_ids(args.database, manifest['ids'])
        assert_manifest_current(skills, manifest)
        report = run_enrichment(
            OpenCodeFreeClient(args.opencode), args.out, skills, phase=args.phase,
            limit=48 if args.limit is None else max(1, args.limit),
            cost_policy=args.cost_policy, workers=args.workers, max_requests=args.max_requests,
            max_runtime=args.max_runtime_seconds, after=args.after, manifest=manifest,
            runtime_topics=runtime_topics, resume_provider_invalid=args.resume_provider_invalid)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 2 if report.get('stopped') else 0
    if args.command == 'queue':
        from enrichment_queue import (
            HARD_MAX_RECORDS, Ledger, build_benchmark_plan, build_plan, execute_queue, load_plan,
            load_queue_ids, parse_id_list, plan_label_packs, project_run_dir, queue_status,
            select_benchmark, validate_plan,
        )
        if args.action is None:
            raise SystemExit('queue needs --action plan, validate, execute, resume, status, preview, or select')
        if args.action == 'plan' and args.by_label:
            if args.ids or args.ids_file or args.benchmark or args.dev_manifest:
                raise SystemExit('label packs do not take explicit ids or a benchmark manifest')
            if not args.database:
                raise SystemExit('label packs need --database')
            connection = connect_readonly(args.database)
            try:
                rows = [{'id': row['id'], 'category': row['category']} for row in connection.execute('SELECT id, category FROM skills')]
            finally:
                connection.close()
            excluded = parse_id_list(args.exclude)
            if args.exclude_file:
                excluded.extend(parse_id_list(args.exclude_file.read_text(encoding='utf-8')))
            withheld = []
            if args.will_not_retry_file:
                withheld.extend(parse_id_list(args.will_not_retry_file.read_text(encoding='utf-8')))
            choice = plan_label_packs(rows, excluded=excluded, will_not_retry=withheld, max_packs=args.max_packs)
            if not choice['ready_to_execute']:
                report = {
                    'calls_model': False, 'production_publish': False, 'sealed_plan': False,
                    'ready_to_execute': False, 'failure': choice['failure'],
                    'selected': [], 'packs': [], 'exhausted_labels': choice['exhausted_labels'],
                    'yield_floors_unchanged': True,
                }
                args.out.parent.mkdir(parents=True, exist_ok=True)
                args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
                print(json.dumps(report, ensure_ascii=False, indent=2))
                return 2
            skills = load_queue_ids(args.database, choice['selected'], task_inputs=args.include_task_inputs)
            caps = {
                'cli_requests': args.max_requests if args.max_requests is not None else 80,
                'actual_turns': args.max_turns if args.max_turns is not None else 100,
                'runtime_seconds': args.max_runtime_seconds if args.max_runtime_seconds is not None else 2700,
                'in_flight': min(10, max(1, args.workers)),
            }
            plan = build_plan(
                skills, batch_sizes=(choice['pack_size'],),
                control_ids=[], development_ids=[], holdout_ids=[],
                caps=caps, fee_policy=args.cost_policy, benchmark=False,
                label_pack={
                    'pack_size': choice['pack_size'], 'packs_formed': choice['packs_formed'],
                    'packs_of_16': choice['packs_of_16'], 'active_labels': choice['active_labels'],
                    'exhausted_labels': choice['exhausted_labels'], 'packs': choice['packs'],
                    'excluded_ids_selected': choice['excluded_ids_selected'],
                    'yield_floors_unchanged': True,
                },
            )
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            print(json.dumps({
                'calls_model': False, 'production_publish': False, 'sealed_plan': True,
                'ready_to_execute': True, 'out': str(args.out), 'sha256': plan['sha256'],
                'pack_size': choice['pack_size'], 'packs_formed': choice['packs_formed'],
                'packs_of_16': choice['packs_of_16'], 'selected': len(choice['selected']),
                'exhausted_labels': choice['exhausted_labels'], 'yield_floors_unchanged': True,
            }, ensure_ascii=False, indent=2))
            return 0
        if args.action == 'plan':
            if args.benchmark or args.dev_manifest or args.heldout_manifest or args.control_manifest:
                if args.include_task_inputs:
                    raise SystemExit('task-input evidence uses queue plans with explicit ids or label packs')
                if not (args.dev_manifest and args.heldout_manifest and args.control_manifest and args.database):
                    raise SystemExit('benchmark plan needs --database and the dev, heldout, and control manifests')
                dev_manifest, _dev_hash = load_manifest(args.dev_manifest)
                heldout_manifest, _held_hash = load_manifest(args.heldout_manifest)
                control_manifest, _control_hash = load_manifest(args.control_manifest)
                dev_skills = load_queue_ids(args.database, dev_manifest['ids'])
                heldout_skills = load_queue_ids(args.database, heldout_manifest['ids'])
                for skill, row in zip(dev_skills, dev_manifest['records']):
                    if source_digest(skill) != row['source_hash']:
                        raise SystemExit('dev manifest source_hash does not match the catalogue')
                for skill, row in zip(heldout_skills, heldout_manifest['records']):
                    if source_digest(skill) != row['source_hash']:
                        raise SystemExit('heldout manifest source_hash does not match the catalogue')
                for row in control_manifest['records']:
                    if row['id'] not in {skill['id'] for skill in dev_skills} or row['source_hash'] != source_digest(
                            next(skill for skill in dev_skills if skill['id'] == row['id'])):
                        raise SystemExit('control manifest source_hash does not match the development catalogue')
                caps = {
                    'cli_requests': 80, 'actual_turns': 100, 'runtime_seconds': 2700,
                    'in_flight': min(10, max(1, args.workers)),
                }
                plan = build_benchmark_plan(
                    dev_skills, heldout_skills, control_manifest['ids'], caps=caps,
                    fee_policy=args.cost_policy, preparation_sha256=args.preparation_sha256)
                args.out.parent.mkdir(parents=True, exist_ok=True)
                args.out.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
                print(json.dumps({
                    'calls_model': False, 'production_publish': False, 'out': str(args.out),
                    'sha256': plan['sha256'], 'estimated_requests': plan['estimated_requests'],
                    'heldout_reserved_requests': plan['heldout_reserved_requests'],
                    'reserved_total': plan['reserved_total'],
                    'scheduled_arms': [arm['id'] for arm in plan['arms'] if arm.get('scheduled')],
                    'estimated_not_run': [arm['id'] for arm in plan['arms'] if not arm.get('scheduled')],
                    'selection_rule': plan['selection_rule'],
                    'preparation_file_is_not_executable': True,
                    'token_estimate': plan['token_estimate'],
                }, ensure_ascii=False, indent=2))
                return 0
            raw_ids = parse_id_list(args.ids or '')
            if args.ids_file:
                raw_ids.extend(parse_id_list(args.ids_file.read_text(encoding='utf-8')))
            focus_targets = None
            if args.focus_file:
                focus_targets = json.loads(args.focus_file.read_text(encoding='utf-8'))
                if not isinstance(focus_targets, dict):
                    raise SystemExit('focus file needs a JSON object keyed by record ID')
                raw_ids = list(focus_targets)
            if not args.database:
                raise SystemExit('queue plan needs --database')
            if not 1 <= len(raw_ids) <= HARD_MAX_RECORDS:
                raise SystemExit('queue plan takes 1 to 96 ids')
            skills = load_queue_ids(args.database, raw_ids, task_inputs=args.include_task_inputs)
            caps = {
                'cli_requests': args.max_requests if args.max_requests is not None else 80,
                'actual_turns': args.max_turns if args.max_turns is not None else 100,
                'runtime_seconds': args.max_runtime_seconds if args.max_runtime_seconds is not None else 2700,
                'in_flight': min(10, max(1, args.workers)),
            }
            if args.benchmark:
                caps = {'cli_requests': 80, 'actual_turns': 100, 'runtime_seconds': 2700, 'in_flight': min(10, max(1, args.workers))}
            sizes = tuple(int(piece) for piece in args.batch_sizes.split(',') if piece.strip())
            plan = build_plan(
                skills, batch_sizes=sizes,
                control_ids=parse_id_list(args.control_ids),
                development_ids=parse_id_list(args.development_ids),
                holdout_ids=parse_id_list(args.holdout_ids),
                caps=caps, fee_policy=args.cost_policy, benchmark=args.benchmark, focus_targets=focus_targets,
            )
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            print(json.dumps({
                'calls_model': False, 'production_publish': False, 'out': str(args.out),
                'sha256': plan['sha256'], 'ideal_requests': plan['ideal_requests'],
                'arms': [arm['id'] for arm in plan['arms']], 'caps': plan['caps'],
                'token_estimate': plan['token_estimate'], 'records': len(plan['ids']),
            }, ensure_ascii=False, indent=2))
            return 0
        if not args.plan or not args.ledger:
            raise SystemExit('queue validate, execute, resume, status, and preview need --plan and --ledger')
        plan = load_plan(args.plan)
        ledger = Ledger(args.ledger)
        if args.action == 'validate':
            if not args.database:
                raise SystemExit('queue validate needs --database')
            skills = load_queue_ids(args.database, plan['ids'], task_inputs=plan.get('task_inputs', False))
            report = validate_plan(plan, skills, ledger)
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0 if report['valid'] and not report.get('halt') else 2
        if args.action == 'select':
            if not args.database:
                raise SystemExit('queue select needs --database')
            skills = load_queue_ids(args.database, plan['ids'], task_inputs=plan.get('task_inputs', False))
            decision = select_benchmark(plan, ledger, skills)
            print(json.dumps({'calls_model': False, 'production_publish': False, 'selection': decision}, ensure_ascii=False, indent=2))
            return 0 if decision.get('ready') else 2
        if args.action == 'status':
            report = queue_status(plan, ledger)
            text = json.dumps(report, ensure_ascii=False, indent=2)
            print(text)
            if args.out.exists() and args.out.is_dir():
                (args.out / 'queue-status.json').write_text(text + '\n', encoding='utf-8')
            else:
                args.out.parent.mkdir(parents=True, exist_ok=True)
                args.out.write_text(text + '\n', encoding='utf-8')
            return 0
        if args.action == 'preview':
            if not args.arm:
                raise SystemExit('queue preview needs --arm so arms are not merged into one record')
            projected = project_run_dir(plan, ledger, Path(str(args.out) + '-view'), args.arm)
            report = {'calls_model': False, 'production_publish': False, 'writes': 0, 'arm': args.arm,
                      'projected': str(projected)}
            if args.database and args.publish_out:
                report['publish'] = publish_runs([projected], args.publish_out, args.database, apply=False)
                report['writes'] = report['publish'].get('writes', 0)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0
        if args.cost_policy != plan.get('fee_policy'):
            raise SystemExit('queue execute fee policy must match the sealed plan')
        if args.max_requests not in (96, plan['caps']['cli_requests']):
            raise SystemExit('queue execute cannot change the sealed request cap')
        if not args.database:
            raise SystemExit('queue execute needs --database')
        skills = load_queue_ids(args.database, plan['ids'], task_inputs=plan.get('task_inputs', False))
        from classify_unfiled import OpenCodeFreeClient
        report = execute_queue(
            OpenCodeFreeClient(args.opencode), plan, skills, ledger, args.out,
            resume=args.action == 'resume', workers=args.workers)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 2 if report.get('halt') or report.get('stopped') else 0
    if args.command == 'aliases':
        skills = load_catalog(args.database, with_tasks=False)[0]
        print(json.dumps(alias_report([
            {'relationship': 'representative', 'id': skill['id']} for skill in skills
        ]), ensure_ascii=False, indent=2))
        return 0
    if args.command == 'rollback':
        print(json.dumps(Store(args.out).rollback(args.snapshot, dry_run=not args.apply), ensure_ascii=False, indent=2))
        return 0
    report = map_catalogue(
        args.database, args.out, after=args.after, limit=args.limit, runtime_topics=runtime_topics,
        apply=args.apply, progress=lambda payload: print(json.dumps(payload, ensure_ascii=False), file=sys.stderr, flush=True))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(run())
