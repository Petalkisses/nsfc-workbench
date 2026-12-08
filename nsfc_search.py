import csv
import io
import re
import runpy
from collections import Counter
from functools import lru_cache

from nsfc_data import DEFAULT_DB, EXPORT_LABELS, PROJECT_FIELDS, ROOT, clean, database


def optional_int(filters, name, minimum, maximum, default=None):
    value = clean(filters.get(name))
    if not value:
        return default
    if not value.isascii() or not value.isdigit() or not minimum <= int(value) <= maximum:
        raise ValueError(f'{name} 必须是 {minimum} 至 {maximum} 之间的整数。')
    return int(value)


def matching_sql(filters):
    source = optional_int(filters, 'source', 1, 2**31 - 1)
    year_basis = clean(filters.get('year_basis')) or 'approval'
    if year_basis not in ('approval', 'start'):
        raise ValueError('年份口径需要是 approval 或 start。')
    year_column = 'year' if year_basis == 'approval' else 'start_year'
    minimum = optional_int(filters, 'from', 1900, 2099)
    maximum = optional_int(filters, 'to', 1900, 2099)
    if minimum is not None and maximum is not None and minimum > maximum:
        raise ValueError('开始年份应早于或等于结束年份。')
    args = []
    clauses = []
    terms = [term.strip() for term in re.split(r'[,;\n]+', clean(filters.get('q')).casefold()) if term.strip()]
    if len(terms) > 20 or any(len(term) > 120 for term in terms):
        raise ValueError('可查询最多 20 个检索词，每个不超过 120 个字符。')
    mode = clean(filters.get('mode')) or 'any'
    if mode not in ('any', 'all'):
        raise ValueError('关键词模式需要是 any 或 all。')
    if terms:
        operator = ' AND ' if mode == 'all' else ' OR '
        clauses.append('(' + operator.join('instr(p.search_text, ?) > 0' for _ in terms) + ')')
        args.extend(terms)
    for key in ('pi', 'institution', 'project_type', 'approval_no'):
        value = clean(filters.get(key))
        if value:
            clauses.append(f'p.{key} = ?')
            args.append(value.upper() if key == 'approval_no' else value)
    code = clean(filters.get('code')).upper()
    if code:
        if not re.fullmatch(r'[A-Z][0-9]{0,8}', code):
            raise ValueError('申请代码前缀应为字母加数字，例如 H 或 H10。')
        clauses.append("instr(';' || p.code, ?) > 0")
        args.append(';' + code)
    for boundary, operator in ((minimum, '>='), (maximum, '<=')):
        if boundary is not None:
            clauses.append(f'p.{year_column} {operator} ?')
            args.append(boundary)

    team = clean(filters.get('team'))
    team_columns = "NULL AS team_status, NULL AS team_evidence"
    if team:
        team_columns = "CASE WHEN d.status = 'confirmed' THEN 'confirmed' ELSE 'candidate' END AS team_status, coalesce(d.evidence, m.evidence) AS team_evidence"
        team_filter = "d.status = 'confirmed'"
        if clean(filters.get('include_candidates')) in ('1', 'true'):
            team_filter += ' OR (d.status IS NULL AND m.team IS NOT NULL)'
        clauses.append(f'({team_filter})')
    team_joins = '''
        LEFT JOIN decisions d ON d.team=? AND d.approval_no=p.approval_no
        LEFT JOIN members m ON m.team=? AND m.pi=p.pi AND m.institution=p.institution
    ''' if team else ''
    source_clause = 'WHERE r.source_id = ?' if source else ''
    filters_clause = 'AND ' + ' AND '.join(clauses) if clauses else ''
    query = f'''
        WITH ranked AS (
            SELECT r.*, s.label AS source, s.url AS source_url,
                   row_number() OVER (PARTITION BY r.approval_no ORDER BY s.priority DESC, s.id DESC) AS choice
            FROM records r JOIN datasets s ON s.id=r.source_id {source_clause}
        )
        SELECT {','.join('p.' + field for field in PROJECT_FIELDS)}, p.source_id,p.source,p.source_url,
               {team_columns} FROM ranked p {team_joins}
        WHERE p.choice=1 {filters_clause}
    '''
    leading = ([source] if source else []) + ([team, team] if team else [])
    return query, [*leading, *args], year_column


def search(filters, db_path=DEFAULT_DB, include_all=False):
    sql, args, year_column = matching_sql(filters)
    limit = optional_int(filters, 'limit', 1, 500, 30)
    page = optional_int(filters, 'page', 1, 100000, 1)
    with database(db_path) as connection:
        connection.execute('BEGIN')
        connection.execute(f'CREATE TEMP TABLE matches AS {sql}', args)
        rows = connection.execute(f'''
            SELECT * FROM matches ORDER BY {year_column} DESC, approval_no
            {'' if include_all else 'LIMIT ? OFFSET ?'}
        ''', [] if include_all else [limit, (page - 1) * limit]).fetchall()
        if include_all:
            return [dict(row) for row in rows]
        count = connection.execute(f'''
            SELECT count(*) total,count({year_column}) known_years,count(code) known_codes,
                   count(funding_wan) known_funding,round(sum(funding_wan), 2) known_funding_wan
            FROM matches
        ''').fetchone()
        groups = {}
        for key, field, order in (
            ('years', year_column, 'item'), ('institutions', 'institution', 'n DESC, item'),
            ('types', 'project_type', 'n DESC, item'), ('people', 'pi', 'n DESC, item'),
        ):
            person = field == 'pi'
            institution = ', institution' if person else ''
            groups[key] = [dict(row) for row in connection.execute(f'''
                SELECT {field} AS item{institution}, count(*) AS n FROM matches
                WHERE {field} IS NOT NULL GROUP BY {field}{institution}
                ORDER BY {order} {'' if key == 'years' else 'LIMIT 12'}
            ''')]
    return {'summary': dict(count), 'groups': groups, 'records': [dict(row) for row in rows],
            'page': page, 'limit': limit, 'year_basis': 'approval' if year_column == 'year' else 'start_year'}


def spreadsheet_cell(value):
    if isinstance(value, str) and value.lstrip().startswith(('=', '+', '-', '@')):
        return "'" + value
    return value


def csv_export(filters, db_path=DEFAULT_DB):
    rows = search(filters, db_path, include_all=True)
    stream = io.StringIO(newline='')
    writer = csv.writer(stream)
    writer.writerow([*EXPORT_LABELS, '课题组核实状态', '课题组核实依据'])
    for row in rows:
        writer.writerow([spreadsheet_cell(row[key]) for key in (*PROJECT_FIELDS, 'source', 'team_status', 'team_evidence')])
    return '\ufeff' + stream.getvalue()


def team_entries(db_path=DEFAULT_DB):
    with database(db_path) as connection:
        return {'teams': [row[0] for row in connection.execute('SELECT name FROM teams ORDER BY name')],
                'members': [dict(row) for row in connection.execute('SELECT * FROM members ORDER BY team,pi,institution')],
                'decisions': [dict(row) for row in connection.execute('SELECT * FROM decisions ORDER BY team,approval_no')]}


def record_team(action, values, db_path=DEFAULT_DB):
    team = clean(values.get('team'))
    evidence = clean(values.get('evidence'))
    if not team or len(team) > 100 or not evidence or len(evidence) > 2000:
        raise ValueError('请填写课题组名称及公开核对依据。')
    with database(db_path) as connection:
        connection.execute('INSERT OR IGNORE INTO teams(name) VALUES(?)', (team,))
        if action == 'member':
            pi, institution = clean(values.get('pi')), clean(values.get('institution'))
            if not pi or not institution:
                raise ValueError('请填写成员姓名和项目记录中的依托单位。')
            connection.execute('''
                INSERT INTO members VALUES(?,?,?,?)
                ON CONFLICT(team,pi,institution) DO UPDATE SET evidence=excluded.evidence
            ''', (team, pi, institution, evidence))
        elif action in ('confirmed', 'excluded'):
            approval_no = clean(values.get('approval_no')).upper()
            if not connection.execute('SELECT 1 FROM records WHERE approval_no=?', (approval_no,)).fetchone():
                raise ValueError('请填写已入库的项目批准号。')
            connection.execute('''
                INSERT INTO decisions VALUES(?,?,?,?)
                ON CONFLICT(team,approval_no) DO UPDATE SET status=excluded.status,evidence=excluded.evidence
            ''', (team, approval_no, action, evidence))
        else:
            raise ValueError('请选择登记成员、确认项目或排除项目。')
    return team_entries(db_path)


@lru_cache(maxsize=1)
def upstream_grouping():
    script = ROOT / 'upstreams/nsfc-disam/export_json.py'
    if not script.is_file():
        raise ValueError('缺少上游 NSFC-disam 源码。可使用项目查询中的负责人和依托单位筛选。')
    return runpy.run_path(str(script))['preprocess_projects']


def person_candidates(name, filters, db_path=DEFAULT_DB):
    name = clean(name)
    if not name:
        raise ValueError('请输入负责人全名。')
    rows = search({**filters, 'pi': name}, db_path, include_all=True)
    by_name = upstream_grouping()([{**row, 'name': row['pi']} for row in rows])
    counts = Counter(row['institution'] for row in by_name.get(name, []))
    return {'name': name, 'total': len(rows), 'candidates': [
        {'institution': institution, 'n': count} for institution, count in counts.most_common()
    ]}
