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
 def test_only_grafana_on_edge_no_database_network(self):
  for name,service in self.config['services'].items():
   self.assertEqual(name=='grafana','edge' in service['networks'])
  self.assertEqual({'edge','monitoring'},set(self.config['networks']))
 def test_alerts_stay_external_no_second_smtp_secret(self):
  env=self.config['services']['grafana']['environment']
  self.assertEqual('false',env['GF_UNIFIED_ALERTING_ENABLED'])
  self.assertFalse(any('SMTP' in key for key in env))
  self.assertEqual('false',env['GF_AUTH_ANONYMOUS_ENABLED'])
 def test_exporter_only_reads_prepared_textfiles(self):
  service=self.config['services']['metrics']
  self.assertIn('--collector.disable-defaults',service['command'])
  self.assertEqual(1,len(service['volumes']))
  self.assertTrue(service['volumes'][0]['read_only'])
if __name__=='__main__':unittest.main()
