"""local-r3: real configuration copies, complete tokens, record cardinality and evidence roles."""
import argparse
import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from test_local_r2 import fixture

ROOT=Path(__file__).resolve().parent.parent
SKILL=ROOT/'skill/n8n-workflow-assistant'
NODE=os.environ.get('N8N_SKILL_NODE') or shutil.which('node')


def main(evidence=None):
    tests=[];journal=[]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        root=Path(evidence) if evidence else Path(tmp)
        if evidence and root.exists() and any(root.iterdir()):raise ValueError('Preserve previous evidence')
        root.mkdir(parents=True,exist_ok=True)
        def save(name,data):
            p=root/name;p.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8');return p
        def run(label,args,exit_code=0):
            p=subprocess.run(args,capture_output=True,text=True,encoding='utf-8',timeout=30)
            report=root/(label+'.stdout.json');report.write_text(p.stdout,encoding='utf-8');(root/(label+'.stderr.txt')).write_text(p.stderr,encoding='utf-8')
            journal.append({'id':label,'command':args,'exit_code':p.returncode});save('commands-and-exits.json',journal)
            assert p.returncode==exit_code,(label,p.returncode,p.stdout,p.stderr)
            tests.append(label);return json.loads(p.stdout),report
        def node(w,name):return next(n for n in w['nodes'] if n['name']==name)
        base=fixture()
        node(base,'Config')['parameters']['jsCode']="const apiUrl = '';\nconst contractReady = false;\nconst responseMode = 'full';\nreturn $input.all().map(i=>({json:{...i.json,config:{apiUrl,contractReady,responseMode}}}));"
        node(base,'Normalize')['parameters']['jsCode']=(SKILL/'assets/http-records-code.js').read_text(encoding='utf-8')
        source=save('unconfigured.workflow.json',base)
        spec={'schema_version':1,'constants':[{'node':'Config','name':'apiUrl','expected':'','value':'https://api.example.invalid/query'},{'node':'Config','name':'contractReady','expected':False,'value':True}]}
        specfile=save('configuration-spec.json',spec)
        cmd=[sys.executable,str(SKILL/'scripts/prepare_config_variant.py'),str(source),str(specfile),str(root/'configured')]
        report,_=run('prepare-configured-variant',cmd)
        assert report['source_sha256']!=report['variant_sha256'] and report['network_called'] is False
        configured=root/'configured/configured-workflow.json';w=json.loads(configured.read_text(encoding='utf-8'))
        assert base['connections']==w['connections'] and source.read_text(encoding='utf-8')==json.dumps(base,ensure_ascii=False,indent=2)
        run('refuse-variant-overwrite',cmd,2)
        wrong=copy.deepcopy(spec);wrong['constants'][0]['expected']='wrong'
        run('reject-wrong-source-config',[sys.executable,str(SKILL/'scripts/prepare_config_variant.py'),str(source),str(save('wrong-spec.json',wrong)),str(root/'wrong-variant')],2)
        noop=copy.deepcopy(spec);noop['constants'][0]['value']=''
        run('reject-noop-config-variant',[sys.executable,str(SKILL/'scripts/prepare_config_variant.py'),str(source),str(save('noop-spec.json',noop)),str(root/'noop-variant')],2)
        def case(name,text,expected,status=400,http=None):
            return {'id':name,'trigger':'Webhook','input':[{'json':{'body':{'input':text}}}],'expected':expected,'expected_status':status,'expected_http_nodes':list((http or {}).keys()),'http_mocks':http or {}}
        cases=[]
        invalid_ips=['12345.0.2.1','192.0.2.12345','12345678901234567890.0.2.1','192.0.2.1.7']
        for text in invalid_ips:cases.append(case('ip-whole-'+str(len(cases)),text,{'status':'invalid','targets':[],'invalid':[{'value':text,'reason':'IPv4段数或取值不合法'}]}))
        for text in ['GG:BB:CC:DD:EE:FF','AA:BB:CC:DD:EE:FF:00','AA::BB:CC:DD:EE:FF','AA:BB:CC:DD:EE','AABBCCDDEEFF0']:
            cases.append(case('mac-whole-'+str(len(cases)),text,{'status':'invalid','targets':[],'invalid':[{'value':text,'reason':'MAC格式或分隔符不合法'}]}))
        for bad in [invalid_ips[0],'GG:BB:CC:DD:EE:FF','AA:BB:CC:DD:EE:FF:00']:
            cases.append(case('ping-mixed-'+str(len(cases)),'ping 192.0.2.1 '+bad,{'status':'invalid','invalid':[{'value':bad}]}))
        cfile=save('complete-token-cases.json',{'schema_version':1,'cases':cases})
        data,_=run('complete-token-capture-and-ping-refusal',[NODE,str(SKILL/'scripts/run_graph_contract.mjs'),str(configured),str(cfile)])
        assert len(data['cases'])==12 and all(x['passed'] for x in data['cases'])
        def mock(body,status=200):return {'status':status,'body':body,'expected_request':{'method':'POST','url':'https://api.example.invalid/query','body':{'targets':[{'type':'ip','value':'192.0.2.1'}]}}}
        good=[case('asset-all-records','帮我查一下192.0.2.1的资产',{'status':'ok','recordCount':2,'records':[{'id':1},{'id':2}]},200,{'HTTP Asset':mock([{'id':1},{'id':2}])}),
              case('ping-natural-language','帮我 ping 一下 192.0.2.1',{'status':'ok','records':[{'alive':True}]},200,{'HTTP Ping':mock({'alive':True})}),
              case('empty-array','192.0.2.1',{'status':'empty','recordCount':0,'records':[]},200,{'HTTP Asset':mock([])}),
              case('request-error-status','192.0.2.1',{'status':'request_failed','error':'请求失败'},502,{'HTTP Asset':mock({},403)})]
        goodfile=save('configured-success-error-cases.json',{'schema_version':1,'required_coverage':{'nodes':['Config','Normalize','Error','Respond'],'http_nodes':['HTTP Asset','HTTP Ping']},'cases':good})
        positive,positive_report=run('configured-http-coverage-and-records',[NODE,str(SKILL/'scripts/run_graph_contract.mjs'),str(configured),str(goodfile)])
        assert positive['passed']
        missing=save('unconfigured-only-coverage.json',{'schema_version':1,'required_coverage':{'http_nodes':['HTTP Asset','HTTP Ping']},'cases':[case('only-not-ready','192.0.2.1',{'status':'not_ready'},503)]})
        d,_=run('reject-uncovered-configured-branches',[NODE,str(SKILL/'scripts/run_graph_contract.mjs'),str(source),str(missing)],1)
        assert {x['code'] for x in d['issues']}=={'required_http_coverage_missing'}
        body_spec={'schema_version':1,'constants':[{'node':'Config','name':'responseMode','expected':'full','value':'body'}], 'parameters':[{'node':'HTTP Asset','path':'parameters.options.response.response.fullResponse','expected':True,'value':False}]}
        run('prepare-body-mode-variant',[sys.executable,str(SKILL/'scripts/prepare_config_variant.py'),str(configured),str(save('body-mode-spec.json',body_spec)),str(root/'body-mode')])
        business=save('business-body-field-case.json',{'schema_version':1,'cases':[case('body-is-business-field','192.0.2.1',{'records':[{'id':1,'body':{'note':'keep me'}}],'recordCount':1},200,{'HTTP Asset':mock([{'id':1,'body':{'note':'keep me'}}])})]})
        run('do-not-infer-envelope-from-body-field',[NODE,str(SKILL/'scripts/run_graph_contract.mjs'),str(root/'body-mode/configured-workflow.json'),str(business)])
        # Same positive oracle, real mutant -> normal expected-behavior failure, never a probe exit 0.
        dropped=copy.deepcopy(w);node(dropped,'Normalize')['parameters']['jsCode']=node(dropped,'Normalize')['parameters']['jsCode'].replace('records.push(...values);','records.push(...values.slice(0,1));')
        mfile=save('drop-record-mutant.workflow.json',dropped)
        d,mreport=run('record-loss-mutant-rejected',[NODE,str(SKILL/'scripts/run_graph_contract.mjs'),str(mfile),str(goodfile)],1)
        assert 'response_expected_mismatch' in {x.get('code') for x in d['cases']}
        status=copy.deepcopy(w);node(status,'Respond')['parameters']['options']['responseCode']=200
        d,_=run('error-code-200-mutant-rejected',[NODE,str(SKILL/'scripts/run_graph_contract.mjs'),str(save('status-mutant.workflow.json',status)),str(goodfile)],1)
        assert 'response_status_mismatch' in {x.get('code') for x in d['cases']}
        verdict={'schema_version':1,'positive':{'workflow':str(configured),'report':str(positive_report),'exit_code':0},'requirements':[{'id':'retain-all-records','required':True,'status':'implemented'}],'mutations':[{'id':'drop-record','workflow':str(mfile),'regression':{'role':'correctness_regression','report':str(mreport),'exit_code':1,'expected_codes':['response_expected_mismatch']}}]}
        vfile=save('mutation-evidence.json',verdict)
        data,_=run('accept-real-regression-interception',[sys.executable,str(SKILL/'scripts/check_mutation_evidence.py'),str(vfile)])
        assert data['passed']
        unchanged=copy.deepcopy(verdict);unchanged['mutations'][0]['workflow']=str(configured)
        d,_=run('reject-unchanged-mutant',[sys.executable,str(SKILL/'scripts/check_mutation_evidence.py'),str(save('unchanged-evidence.json',unchanged))],1)
        assert 'mutation_unchanged' in d['mutations'][0]['issues']
        probe=save('fault-probe.json',{'artifact_role':'fault-probe','fault_present':True})
        only_probe=copy.deepcopy(verdict);only_probe['mutations'][0].pop('regression');only_probe['mutations'][0]['probe']={'role':'fault_probe','report':str(probe),'exit_code':0}
        d,_=run('probe-not-regression-interception',[sys.executable,str(SKILL/'scripts/check_mutation_evidence.py'),str(save('probe-only-evidence.json',only_probe))],1)
        assert 'correctness_regression_missing' in d['mutations'][0]['issues']
        for state in ['not_applicable','not_implemented']:
            requirement=copy.deepcopy(verdict);requirement['requirements'][0].update(id='error-status',status=state)
            d,_=run('required-status-not-'+state,[sys.executable,str(SKILL/'scripts/check_mutation_evidence.py'),str(save(state+'-evidence.json',requirement))],1)
            assert 'required_behavior_not_implemented:error-status' in d['issues']
        unsupported=copy.deepcopy(verdict);unsupported['mutations'][0]['regression']['expected_codes']=['unsupported_expression']
        d,_=run('unsupported-is-not-interception',[sys.executable,str(SKILL/'scripts/check_mutation_evidence.py'),str(save('unsupported-evidence.json',unsupported))],1)
        assert 'unsupported_or_environment_not_interception' in d['mutations'][0]['issues']
        print(json.dumps({'passed':len(tests),'address_cases':len(cases),'configured_graph_cases':len(good),'tests':tests,'live_calls':False,'scope':'synthetic offline fixture variants, full-token/code examples and saved-evidence checks; not target-platform execution'},ensure_ascii=False,indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--evidence',type=Path);main(p.parse_args().evidence)
