"""Opt-in, synthetic on-disk migration test; no production endpoints or host ports."""
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import unittest
from urllib.parse import urlencode
import uuid

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.getenv('LOKI_MIGRATION_TESTS') == '1', 'Explicit Docker migration test')
class LokiTenantMigration(unittest.TestCase):
    def test_existing_fake_tenant_survives_restart_and_prod_is_isolated(self):
        containers = []
        network = volume = None

        def docker(*args):
            result = subprocess.run(['docker', *args], capture_output=True, text=True, timeout=120)
            self.assertEqual(0, result.returncode, result.stderr)
            return result.stdout.strip()

        with tempfile.TemporaryDirectory(prefix='hdn-loki-migration-') as directory:
            path = Path(directory)
            path.chmod(0o755)
            config = (ROOT / 'loki/config.yml').read_text()
            (path / 'config.yml').write_text(config.replace('auth_enabled: true', 'auth_enabled: false'))
            (path / 'overrides.yml').write_text((ROOT / 'loki/overrides.yml').read_text())
            for file in path.iterdir():
                file.chmod(0o644)
            try:
                suffix = uuid.uuid4().hex[:12]
                network = docker('network', 'create', '--internal', 'hdn-loki-migration-' + suffix)
                volume = docker('volume', 'create', 'hdn-loki-migration-' + suffix)
                loki = docker('create', '--network', network, '--network-alias', 'loki',
                              '--memory', '512m', '-v', directory + ':/etc/loki:ro',
                              '-v', volume + ':/loki', 'grafana/loki:3.7.3',
                              '-config.file=/etc/loki/config.yml')
                containers.append(loki)
                probe = docker('create', '--network', network, '--entrypoint', '/bin/sh',
                               'caddy:2.11.4-alpine', '-c', 'sleep 600')
                containers.append(probe)
                docker('start', probe)

                def request(endpoint, tenant=None, data=None):
                    args = ['docker', 'exec', probe, 'wget', '-S', '-O', '-']
                    if tenant:
                        args += ['--header', 'X-Scope-OrgID: ' + tenant]
                    if data:
                        args += ['--header', 'Content-Type: application/json', '--post-data', json.dumps(data)]
                    result = subprocess.run(args + ['http://loki:3100' + endpoint],
                                            capture_output=True, text=True, timeout=15)
                    codes = re.findall(r'HTTP/\S+ (\d{3})', result.stderr)
                    return int(codes[-1]) if codes else 0, result.stdout

                def ready():
                    for _ in range(60):
                        if request('/ready')[0] == 200:
                            return
                        time.sleep(1)
                    self.fail('Isolated Loki failed readiness')

                def payload(check):
                    event = json.dumps({'request_id': suffix, 'message': 'Synthetic safe canary'})
                    return {'streams': [{'stream': {'check': check}, 'values': [[str(time.time_ns()), event]]}]}

                def query(check, tenant):
                    endpoint = '/loki/api/v1/query_range?' + urlencode({'query': '{check="' + check + '"}'})
                    status, body = request(endpoint, tenant)
                    self.assertEqual(200, status, body)
                    return json.loads(body)['data']['result']

                docker('start', loki)
                ready()
                self.assertEqual(204, request('/loki/api/v1/push', data=payload('legacy'))[0])
                self.assertTrue(query('legacy', None))
                # Stop gracefully so chunks/WAL are persisted; retain the exact volume.
                docker('stop', '--time', '30', loki)
                (path / 'config.yml').write_text(config)
                docker('start', loki)
                ready()
                self.assertEqual(401, request('/loki/api/v1/labels')[0])
                self.assertTrue(query('legacy', 'fake'))
                self.assertEqual([], query('legacy', 'azure-prod'))
                self.assertEqual(204, request('/loki/api/v1/push', 'azure-prod', payload('prod'))[0])
                self.assertTrue(query('prod', 'azure-prod'))
                self.assertEqual([], query('prod', 'fake'))
                # Prove the override is active on the running tenant, not just valid YAML.
                excessive = payload('excess')
                excessive['streams'][0]['stream'].update(service_name='test', a='1', b='2', c='3', d='4')
                self.assertEqual(400, request('/loki/api/v1/push', 'azure-prod', excessive)[0])
                self.assertEqual(204, request('/loki/api/v1/push', 'fake', excessive)[0])
                self.assertRegex(request('/config', 'azure-prod')[1], r'retention_enabled: true')

                dashboard = json.loads((ROOT / 'azure/grafana/dashboards/backend-errors.json').read_text())
                labels = dict(service_name='dn-backend', environment='production', location='azure')
                event = dict(request_id=suffix, exception_type='java.io.IOException',
                             http_status=503, http_method='GET', route_template='/test')
                stream = dict(stream=labels, values=[[str(time.time_ns()), json.dumps(event)]])
                self.assertEqual(204, request('/loki/api/v1/push', 'azure-prod', {'streams':[stream]})[0])
                for panel in dashboard['panels']:
                    if panel.get('datasource', {}).get('uid') != 'loki-prod':
                        continue
                    target = panel['targets'][0]
                    route = 'query' if target['queryType'] == 'instant' else 'query_range'
                    for value in (suffix, '', r'"\ |~ ".*'):
                        expr = target['expr'].replace('${request_id:json}', json.dumps(value)).replace('$__range', '5m')
                        status, body = request('/loki/api/v1/' + route + '?' + urlencode({'query':expr}), 'azure-prod')
                        self.assertEqual(200, status, body)
                        self.assertEqual(value in (suffix, ''), bool(json.loads(body)['data']['result']), expr)
            finally:
                for identifier in reversed(containers):
                    subprocess.run(['docker', 'rm', '-f', identifier], capture_output=True)
                if volume:
                    subprocess.run(['docker', 'volume', 'rm', volume], capture_output=True)
                if network:
                    subprocess.run(['docker', 'network', 'rm', network], capture_output=True)
