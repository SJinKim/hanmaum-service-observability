import importlib.util
import json
from pathlib import Path
import unittest
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('ds',ROOT/'scripts/render_loki_datasource.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

class BackendErrorConfiguration(unittest.TestCase):
    def test_reader_credential_stays_in_server_side_secure_settings(self):
        fixture='synthetic-reader-value-'+'x'*30
        ds=m.render(fixture)['datasources'][0]
        self.assertEqual('loki-prod',ds['uid']);self.assertEqual('azure-prod-reader',ds['basicAuthUser'])
        self.assertTrue(ds['basicAuth']);self.assertFalse(ds['editable'])
        self.assertEqual(fixture,ds['secureJsonData']['basicAuthPassword'])
        self.assertNotIn(fixture,json.dumps({k:v for k,v in ds.items() if k!='secureJsonData'}))
        self.assertEqual('https://grafana.st.hanmaum.de/azure-prod-logs',ds['url'])
    def test_weak_reader_credential_is_rejected(self):
        for value in ['',None,'shared']:
            with self.assertRaises(ValueError):m.render(value)
    def test_legacy_tenant_and_separate_short_prod_retention_are_explicit(self):
        self.assertIn('auth_enabled: true',(ROOT/'loki/config.yml').read_text())
        self.assertIn('retention_period: 720h',(ROOT/'loki/config.yml').read_text())
        override=(ROOT/'loki/overrides.yml').read_text();self.assertIn('azure-prod:',override);self.assertIn('retention_period: 168h',override);self.assertNotIn('fake:',override)
        self.assertIn('tenant_id = "fake"',(ROOT/'alloy/config.alloy').read_text())
        self.assertIn('httpHeaderValue1: fake',(ROOT/'grafana/provisioning/datasources/datasources.yml').read_text())
    def test_loki_is_not_exposed_to_application_proxy_network(self):
        config=json.loads(__import__('subprocess').check_output(['docker','compose','--env-file',str(ROOT/'.env.example'),'-f',str(ROOT/'docker-compose.yml'),'config','--format','json']))
        self.assertEqual({'monitoring-internal','loki-gateway'},set(config['services']['loki']['networks']))
        self.assertFalse(config['services']['loki'].get('ports'));self.assertTrue(config['networks']['loki-gateway']['internal'])
    def test_dashboard_only_queries_safe_prod_logs_and_has_pipeline_context(self):
        dashboard=json.loads((ROOT/'azure/grafana/dashboards/backend-errors.json').read_text())
        logs=next(p for p in dashboard['panels'] if p['type']=='logs')
        self.assertEqual('loki-prod',logs['datasource']['uid'])
        self.assertIn('location="azure"',logs['targets'][0]['expr']);self.assertIn('${request_id:json}',logs['targets'][0]['expr'])
        self.assertTrue(any('shipping_success' in t.get('expr','') for p in dashboard['panels'] for t in p.get('targets',[])))
    def test_source_controlled_runtime_mountpoint_contains_no_credentials(self):
        placeholder=(ROOT/'azure/grafana/provisioning/datasources/loki.runtime.yaml').read_text()
        self.assertIn('datasources: []',placeholder);self.assertNotIn('basicAuthPassword',placeholder)
        compose=(ROOT/'azure/compose.yml').read_text()
        self.assertIn('/etc/hanmaum-observability-azure/loki-datasource.json',compose)
        self.assertNotIn('LOKI_PROD_PASSWORD=',compose)

if __name__=='__main__':unittest.main()
