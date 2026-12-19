import copy,importlib.util,unittest
from pathlib import Path
s=importlib.util.spec_from_file_location('deploy',Path(__file__).resolve().parents[1]/'scripts/deploy-azure-alerting.py');d=importlib.util.module_from_spec(s);s.loader.exec_module(d)
class AzureRouting(unittest.TestCase):
 def test_preserves_other_routes_and_default(self):
  original={'receiver':'default-existing','group_by':['alertname'],'routes':[{'receiver':'other-team','object_matchers':[['team','=','other']]}]};before=copy.deepcopy(original);result=d.azure_policy(original)
  self.assertEqual(before,original);self.assertEqual('default-existing',result['receiver']);self.assertEqual(original['routes'],result['routes'][2:])
 def test_discord_and_email_receive_same_azure_scope(self):
  r=d.azure_policy({'receiver':'default'})['routes'];self.assertEqual(r[0]['object_matchers'],r[1]['object_matchers']);self.assertIn(['monitoring_scope','=','azure-prod-infra'],r[0]['object_matchers']);self.assertTrue(r[0]['continue']);self.assertFalse(r[1]['continue'])
 def test_reconciliation_is_idempotent(self):
  first=d.azure_policy({'receiver':'default','routes':[]});self.assertEqual(first,d.azure_policy(first));self.assertEqual(2,len(first['routes']))
 def test_grafana_mutations_never_follow_redirects(self):
  self.assertIsNone(d.NoRedirect().redirect_request(None,None,301,'moved',None,'https://example.invalid'))
if __name__=='__main__':unittest.main()
