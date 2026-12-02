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
    file_overwrite_evidence, load_catalog, quote_mentions, satisfies, tool_role_from_text, value_catalog,
)
from task_search import FOCUS_TERMS, TAG_PATTERNS
from taxonomy import term_pattern

VERSION = 'task-evidence/v2'
FILENAME = 'tag-evidence.sqlite3'
NEGATION = re.compile(r'无需|无须|不(?:必|需要|支持|提供|适用|接受|使用|允许)|并非|不要|禁止|\b(?:not required|no need|without|does not|do not|instead of|not applicable)\b', re.I)
FORMAT_REQUEST = re.compile(
    r'(?:输出|导出|返回|结果|目标)(?:的)?(?:文件)?格式|(?:输出|导出)(?:的)?(?:文件)?(?:路径|名)|'
    r'期望产出|需生成的格式|\b(?:output|export)(?: file)? (?:format|path|name)|desired output|'
    r'--(?:format|out(?:put)?)\b|(?:^|[、,，]\s*)format\s*[(（:：=]', re.I)
BACKGROUND = re.compile(r'是否(?:需要|应|要|生成)|询问用户是否|评估是否|计划是否|仅评估|分析是否|建议如何|\b(?:whether to|consider whether|assess whether|ask whether|suggest strategies)\b', re.I)
CLAUSE_BREAK = re.compile(r'[。；;\n]+')

INPUT_TERMS = {
    'text': '待处理文本|待分析文本|待翻译文本|待转换文本|原始文本|用户提供的文本|输入文本|文本内容|纯文本|提示词|source text|input text|plain text|text to translate|text prompt',
    'document': '原始文档|文档文件|word 文档|pdf|docx|source document|document file|input document',
    'url': 'url|网址|网页链接',
    'repository': '代码仓库|git 仓库|仓库路径|git repository|repository path|source repository|local repository',
    'structured_data': 'json|jsonl|csv|tsv|yaml|parquet|结构化数据',
    'image': '图片文件|图像文件|截图|参考图|png|jpeg|jpg|webp|image file|image url|screenshot|reference image',
    'audio': '音频文件|音频路径|音频片段|录音文件|录音路径|wav|mp3|flac|m4a|audio file|audio path|audio chunks',
    'video': '视频文件|视频路径|视频链接|mp4|mov|webm|video file|video url',
    'database': '数据库连接|数据库实例|database connection|database instance|database dump',
    'api_payload': '请求体|API 请求参数|request body|request payload|api payload',
}
OUTPUT_TERMS = {
    'report': '报告|report|reports',
    'document': '文档|说明书|操作手册|docx|readme|documentation|document draft|markdown document',
    'code': '源代码|完整代码|可运行代码|实现代码|代码文件|source code|working code|code patch',
    'dataset': '数据集|清洗后的数据|dataset|parquet|jsonl|csv|tsv',
    'visualization': '图表|可视化图|chart|charts|visualization|plot',
    'image': '图像文件|图片文件|截图文件|生成的图片|生成的图像|png|jpeg|jpg|webp|image file|screenshot',
    'audio': '音频文件|wav|mp3|flac|m4a|audio file',
    'video': '视频文件|生成的视频|mp4|webm|video file',
    'configuration': '配置文件|config file|configuration file|dockerfile|compose.yaml',
    'decision_or_plan': '实施计划|项目计划|迁移计划|发布计划|测试计划|行动计划|决策记录|implementation plan|project plan|test plan|decision record',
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
OUTPUT_EXCLUSIONS = {'document': re.compile(r'文档(?:链接|入口|位置)|按文档所述|interactive api documentation at', re.I)}
ACTION_EXPLICIT = {key: re.compile(pattern, re.I) for key, pattern in {
    'test': r'(?:编写|撰写|生成|新增|补充|设计|实现)[^，。；]{0,24}(?:测试|用例)(?!报告|结果|总结|清单|统计)|\b(?:write|create|generate|add|implement)\b[^.;]{0,32}\btests?\b(?!\s+(?:report|results?|summary|statistics))',
    'ci': r'(?:配置|设置|搭建|创建|设计|接入)[^，。；]{0,18}(?:(?<![a-z0-9])ci(?![a-z0-9])|持续集成|自动化测试流水线)|\b(?:set up|configure|create|generate|build)\b[^.;]{0,28}\bci\b',
    'slides': r'(?:制作|生成|创建|设计|编排)[^，。；]{0,14}(?:演示文稿|幻灯片)|\b(?:create|generate|build|design)\b[^.;]{0,28}\b(?:slides|slide deck|presentation)\b',
    'analyze': r'(?:^|[，。；,;：:]\s*|并|再)分析数据|对[^，。；]{0,18}数据进行分析|开展数据分析|进行探索性分析|\b(?:analyze|analyse|explore)\b[^.;]{0,24}\bdata\b|\b(?:perform|run|conduct)\b[^.;]{0,28}\bdata analysis\b',
}.items()}
ACTION_PATTERNS = {**TAG_PATTERNS['action'], **{key: term_pattern(terms) for key, terms in FOCUS_TERMS.items()},
                   **ACTION_EXPLICIT}
TOOL_USE = re.compile(r'使用|借助|通过|依赖|需要|必须|配置|调用|操作|运行|安装|以.{0,18}为基础|\b(?:use[sd]?|using|via|with|requires?|install|run|configure|built with|depends on)\b', re.I)
TOOL_CONTEXT = re.compile(r'(?:项目|环境|依赖|运行时|客户端|集群|\b(?:runtime|environment|dependency|fixture|cluster|cli)\b)', re.I)
TOOL_BACKGROUND = re.compile(r'兼容|迁移自|替代|示例|^目标使用场景|\b(?:compatible with|compatibility with|alternative to|for example)\b', re.I)
TOOL_CLAUSE = re.compile(r'[，,；;。]+')


def tool_evidence(text, label, field):
    for clause in TOOL_CLAUSE.split(text):
        folded = clause.casefold()
        if not TAG_PATTERNS['tool'][label].search(folded) or TOOL_BACKGROUND.search(clause):
            continue
        if tool_role_from_text(clause, label) in ('example', 'prohibited'):
            continue
        if label == 'excel':
            if EXCEL_APPLICATION.search(clause):
                return clause.strip()
        elif (TOOL_USE.search(clause) or TOOL_CONTEXT.search(clause)
              or (label == 'playwright' and re.search(r'测试|tests?', clause, re.I))
              or (field == 'inputs' and TAG_PATTERNS['tool'][label].fullmatch(folded.strip()))):
            return clause.strip()
    return None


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
            folded = item.casefold()
            for label, pattern in ARTIFACTS[dimension].items():
                exclusion = (INPUT_EXCLUSIONS if field == 'inputs' else OUTPUT_EXCLUSIONS).get(label)
                if pattern.search(folded) and not (exclusion and exclusion.search(item)):
                    add(dimension, label, field, item)

    if goal and not NEGATION.search(goal) and not BACKGROUND.search(goal):
        folded = goal.casefold()
        for label, pattern in ACTION_PATTERNS.items():
            if pattern.search(folded):
                add('task_action', label, 'goal', goal)

    for text, field in ((goal, 'goal'), *((item, 'inputs') for item in task.get('inputs') or [])):
        if not text or NEGATION.search(text) or BACKGROUND.search(text) or FORMAT_REQUEST.search(text):
            continue
        folded = text.casefold()
        for label, pattern in TAG_PATTERNS['tool'].items():
            if pattern.search(folded) and (quote := tool_evidence(text, label, field)):
                add('tools', label, field, quote)

    for clause in CLAUSE_BREAK.split(when):
        if NEGATION.search(clause):
            continue
        for (dimension, label), pattern in ADDITIONAL_PATTERNS.items():
            if dimension == 'scenario' and pattern.search(clause.casefold()):
                add(dimension, label, 'applicability', clause.strip(), 'conditional')
    for text, field in ((goal, 'goal'), (when, 'applicability')):
        if text and not NEGATION.search(text):
            for label in ('authentication', 'network', 'permission'):
                if quote_mentions('requirements', label, text):
                    add('requirements', label, field, text)
        for quote, role in file_overwrite_evidence(text):
            add('side_effects', 'file_overwrite', field, quote, role)
    return rows.values()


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
                batch = [skill for skill in skills[start:start + 512] if skill['tasks']]
                failed = attach_normalized_inputs(catalogue, batch)
                counts['input_source_errors'] += len(failed)
                for skill in batch:
                    counts['scanned_tasks'] += len(skill['tasks'])
                    rows = [(skill['id'], task['position'], *item) for task in skill['tasks'] for item in task_evidence(task)]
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
                      'input_source_errors': counts['input_source_errors'], 'by_dimension': dict(con.execute(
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
        if not row or tuple(row) != (VERSION, catalogue_stamp(catalogue_connection)):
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
        if (*key, row['task_position']) not in rejected and (*key, None) not in rejected:
            yield row


def match_evidence(index, annotations, filters, same_task):
    """Return one matching position, joining across sources only at the same position."""
    clauses = []
    known = value_catalog()
    rejected = rejected_evidence(annotations) if index is not None else set()
    for dimension, value in filters:
        if dimension not in known or value not in known[dimension]:
            return {}
        locations = defaultdict(set)
        if index is not None:
            rows = index.execute('SELECT skill, task_position, dimension, value_id FROM evidence '
                                 'WHERE dimension = ? AND value_id = ?', (dimension, value))
            for row in unrejected_evidence(rows, rejected):
                locations[row['skill']].add(row['task_position'])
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
