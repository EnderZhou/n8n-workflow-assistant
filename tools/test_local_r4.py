"""local-r4: portable endpoint guards and paired-positive evidence validation."""
import argparse
import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from test_local_r3 import main as r3_checks
from test_local_r2 import fixture

ROOT=Path(__file__).resolve().parent.parent
SKILL=ROOT/'skill/n8n-workflow-assistant'
NODE=os.environ.get('N8N_SKILL_NODE') or shutil.which('node')


def main(evidence=None):
    tests=[]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        root=Path(evidence) if evidence else Path(tmp)
        if evidence and root.exists() and any(root.iterdir()):raise ValueError('Preserve previous evidence')
        root.mkdir(parents=True,exist_ok=True)
        def save(name,data):p=root/name;p.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8');return p
        def run(label,args,expected=0):
            p=subprocess.run(args,capture_output=True,text=True,encoding='utf-8',timeout=90)
            report=root/(label+'.stdout.json');report.write_text(p.stdout,encoding='utf-8');(root/(label+'.stderr.txt')).write_text(p.stderr,encoding='utf-8')
            assert p.returncode==expected,(label,p.stdout,p.stderr)
            tests.append(label);return json.loads(p.stdout),report
        # Capture existing positive/mutant reports with the new provenance fields.
        r3_dir=root/'r3-fixtures'
        p=subprocess.run([sys.executable,str(ROOT/'tools/test_local_r3.py'),'--evidence',str(r3_dir)],capture_output=True,text=True,encoding='utf-8',timeout=90)
        assert p.returncode==0,p.stdout+p.stderr
        source=r3_dir/'configured/configured-workflow.json'
        main_case=r3_dir/'configured-success-error-cases.json'
        original=json.loads((r3_dir/'mutation-evidence.json').read_text(encoding='utf-8'))
        def evidence_check(label,spec,expected=1,issue=None):
            data,_=run(label,[sys.executable,str(SKILL/'scripts/check_mutation_evidence.py'),str(save(label+'.manifest.json',spec))],expected)
            if issue:assert issue in data['mutations'][0]['issues'],data
        evidence_check('accept-matching-positive-and-mutant',original,0)
        different=json.loads(main_case.read_text(encoding='utf-8'));different['cases'][0]['id']='other-oracle-id'
        _,other_report=run('different-contract-positive',[NODE,str(SKILL/'scripts/run_graph_contract.mjs'),str(source),str(save('different-contract.json',different))])
        wrong=copy.deepcopy(original);wrong['mutations'][0]['positive']={'workflow':str(source),'report':str(other_report),'exit_code':0}
        evidence_check('reject-different-positive-contract',wrong,issue='paired_contract_sha256_mismatch')
        missing=json.loads(main_case.read_text(encoding='utf-8'));missing['cases'][1]['http_mocks']={}
        _,failed_report=run('positive-missing-normal-http-mock',[NODE,str(SKILL/'scripts/run_graph_contract.mjs'),str(source),str(save('missing-positive-mock.json',missing))],1)
        bad=copy.deepcopy(original);bad['mutations'][0]['positive']={'workflow':str(source),'report':str(failed_report),'exit_code':1}
        evidence_check('reject-failed-paired-positive',bad,issue='paired_positive_not_passed')
        good_report=json.loads(Path(original['positive']['report']).read_text(encoding='utf-8'))
        for field in ['tool_sha256','toolset_sha256']:
            changed=copy.deepcopy(good_report);changed[field]='f'*64
            bad=copy.deepcopy(original);bad['mutations'][0]['positive']={'workflow':str(source),'report':str(save(field+'-changed.json',changed)),'exit_code':0}
            evidence_check('reject-'+field+'-drift',bad,issue='paired_'+field+'_mismatch')
        # Portable URL helper is executed as Code; no network or global URL dependency.
        helper=(SKILL/'assets/http-url-syntax.js').read_text(encoding='utf-8')
        w={'nodes':[{'id':'start','name':'Start','type':'n8n-nodes-base.webhook','typeVersion':2.1,'parameters':{}},
                    {'id':'gate','name':'Gate','type':'n8n-nodes-base.code','typeVersion':2,'parameters':{'jsCode':helper+"\nconst valid=endpointSyntaxValid($input.first().json.body.url);return [{json:{valid,httpStatus:valid?200:503}}];"}},
                    {'id':'response','name':'Respond','type':'n8n-nodes-base.respondToWebhook','typeVersion':1.4,'parameters':{'respondWith':'json','responseBody':'={{ $json }}','options':{'responseCode':'={{ $json.httpStatus }}'}}}],
           'connections':{'Start':{'main':[[{'node':'Gate','type':'main','index':0}]]},'Gate':{'main':[[{'node':'Respond','type':'main','index':0}]]}}}
        valid=['http://localhost','http://10.1.2.3:8080/query','https://api.internal/query?x=1','https://api.example.invalid:443/a','http://[::1]:8080','https://[2001:db8::1]/q','http://[::ffff:192.0.2.1]/']
        invalid=['','https://','https://???','https://:443','https://api.example.invalid:99999','https://api.example.invalid:0','https://api.example.invalid:','https://user:pass@api.example.invalid','ftp://api.internal','https://a b/','http://999.1.2.3','http://[1:2:3]/','http://[1::2::3]/']
        cases=[{'id':str(i),'trigger':'Start','input':[{'json':{'body':{'url':url}}}],'expected':{'valid':good},'expected_status':200 if good else 503,'expected_http_nodes':[]} for i,(url,good) in enumerate([(x,True) for x in valid]+[(x,False) for x in invalid])]
        data,_=run('portable-url-syntax-cases',[NODE,str(SKILL/'scripts/run_graph_contract.mjs'),str(save('url.workflow.json',w)),str(save('url.cases.json',{'schema_version':1,'cases':cases}))])
        assert len(data['cases'])==20 and data['passed']
        w=fixture()
        examples=['AAA:BB:CC:DD:EE:FF','AA:BBB:CC:DD:EE:FF','AA:BB:CC:DD:EE:FF:0']
        cases=[{'id':str(i),'trigger':'Webhook','input':[{'json':{'body':{'input':text}}}],'expected':{'status':'invalid','targets':[],'invalid':[{'value':text}]},'expected_status':400,'expected_http_nodes':[]} for i,text in enumerate(examples)]
        data,_=run('full-variable-group-mac-tokens',[NODE,str(SKILL/'scripts/run_graph_contract.mjs'),str(save('mac.workflow.json',w)),str(save('mac.cases.json',{'schema_version':1,'cases':cases}))])
        assert data['passed']
        print(json.dumps({'passed':len(tests),'url_cases':len(valid)+len(invalid),'mac_cases':len(examples),'tests':tests,'live_calls':False,'scope':'synthetic portable URL helper and paired evidence tests only'},ensure_ascii=False,indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--evidence',type=Path);main(p.parse_args().evidence)
