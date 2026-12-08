import argparse
import json
import sqlite3
import sys
import tempfile
from pathlib import Path
from zipfile import BadZipFile

from click import ClickException
from flask import Flask, Response, jsonify, render_template, request
from openpyxl.utils.exceptions import InvalidFileException
from waitress import serve

from nsfc_data import (DEFAULT_DB, DMS_DB, DMS_URL, HISTORICAL_ZIP, initialize,
                       initialize_dms_storage, list_sources, load_dataset, seed_example, seed_history)
from nsfc_search import csv_export, optional_int, person_candidates, record_team, search, team_entries


DATA_ERRORS = (ValueError, OSError, sqlite3.Error, BadZipFile, InvalidFileException)


def create_app(db_path=DEFAULT_DB):
    app = Flask(__name__)
    app.config.update(MAX_CONTENT_LENGTH=64 * 1024**2, TRUSTED_HOSTS=['127.0.0.1', 'localhost'])
    app.json.ensure_ascii = False

    @app.after_request
    def headers(response):
        response.headers['Content-Security-Policy'] = "default-src 'self'; style-src 'self'; script-src 'self'; frame-ancestors 'none'"
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Cache-Control'] = 'no-store'
        return response

    @app.errorhandler(413)
    def too_large(_):
        return jsonify(error='网页导入上限为 64 MB，更大的文件可用命令行导入。'), 413

    def result(action):
        try:
            return jsonify(action())
        except DATA_ERRORS as error:
            return jsonify(error=str(error)), 400

    @app.get('/')
    def home():
        return render_template('index.html')

    @app.get('/api/health')
    def health():
        return result(lambda: {'app': 'nsfc-workbench', 'status': 'ok', 'sources': len(list_sources(db_path))})

    @app.get('/api/sources')
    def sources():
        return result(lambda: list_sources(db_path))

    @app.get('/api/projects')
    def projects():
        return result(lambda: search(request.args, db_path))

    @app.get('/api/people')
    def people():
        return result(lambda: person_candidates(request.args.get('pi'), request.args, db_path))

    @app.get('/api/export.csv')
    def export():
        try:
            content = csv_export(request.args, db_path)
        except DATA_ERRORS as error:
            return jsonify(error=str(error)), 400
        return Response(content, mimetype='text/csv', headers={'Content-Disposition': 'attachment; filename=nsfc-projects.csv'})

    @app.route('/api/teams', methods=['GET', 'POST'])
    def teams():
        if request.method == 'GET':
            return result(lambda: team_entries(db_path))
        if request.headers.get('X-NSFC-Local') != '1':
            return jsonify(error='请求需要 X-NSFC-Local 标头。'), 403
        values = request.get_json(silent=True)
        if not isinstance(values, dict):
            return jsonify(error='需要 JSON 对象。'), 400
        return result(lambda: record_team(values.get('action'), values, db_path))

    @app.post('/api/import')
    def upload():
        if request.headers.get('X-NSFC-Local') != '1':
            return jsonify(error='请求需要 X-NSFC-Local 标头。'), 403
        supplied = request.files.get('file')
        if not supplied or not supplied.filename:
            return jsonify(error='请选择数据文件。'), 400

        def persist():
            suffix = Path(supplied.filename).suffix.casefold()
            if suffix not in ('.csv', '.tsv', '.zip', '.xlsx', '.sqlite', '.sqlite3', '.db'):
                raise ValueError('支持 CSV、TSV、单表 ZIP、XLSX 或 SQLite。')
            priority = optional_int(request.form, 'priority', 0, 100, 10)
            with tempfile.TemporaryDirectory(prefix='nsfc-import-') as folder:
                path = Path(folder) / ('upload' + suffix)
                supplied.save(path)
                return load_dataset(path, request.form.get('label'), request.form.get('url', ''),
                                    priority, request.form.get('funding_unit', 'wan'), db_path)

        return result(persist)

    return app


def add_filters(parser):
    parser.add_argument('--q', help='检索词用逗号分隔，默认匹配其中任意一词')
    parser.add_argument('--mode', choices=('any', 'all'), default='any')
    parser.add_argument('--institution', help='依托单位全称')
    parser.add_argument('--pi', help='负责人全名')
    parser.add_argument('--code', help='申请代码前缀')
    parser.add_argument('--project-type')
    parser.add_argument('--approval-no')
    parser.add_argument('--from', dest='from')
    parser.add_argument('--to')
    parser.add_argument('--year-basis', choices=('approval', 'start'), default='approval')
    parser.add_argument('--source', help='通过 sources 查看数据来源 ID')
    parser.add_argument('--team')
    parser.add_argument('--include-candidates', action='store_const', const='1')
    parser.add_argument('--page', default=1)
    parser.add_argument('--limit', default=30)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ['upstream-query']:
        from nsfc.bin.query import main as original_query

        try:
            original_query.main(args=argv[1:], prog_name='nsfc.cmd upstream-query', standalone_mode=False)
        except ClickException as error:
            error.show()
            return error.exit_code
        return 0
    parser = argparse.ArgumentParser(description='国自然立项数据库与分析工作台')
    parser.add_argument('--db', type=Path, default=DEFAULT_DB, help='本地 SQLite 文件路径')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('seed', help='导入 GitHub 历史样本')
    commands.add_parser('seed-example', help='导入上游附带的 2019 年 C0501 示例')
    commands.add_parser('sources', help='显示数据来源和字段覆盖')
    commands.add_parser('teams', help='查看课题组登记与核对记录')
    commands.add_parser('dms-init', help='初始化 NSFC-DMS 原生暂存库')
    commands.add_parser('dms-sync', help='将原生暂存库中的项目导入分析库')
    commands.add_parser('upstream-query', help='离线调用 suqingdong 的原始查询命令')
    launch = commands.add_parser('serve', help='启动本机 HTTP 和网页')
    launch.add_argument('--port', type=int, default=8765, choices=range(1024, 65536), metavar='端口')
    incoming = commands.add_parser('import', help='导入 CSV/TSV/ZIP/XLSX/SQLite')
    incoming.add_argument('file', type=Path)
    incoming.add_argument('--label', required=True)
    incoming.add_argument('--url', default='')
    incoming.add_argument('--priority', type=int, choices=range(101), default=10, metavar='0–100')
    incoming.add_argument('--funding-unit', choices=('wan', 'yuan'), default='wan')
    for query in ('search', 'people', 'export'):
        sub = commands.add_parser(query)
        add_filters(sub)
        if query == 'export':
            sub.add_argument('--output', type=Path, required=True)
    team = commands.add_parser('team', help='登记成员或记录项目归属')
    team.add_argument('action', choices=('member', 'confirmed', 'excluded'))
    team.add_argument('--team', required=True)
    team.add_argument('--evidence', required=True)
    team.add_argument('--pi')
    team.add_argument('--institution')
    team.add_argument('--approval-no')
    args = parser.parse_args(argv)
    db_path = args.db.resolve()

    try:
        initialize(db_path)
        if args.command == 'serve':
            if not list_sources(db_path) and HISTORICAL_ZIP.is_file():
                seed_history(db_path)
            print(f'国自然立项分析 · http://127.0.0.1:{args.port}', flush=True)
            serve(create_app(db_path), host='127.0.0.1', port=args.port)
            return 0
        if args.command == 'export':
            content = csv_export(vars(args), db_path)
            with args.output.open('x', encoding='utf-8', newline='') as stream:
                stream.write(content)
            value = {'output': str(args.output.resolve())}
        else:
            actions = {
                'seed': lambda: seed_history(db_path),
                'seed-example': lambda: seed_example(db_path),
                'sources': lambda: list_sources(db_path),
                'dms-init': initialize_dms_storage,
                'dms-sync': lambda: load_dataset(DMS_DB, 'NSFC-DMS 本地暂存库', DMS_URL, db_path=db_path),
                'import': lambda: load_dataset(args.file, args.label, args.url, args.priority, args.funding_unit, db_path),
                'search': lambda: search(vars(args), db_path),
                'people': lambda: person_candidates(args.pi, vars(args), db_path),
                'teams': lambda: team_entries(db_path),
                'team': lambda: record_team(args.action, vars(args), db_path),
            }
            value = actions[args.command]()
        print(json.dumps(value, ensure_ascii=False, indent=2))
    except DATA_ERRORS as error:
        print(str(error), file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
