import json,subprocess,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class AzureGrafanaBoundary(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.config=json.loads(subprocess.check_output(['docker','compose','-f',str(ROOT/'azure/compose.yml'),'config','--format','json']))
 def test_no_host_ports_privileges_or_socket(self):
  for service in self.config['services'].values():
   self.assertFalse(service.get('ports'));self.assertFalse(service.get('privileged',False))
   self.assertNotIn('/var/run/docker.sock',json.dumps(service));self.assertNotEqual('host',service.get('pid'))
 def test_bounded_memory_and_metrics_retention(self):
  self.assertEqual(704*2**20,sum(int(s['mem_limit']) for s in self.config['services'].values()))
  flags=self.config['services']['prometheus']['command']
  self.assertIn('--storage.tsdb.retention.time=7d',flags);self.assertIn('--storage.tsdb.retention.size=512MB',flags)
 def test_only_grafana_and_prometheus_on_edge_no_database_network(self):
  # Prometheus joins edge solely to scrape the DN backend (HDT-274). The exporter stays internal.
  for name,service in self.config['services'].items():
   self.assertEqual(name in {'grafana','prometheus'},'edge' in service['networks'])
  self.assertEqual({'edge','monitoring'},set(self.config['networks']))
 def test_local_alerts_use_verified_smtp_and_secret_files(self):
  env=self.config['services']['grafana']['environment']
  self.assertEqual('true',env['GF_UNIFIED_ALERTING_ENABLED'])
  self.assertEqual('MandatoryStartTLS',env['GF_SMTP_STARTTLS_POLICY'])
  self.assertEqual('false',env['GF_SMTP_SKIP_VERIFY'])
  self.assertNotIn('GF_SMTP_PASSWORD',env)
  self.assertEqual('/run/secrets/smtp-password',env['GF_SMTP_PASSWORD__FILE'])
  self.assertEqual('false',env['GF_AUTH_ANONYMOUS_ENABLED'])
 def test_exporter_only_reads_prepared_textfiles(self):
  service=self.config['services']['metrics']
  self.assertIn('--collector.disable-defaults',service['command'])
  self.assertEqual(1,len(service['volumes']))
  self.assertTrue(service['volumes'][0]['read_only'])
 def test_dn_server_is_scraped_privately_under_the_labels_dashboards_and_alerts_use(self):
  text=(ROOT/'azure/prometheus/prometheus.yml').read_text()
  job=text.split('job_name: spring-services')[1]
  self.assertIn('targets: [ecosystem-dn-backend-prod:8080]',job)
  self.assertIn('metrics_path: /actuator/prometheus',job)
  self.assertIn('service: dn-server',job);self.assertIn('environment: production',job)
  self.assertNotIn('https',job)
if __name__=='__main__':unittest.main()
