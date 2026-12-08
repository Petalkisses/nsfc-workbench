import csv
import io
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from nsfc_data import ROOT, initialize, load_dataset, seed_history
from nsfc_search import csv_export, person_candidates, search
from workbench import create_app


class WorkbenchIntegration(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.db = self.folder / 'analytics.sqlite3'
        initialize(self.db)

    def test_historical_sample_keeps_approval_and_start_year_separate(self):
        source = seed_history(self.db)
        self.assertEqual((source['accepted'], source['rejected']), (17925, 1))
        self.assertTrue(seed_history(self.db)['reused'])
        filters = {'q': '非线性', 'institution': '吉林大学'}
        data = search({**filters, 'year_basis': 'start'}, self.db)
        self.assertEqual(data['summary']['total'], 6)
        self.assertEqual(data['summary']['known_years'], 6)
        self.assertEqual([(group['item'], group['n']) for group in data['groups']['types']],
                         [('面上项目', 5), ('青年科学基金项目', 1)])
        self.assertEqual(search({**filters, 'from': '2000'}, self.db)['summary']['total'], 0)
        self.assertEqual(len(list(csv.reader(io.StringIO(csv_export(filters, self.db))))), 7)

    def test_same_grant_from_dms_and_suqingdong_can_be_reviewed_and_deduplicated(self):
        dms = self.folder / 'nsfc.db'
        native_model = ROOT / 'upstreams/nsfc-dms/backend/models.py'
        payload = {'title': '本地导入集成验证', 'approval_number': 'TEST20250001', 'application_code': 'H1001',
                   'leader': '验证甲', 'unit': '验证大学', 'start_date': '2025-01-01', 'end_date': '2026-01-01',
                   'abstract': '', 'conclusion_abstract': '', 'funding': 15, 'url': 'https://example.org/dms'}
        subprocess.run([sys.executable, '-X', 'utf8', '-c',
                        'import json,sys,runpy; m=runpy.run_path(sys.argv[1]); m["init_db"](); m["create_project"](json.loads(sys.argv[2]))',
                        str(native_model), json.dumps(payload)], cwd=self.folder, check=True)
        staging = load_dataset(dms, 'DMS fixture', db_path=self.db)
        upstream = self.folder / 'upstream.sqlite3'
        with closing(sqlite3.connect(upstream)) as connection, connection:
            connection.execute('CREATE TABLE project(project_id,title,subject_code,person,institution,approval_year,money,keyword,abstract_en)')
            connection.execute('INSERT INTO project VALUES(?,?,?,?,?,?,?,?,?)',
                               ('TEST20250001', '抑郁情绪统计验证', 'H1001', '验证甲', '验证大学', 2025, 20000, '情绪调节', 'Mood research'))
        imported = load_dataset(upstream, 'Second fixture', priority=20, funding_unit='yuan', db_path=self.db)
        query = {'q': 'Mood,抑郁', 'mode': 'all', 'code': 'H10', 'from': '2025', 'to': '2025'}
        record, = search(query, self.db)['records']
        self.assertEqual((record['source_id'], record['funding_wan']), (imported['id'], 2))
        self.assertEqual(search({'approval_no': 'TEST20250001'}, self.db)['summary']['total'], 1)
        first = search({'source': staging['id'], 'approval_no': 'TEST20250001'}, self.db)['records'][0]
        self.assertEqual(first['funding_wan'], 15)
        self.assertEqual(person_candidates('验证甲', {}, self.db)['candidates'], [{'institution': '验证大学', 'n': 1}])

        client = create_app(self.db).test_client()
        self.assertEqual(client.get('/api/health').json['sources'], 2)
        self.assertEqual(client.get('/api/projects?from=2025&to=2020').status_code, 400)
        headers = {'X-NSFC-Local': '1'}
        member = {'team': '测试团队', 'pi': '验证甲', 'institution': '验证大学', 'evidence': 'fixture', 'action': 'member'}
        self.assertEqual(client.post('/api/teams', json=member).status_code, 403)
        self.assertEqual(client.post('/api/teams', json=member, headers=headers).status_code, 200)
        self.assertEqual(search({'team': '测试团队'}, self.db)['summary']['total'], 0)
        candidates = search({'team': '测试团队', 'source': staging['id'], 'include_candidates': '1'}, self.db)
        self.assertEqual(candidates['records'][0]['team_status'], 'candidate')
        for action in ('confirmed', 'excluded'):
            decision = {'team': '测试团队', 'approval_no': 'TEST20250001', 'evidence': 'fixture', 'action': action}
            self.assertEqual(client.post('/api/teams', json=decision, headers=headers).status_code, 200)
            self.assertEqual(search({'team': '测试团队', 'include_candidates': '1'}, self.db)['summary']['total'],
                             1 if action == 'confirmed' else 0)

    def test_import_api(self):
        client = create_app(self.db).test_client()
        file = io.BytesIO('项目批准号,项目名称,批准年度\nTEST20250002,临时验证项目,2025\n'.encode())
        response = client.post('/api/import', data={'file': (file, 'sample.csv'), 'label': 'Upload fixture'},
                               headers={'X-NSFC-Local': '1'})
        self.assertEqual(response.status_code, 200, response.json)
        self.assertEqual(search({'approval_no': 'TEST20250002'}, self.db)['summary']['total'], 1)


if __name__ == '__main__':
    unittest.main()
