import csv
import hashlib
import io
import json
import math
import re
import sqlite3
import subprocess
import sys
import unicodedata
import zipfile
from contextlib import closing, contextmanager
from pathlib import Path

from openpyxl import load_workbook


ROOT = Path(__file__).resolve().parent
DEFAULT_DB = ROOT / 'data' / 'nsfc.sqlite3'
HISTORICAL_ZIP = ROOT / 'upstreams/tsai-fund/natural-2017-09-26.csv.zip'
HISTORICAL_URL = 'https://github.com/Tsai1993/Fund/blob/master/natural-2017-09-26.csv.zip'
EXAMPLE_XLSX = ROOT / 'upstreams/suqingdong-nsfc/examples/C0501.2019.xlsx'
EXAMPLE_URL = 'https://github.com/suqingdong/nsfc/blob/master/examples/C0501.2019.xlsx'
DMS_URL = 'https://github.com/xunge/NSFC-DMS'
DMS_DB = ROOT / 'data/dms/nsfc.db'

HEADINGS = {
    'approval_no': ('项目批准号', '批准号', '项目编号', 'approval_number', 'project_id', 'grant_id', 'grandid'),
    'title': ('项目名称', '项目标题', '课题名称', 'project_name'),
    'pi': ('项目负责人', '负责人', '主持人', 'leader', 'person', 'name'),
    'institution': ('依托单位', '单位', '单位名称', '项目依托单位', 'unit', 'org_name'),
    'year': ('批准年度', '批准年份', '立项年度', '立项年份', 'approval_year', 'grandyear'),
    'start_year': ('起止年月', '开始日期', '起始日期', '开始时间', '项目开始日期', '项目起始年份', '起始年份', 'start_date', 'start_time'),
    'project_type': ('项目类别', '资助类别', '项目类型', 'type'),
    'code': ('申请代码', '学科代码', '申请代码1', 'subject_code', 'application_code', 'subcode', 'subject_code_list'),
    'keywords': ('关键词', '项目关键词', '项目主题词', '中文关键词', 'keyword'),
    'abstract': ('项目摘要', '中文摘要', '摘要'),
    'funding_wan': ('资助经费(万元)', '资助金额(万元)', '金额(万元)', '资助经费（万元）', '资助金额（万元）', '资助金额', '资助经费', '金额', 'funding', 'money'),
    'url': ('项目链接', '原始链接', '项目URL', 'source_url'),
}
PROJECT_FIELDS = tuple(HEADINGS)
EXPORT_LABELS = ('项目批准号', '项目名称', '负责人', '依托单位', '批准年度', '项目起始年份',
                 '项目类别', '申请代码', '关键词', '项目摘要', '资助经费（万元）', '项目链接', '数据来源')

SCHEMA = '''
CREATE TABLE IF NOT EXISTS datasets (
    id INTEGER PRIMARY KEY, label TEXT NOT NULL, url TEXT, priority INTEGER NOT NULL,
    fingerprint TEXT NOT NULL UNIQUE, imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    accepted INTEGER NOT NULL, rejected INTEGER NOT NULL, duplicates INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS records (
    source_id INTEGER NOT NULL REFERENCES datasets(id),
    approval_no TEXT NOT NULL, title TEXT NOT NULL, pi TEXT, institution TEXT,
    year INTEGER, start_year INTEGER, project_type TEXT, code TEXT, keywords TEXT,
    abstract TEXT, funding_wan REAL, url TEXT, search_text TEXT NOT NULL,
    PRIMARY KEY (source_id, approval_no)
);
CREATE INDEX IF NOT EXISTS records_approval_no ON records(approval_no, source_id);
CREATE INDEX IF NOT EXISTS records_pi ON records(pi, institution);
CREATE TABLE IF NOT EXISTS teams (name TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS members (
    team TEXT NOT NULL REFERENCES teams(name), pi TEXT NOT NULL, institution TEXT NOT NULL,
    evidence TEXT NOT NULL, PRIMARY KEY(team, pi, institution)
);
CREATE TABLE IF NOT EXISTS decisions (
    team TEXT NOT NULL REFERENCES teams(name), approval_no TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('confirmed', 'excluded')), evidence TEXT NOT NULL,
    PRIMARY KEY(team, approval_no)
);
'''


def clean(value):
    if value is None:
        return ''
    return unicodedata.normalize('NFKC', str(value)).strip()


def year_from(value):
    match = re.match(r'^((?:19|20)[0-9]{2})', clean(value))
    return int(match[1]) if match else None


def funding_from(value, unit):
    try:
        text = clean(value).replace(',', '')
        if text.endswith('万元'):
            text, unit = text[:-2], 'wan'
        elif text.endswith('元'):
            text, unit = text[:-1], 'yuan'
        amount = float(text)
        if math.isfinite(amount) and amount >= 0:
            return amount / 10_000 if unit == 'yuan' else amount
    except ValueError:
        pass
    return None


def normalizer(headers, funding_unit):
    names = {clean(key).casefold(): key for key in headers if key is not None}
    aliases = {}
    for field, variants in HEADINGS.items():
        aliases[field] = [names[key] for alias in (field, *variants)
                          if (key := clean(alias).casefold()) in names]
    english_fields = {'keywords': names.get('keyword_en'), 'abstract': names.get('abstract_en')}
    if not aliases['approval_no'] or not aliases['title']:
        raise ValueError('数据必须包含项目批准号和项目名称列。')

    def normalize(row):
        fields = {}
        for field, variants in aliases.items():
            fields[field] = next((value for key in variants
                                  if (value := clean(row.get(key))) not in ('', '-', '—', 'NULL', 'nan')), None)
        number = re.sub(r'(?<=\d)\.0$', '', fields['approval_no'] or '').upper()
        if not re.fullmatch(r'[A-Z0-9][A-Z0-9_/-]{3,39}', number) or not fields['title']:
            return None
        fields['approval_no'] = number
        fields['year'] = year_from(fields['year'])
        fields['start_year'] = year_from(fields['start_year'])
        fields['funding_wan'] = funding_from(fields['funding_wan'], funding_unit)
        if fields['code']:
            codes = re.findall(r'(?<![A-Z0-9])[A-Z][0-9]+(?![A-Z0-9])', fields['code'].upper())
            fields['code'] = ';'.join(dict.fromkeys(codes)) or None
        for field, heading in english_fields.items():
            english = clean(row.get(heading)) if heading else ''
            if english and english != fields[field]:
                fields[field] = '\n'.join(value for value in (fields[field], english) if value)
        fields['search_text'] = '\n'.join(fields[field] or '' for field in ('title', 'keywords', 'abstract')).casefold()
        return fields

    return normalize


def delimited_rows(raw, suffix):
    try:
        content = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        content = raw.decode('gb18030')
    table = csv.DictReader(io.StringIO(content), delimiter='\t' if suffix == '.tsv' else ',')
    yield table.fieldnames or []
    yield from table


def input_rows(path):
    suffix = path.suffix.casefold()
    if suffix in ('.csv', '.tsv'):
        yield from delimited_rows(path.read_bytes(), suffix)
        return
    if suffix == '.zip':
        with zipfile.ZipFile(path) as archive:
            files = [entry for entry in archive.infolist()
                     if not entry.is_dir() and Path(entry.filename).suffix.casefold() in ('.csv', '.tsv')]
            if len(files) != 1 or files[0].file_size > 250 * 1024**2:
                raise ValueError('ZIP 需包含一个不超过 250 MB 的 CSV 或 TSV。')
            yield from delimited_rows(archive.read(files[0]), Path(files[0].filename).suffix.casefold())
        return
    if suffix == '.xlsx':
        workbook = load_workbook(path, read_only=True, data_only=True)
        try:
            rows = workbook.worksheets[0].values
            names = next(rows, ())
            yield names
            for row in rows:
                yield dict(zip(names, row))
        finally:
            workbook.close()
        return
    if suffix in ('.sqlite', '.sqlite3', '.db'):
        with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as connection:
            connection.execute('PRAGMA trusted_schema = OFF')
            tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if 'project' in tables:
                cursor = connection.execute('SELECT * FROM project')
            elif 'projects' in tables:
                cursor = connection.execute('SELECT * FROM projects')
            else:
                raise ValueError('SQLite 需有 suqingdong 的 project 表或 NSFC-DMS 的 projects 表。')
            names = [column[0] for column in cursor.description]
            yield names
            for row in cursor:
                yield dict(zip(names, row))
        return
    raise ValueError('支持 CSV、TSV、单表 ZIP、XLSX 或 SQLite。')


@contextmanager
def database(path=DEFAULT_DB):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=20)) as connection, connection:
        connection.row_factory = sqlite3.Row
        connection.execute('PRAGMA foreign_keys = ON')
        yield connection


def initialize(path=DEFAULT_DB):
    with database(path) as connection:
        connection.execute('PRAGMA journal_mode = WAL')
        connection.executescript(SCHEMA)


def load_dataset(path, label, url='', priority=10, funding_unit='wan', db_path=DEFAULT_DB):
    label = clean(label)
    if not label or len(label) > 160:
        raise ValueError('数据来源名称需要 1–160 个字符。')
    if funding_unit not in ('wan', 'yuan'):
        raise ValueError('经费单位需要是元或万元。')
    rejected = duplicates = 0
    projects = {}
    with closing(input_rows(Path(path))) as incoming:
        normalize = normalizer(next(incoming), funding_unit)
        for raw in incoming:
            project = normalize(raw)
            if project is None:
                rejected += 1
                continue
            number = project['approval_no']
            if number in projects:
                duplicates += 1
                score = sum(project[field] is not None for field in PROJECT_FIELDS)
                prior = sum(projects[number][field] is not None for field in PROJECT_FIELDS)
                if score <= prior:
                    continue
            projects[number] = project
    if not projects:
        raise ValueError('文件里没有同时具有有效批准号和项目名称的记录。')

    digest = hashlib.sha256(json.dumps([label, url, priority, rejected, duplicates]).encode())
    for key in sorted(projects):
        digest.update(json.dumps(projects[key], sort_keys=True).encode())
    fingerprint = digest.hexdigest()
    with database(db_path) as connection:
        connection.execute('BEGIN IMMEDIATE')
        same = connection.execute('SELECT * FROM datasets WHERE fingerprint = ?', (fingerprint,)).fetchone()
        if same:
            return {**dict(same), 'reused': True}
        cursor = connection.execute('''
            INSERT INTO datasets(label,url,priority,fingerprint,accepted,rejected,duplicates)
            VALUES(?,?,?,?,?,?,?)
        ''', (label, url, priority, fingerprint, len(projects), rejected, duplicates))
        fields = (*PROJECT_FIELDS, 'search_text')
        connection.executemany(
            f"INSERT INTO records(source_id,{','.join(fields)}) VALUES({','.join('?' for _ in range(len(fields) + 1))})",
            ((cursor.lastrowid, *(project[field] for field in fields)) for project in projects.values()),
        )
        row = connection.execute('SELECT * FROM datasets WHERE id=?', (cursor.lastrowid,)).fetchone()
        return {**dict(row), 'reused': False}


def seed_history(db_path=DEFAULT_DB):
    return load_dataset(HISTORICAL_ZIP, 'Tsai1993 历史样本', HISTORICAL_URL, priority=0, db_path=db_path)


def seed_example(db_path=DEFAULT_DB):
    return load_dataset(EXAMPLE_XLSX, 'suqingdong 2019 年 C0501 示例', EXAMPLE_URL, priority=1, db_path=db_path)


def initialize_dms_storage():
    script = ROOT / 'upstreams/nsfc-dms/backend/models.py'
    if not script.is_file():
        raise ValueError('缺少上游 NSFC-DMS 源码。')
    DMS_DB.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [sys.executable, '-c', 'import runpy,sys; runpy.run_path(sys.argv[1])["init_db"]()', str(script)],
        cwd=DMS_DB.parent, capture_output=True, text=True, encoding='utf-8', errors='replace',
    )
    if result.returncode:
        raise ValueError(result.stderr.strip() or '无法初始化 NSFC-DMS 原生数据库。')
    return {'path': str(DMS_DB)}


def list_sources(db_path=DEFAULT_DB):
    with database(db_path) as connection:
        results = connection.execute('''
            SELECT d.id,d.label,d.url,d.priority,d.accepted,d.rejected,d.duplicates,d.imported_at,
                   min(r.year) AS first_year,max(r.year) AS last_year,count(r.year) AS known_years,
                   min(r.start_year) AS first_start,max(r.start_year) AS last_start,
                   count(r.code) AS known_codes
            FROM datasets d JOIN records r ON d.id=r.source_id
            GROUP BY d.id ORDER BY d.priority DESC,d.id DESC
        ''')
        return [dict(row) for row in results]
