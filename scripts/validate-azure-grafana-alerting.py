from pathlib import Path
import subprocess,json,time,base64
root=Path(__file__).resolve().parents[1]
(root/'build').mkdir(exist_ok=True)
contacts=root/'build/validation-contacts.yaml'
contacts.write_text(json.dumps({'apiVersion':1,'contactPoints':[{'orgId':1,'name':'Azure PROD','receivers':[{'uid':'azure-prod-mail','type':'email','settings':{'addresses':'hanmaum.dev@gmail.com','singleEmail':True}},{'uid':'azure-prod-discord','type':'discord','settings':{'url':'https://discord.com/api/webhooks/validation/validation'}}]}]}))
name=None
def run(args):
 r=subprocess.run(args,capture_output=True,text=True)
 if r.returncode:raise RuntimeError(r.stderr)
 return r.stdout
try:
 name=run(['docker','create','--network','none','--memory','384m','-e','GF_SECURITY_ADMIN_PASSWORD=validation-only','-e','GF_AUTH_ANONYMOUS_ENABLED=false','-v',str(root/'azure/grafana/provisioning')+':/etc/grafana/provisioning:ro','-v',str(contacts)+':/etc/grafana/provisioning/alerting/contacts.runtime.yaml:ro','grafana/grafana:13.1.1']).strip()
 run(['docker','start',name])
 auth=base64.b64encode(b'admin:validation-only').decode()
 def api(path):return json.loads(run(['docker','exec',name,'wget','-qO-','--header','Authorization: Basic '+auth,'http://127.0.0.1:3000'+path]))
 for _ in range(30):
  try:
   if api('/api/health')['database']=='ok':break
  except Exception:time.sleep(1)
 else:raise RuntimeError('Isolated Grafana validation did not start')
 rules=api('/api/v1/provisioning/alert-rules');assert len(rules)==5
 assert all(not r['isPaused'] and r['labels']['monitoring_scope']=='azure-prod-local' for r in rules)
 assert {r['uid'] for r in rules}=={'azure-prod-disk-warning','azure-prod-disk-critical','azure-prod-memory-high','azure-prod-backup-failed','azure-prod-backup-overdue'}
 assert {c['type'] for c in api('/api/v1/provisioning/contact-points') if c['name']=='Azure PROD'}=={'email','discord'}
 assert api('/api/v1/provisioning/policies')['receiver']=='Azure PROD'
 print('Validated 5 local Grafana rules and both contact integrations in isolated network.')
finally:
 if name:subprocess.run(['docker','rm','-f',name],capture_output=True)
