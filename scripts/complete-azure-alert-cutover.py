"""Pause only five migrated Azure rules after successful local delivery tests."""
import base64,hashlib,json,os,subprocess
from pathlib import Path
from urllib.request import Request,build_opener,HTTPRedirectHandler
MOVED={'azure-prod-disk-warning','azure-prod-disk-critical','azure-prod-memory-high','azure-prod-backup-failed','azure-prod-backup-overdue'}
STATE=Path('/var/lib/hanmaum-observability/azure-local-alert-cutover')
SOURCE=Path('/opt/hanmaum-service-observability/grafana/provisioning/alerting/azure-prod-alerts.yml')
class NoRedirect(HTTPRedirectHandler):
 def redirect_request(self,*args,**kwargs):return None

def cutover(payload):
 os.umask(0o077);STATE.mkdir(parents=True,exist_ok=True,mode=0o700)
 assert payload['email_test_success'] is True and payload['discord_test_success'] is True
 original=SOURCE.read_bytes();assert hashlib.sha256(original).hexdigest()==payload['before_sha256'],'External source drift; no overwrite'
 grafana=json.loads(subprocess.check_output(['docker','inspect','hanmaum-grafana']))[0]
 env=dict(v.split('=',1) for v in grafana['Config']['Env'] if '=' in v)
 ip=next(iter(grafana['NetworkSettings']['Networks'].values()))['IPAddress']
 headers={'Host':env['GF_SERVER_DOMAIN'],'Authorization':'Basic '+base64.b64encode((env['GF_SECURITY_ADMIN_USER']+':'+env['GF_SECURITY_ADMIN_PASSWORD']).encode()).decode(),'Content-Type':'application/json'}
 def api(path,method='GET'):
  with build_opener(NoRedirect()).open(Request('http://'+ip+':3000'+path,headers=headers,method=method,data=b'{}' if method=='POST' else None),timeout=30) as r:
   raw=r.read();return json.loads(raw) if raw else None
 before={r['uid']:r for r in api('/api/v1/provisioning/alert-rules')}
 assert MOVED<=set(before)
 (STATE/'rules.before.json').write_text(json.dumps(before));(STATE/'azure-rules.before.yml').write_bytes(original)
 try:
  SOURCE.write_text(payload['candidate'])
  api('/api/admin/provisioning/alerting/reload','POST')
  after={r['uid']:r for r in api('/api/v1/provisioning/alert-rules')}
  assert set(before)==set(after)
  for uid,rule in after.items():
   if uid in MOVED:assert rule['isPaused'] is True
   else:
    for field in ['data','for','labels','annotations','condition','isPaused','keepFiringFor']:
     assert rule.get(field)==before[uid].get(field), 'Unrelated rule changed: '+uid
  external=[r for uid,r in after.items() if uid.startswith('azure-prod-') and not r['isPaused']]
  assert len(external)==4
 except Exception:
  SOURCE.write_bytes(original);api('/api/admin/provisioning/alerting/reload','POST');raise
 result={'migrated_external_rules_paused':5,'external_azure_safety_rules_active':4,'other_rules_preserved':len(after)-9,'container_restarts':0}
 (STATE/'receipt.json').write_text(json.dumps(result,indent=2));print(json.dumps(result))

if __name__=='__main__':
 import sys,traceback
 try:cutover(json.load(sys.stdin))
 except Exception:
  if STATE.exists():(STATE/'cutover-error.private').write_text(traceback.format_exc())
  raise SystemExit('Cutover incomplete; inspect protected diagnostics.')
