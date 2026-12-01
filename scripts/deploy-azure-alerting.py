"""Explicit operator deployment on existing monitoring host; JSON secrets via stdin only."""
import base64,copy,hashlib,json,os,smtplib,ssl,subprocess,sys,time
from pathlib import Path
from datetime import datetime,timezone
from urllib.request import Request,urlopen,build_opener,HTTPRedirectHandler
from urllib.parse import urlencode

ROOT=Path('/opt/hanmaum-service-observability')
STATE=Path('/var/lib/hanmaum-observability/azure-alerting-20261123')

def command(args,env=None):
    r=subprocess.run(args,capture_output=True,text=True,env=env,timeout=180)
    if r.returncode:raise RuntimeError('Operator command failed: '+args[0])
    return r.stdout.strip()

def inspect(name):return json.loads(command(['docker','inspect',name]))[0]
def base(name,port):return 'http://'+next(iter(inspect(name)['NetworkSettings']['Networks'].values()))['IPAddress']+':'+str(port)

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None


def azure_policy(original):
    policy=copy.deepcopy(original);policy.pop('provenance',None)
    selectors=[['monitoring_scope','=','azure-prod-infra'],['location','=','azure'],['environment','=','production']]
    retained=[r for r in policy.get('routes',[]) if r.get('object_matchers')!=selectors]
    common={'object_matchers':selectors,'group_by':['grafana_folder','alertname','instance','mountpoint','container'],'group_wait':'30s','group_interval':'5m','repeat_interval':'12h'}
    policy['routes']=[{**common,'receiver':'Discord Hanmaum DEV','continue':True},{**common,'receiver':'Azure PROD Mail','continue':False},*retained]
    return policy


def main():
    os.umask(0o077)
    if os.geteuid()!=0:raise RuntimeError('Root required')
    payload=json.load(sys.stdin);smtp=payload['smtp'];reader=payload['reader']
    assert smtp['host']=='smtp.gmail.com' and smtp['port']==587 and smtp['user']==smtp['from_address']==smtp['recipient']=='hanmaum.dev@gmail.com'
    STATE.mkdir(mode=0o700,parents=True,exist_ok=True)
    with smtplib.SMTP(smtp['host'],smtp['port'],timeout=20) as client:
        client.ehlo();client.starttls(context=ssl.create_default_context());client.ehlo();client.login(smtp['user'],smtp['password'])
    # Prove the source restriction and authentication before touching Prometheus.
    auth=base64.b64encode((reader['username']+':'+reader['password']).encode()).decode()
    with urlopen(Request('https://api.prod.ldn-hanmaum.de/_monitoring/azure-prod',headers={'Authorization':'Basic '+auth}),timeout=20) as response:
        metrics=response.read(65536).decode();assert 'hanmaum_prod_collection_success 1' in metrics
    private=ROOT/'prometheus/targets/private';private.mkdir(mode=0o700,exist_ok=True);os.chown(private,65534,65534)
    password=private/'azure-prod.password';password.write_text(reader['password']);os.chown(password,65534,65534);password.chmod(0o400)
    config=ROOT/'prometheus/prometheus.yml';old=config.read_bytes()
    if hashlib.sha256(old).hexdigest()!=payload['prometheus_before_sha256'] and old.decode()!=payload['prometheus_candidate']:raise RuntimeError('Prometheus source drift; no overwrite')
    if not (STATE/'prometheus.before.yml').exists():(STATE/'prometheus.before.yml').write_bytes(old)
    candidate=ROOT/'prometheus/targets/azure-prod-candidate.yml';candidate.write_text(payload['prometheus_candidate']);os.chown(candidate,65534,65534);candidate.chmod(0o400)
    command(['docker','exec','hanmaum-prometheus','promtool','check','config','/etc/prometheus/targets/azure-prod-candidate.yml'])
    # Existing bind mount is a file: preserve its inode so HUP reads the new bytes.
    with config.open('w') as output:output.write(payload['prometheus_candidate']);output.flush();os.fsync(output.fileno())
    command(['docker','kill','--signal=SIGHUP','hanmaum-prometheus'])
    for _ in range(30):
        with urlopen(base('hanmaum-prometheus',9090)+'/api/v1/targets',timeout=10) as response:targets=json.loads(response.read())['data']['activeTargets']
        azure=[t for t in targets if t['labels'].get('job')=='azure-prod']
        if len(azure)==1 and azure[0]['health']=='up':break
        time.sleep(3)
    else:raise RuntimeError('New Azure target not healthy; original targets retained')
    candidate.unlink()
    grafana=inspect('hanmaum-grafana');old_volume=next(m['Name'] for m in grafana['Mounts'] if m['Destination']=='/var/lib/grafana')
    old_env=dict(value.split('=',1) for value in grafana['Config']['Env'] if '=' in value)
    admin=base64.b64encode((old_env['GF_SECURITY_ADMIN_USER']+':'+old_env['GF_SECURITY_ADMIN_PASSWORD']).encode()).decode()
    def api(path,method='GET',data=None):
        headers={'Authorization':'Basic '+admin,'Content-Type':'application/json','X-Disable-Provenance':'true','Host':old_env['GF_SERVER_DOMAIN']}
        req=Request(base('hanmaum-grafana',3000)+path,method=method,headers=headers,data=json.dumps(data).encode() if data is not None else None)
        with build_opener(NoRedirect()).open(req,timeout=30) as response:
            raw=response.read();return json.loads(raw) if raw else None
    before_rules={v['uid'] for v in api('/api/v1/provisioning/alert-rules')}
    if not (STATE/'rules.before.json').exists():(STATE/'rules.before.json').write_text(json.dumps(sorted(before_rules)))
    before_rules=set(json.loads((STATE/'rules.before.json').read_text()))
    contacts=api('/api/v1/provisioning/contact-points');assert any(x['name']=='Discord Hanmaum DEV' and x['type']=='discord' for x in contacts)
    old_policy=api('/api/v1/provisioning/policies')
    if not (STATE/'policy.before.json').exists():(STATE/'policy.before.json').write_text(json.dumps(old_policy))
    # Dedicated credential, mounted only into Grafana; never put it in compose/env output.
    secret_dir=Path('/etc/hanmaum-observability');secret_dir.mkdir(mode=0o700,exist_ok=True)
    smtp_file=secret_dir/'grafana-smtp.password'
    smtp_changed=smtp_file.exists() and smtp_file.read_text()!=smtp['password']
    smtp_file.write_text(smtp['password']);os.chown(smtp_file,472,0);smtp_file.chmod(0o400)
    overlay=ROOT/'docker-compose.smtp.yml'
    if overlay.exists() and overlay.read_text()!=payload['smtp_overlay']:raise RuntimeError('Existing SMTP overlay differs')
    overlay.write_text(payload['smtp_overlay']);overlay.chmod(0o600)
    env=os.environ.copy();env['GRAFANA_SMTP_PASSWORD_FILE']=str(smtp_file);env['DOCKER_SOCKET_GID']=str(Path('/var/run/docker.sock').stat().st_gid)
    compose=['docker','compose','--env-file',str(ROOT/'.env'),'--project-name','hanmaum-observability','-f',str(ROOT/'docker-compose.yml'),'-f',str(overlay)]
    resolved=json.loads(command(compose+['config','--format','json'],env))
    assert resolved['services']['grafana']['image']==grafana['Config']['Image']
    assert resolved['volumes']['grafana_data']['name']==old_volume
    command(compose+['up','-d','--no-deps','grafana'],env)
    # The entrypoint reads __FILE only at startup. A changed secret file alone
    # does not change Compose's service hash, so explicitly reload the process.
    if smtp_changed and inspect('hanmaum-grafana')['Id']==grafana['Id']:
        command(['docker','restart','hanmaum-grafana'])
    for _ in range(60):
        try:
            with urlopen(base('hanmaum-grafana',3000)+'/api/health',timeout=5) as response:
                if json.loads(response.read()).get('database')=='ok':break
        except Exception:pass
        time.sleep(2)
    else:raise RuntimeError('Grafana did not become healthy; inspect protected state')
    assert next(m['Name'] for m in inspect('hanmaum-grafana')['Mounts'] if m['Destination']=='/var/lib/grafana')==old_volume
    contact={'uid':'azure-prod-mail','name':'Azure PROD Mail','type':'email','disableResolveMessage':False,'settings':{'addresses':smtp['recipient'],'singleEmail':True}}
    existing=next((x for x in api('/api/v1/provisioning/contact-points') if x['uid']==contact['uid']),None)
    if existing:
        assert existing['type']=='email' and existing['name']==contact['name'];api('/api/v1/provisioning/contact-points/'+contact['uid'],'PUT',contact)
    else:api('/api/v1/provisioning/contact-points','POST',contact)
    policy=azure_policy(old_policy)
    api('/api/v1/provisioning/policies','PUT',policy)
    for name,value in payload['public_files'].items():
        path=ROOT/name
        if path.exists() and path.read_text()!=value:raise RuntimeError('Existing monitoring file differs: '+name)
        path.parent.mkdir(parents=True,exist_ok=True);path.write_text(value);path.chmod(0o644)
    api('/api/admin/provisioning/alerting/reload','POST',{})
    after=api('/api/v1/provisioning/alert-rules');after_uids={x['uid'] for x in after}
    assert before_rules<=after_uids
    azure_rules=[x for x in after if x['uid'].startswith('azure-prod-')];assert len(azure_rules)==9
    result={'success':True,'verified_utc':datetime.now(timezone.utc).isoformat(),'azure_scrape_up':True,'new_alert_rules':len(azure_rules),'existing_rules_preserved':len(before_rules),'discord_and_email_routes':True,'smtp_authenticated_from_monitoring_host':True,'grafana_volume_preserved':True,'email_recipient':smtp['recipient'],'test_delivery_pending':True}
    (STATE/'receipt.json').write_text(json.dumps(result,indent=2));print(json.dumps(result))

if __name__=='__main__':
    try:main()
    except Exception as error:
        import traceback
        if STATE.exists():
            (STATE/'deploy-error.private').write_text(traceback.format_exc())
            if hasattr(error,'read'):(STATE/'http-error.private').write_bytes(error.read())
        # Do not print HTTP payloads, response bodies or credentials.
        raise SystemExit('Monitoring deployment incomplete: '+type(error).__name__+'; inspect private host state.')
