"""Synthetic regressions for local-r2. Evidence optionally persists every invocation and mutant."""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT=Path(__file__).resolve().parent.parent
SKILL=ROOT/'skill/n8n-workflow-assistant'
NODE=os.environ.get('N8N_SKILL_NODE') or shutil.which('node')


def fixture():
    def node(name,kind,p):
        return {'id':name,'name':name,'type':'n8n-nodes-base.'+kind,'typeVersion':{'code':2,'if':2,'httpRequest':4.2,'webhook':2.1,'respondToWebhook':1.4}[kind],'parameters':p,'position':[0,0]}
    def condition(field):
        return {'conditions':{'options':{'typeValidation':'strict'},'combinator':'and','conditions':[{'leftValue':'={{ $json.'+field+' }}','rightValue':True,'operator':{'type':'boolean','operation':'true'}}]},'options':{}}
    config="return $input.all().map(i=>({json:{...i.json,config:{apiUrl:'https://api.example.invalid/query',contractReady:false}}}));"
    ready=r'''const p=$input.first().json,c=$('Config').first().json.config;
const m=c.apiUrl.match(/^https?:\/\/([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*)(?::(\d+))?(?:\/[^\s]*)?$/);
const urlValid=!!m&&(!m[2]||Number(m[2])>=1&&Number(m[2])<=65535);
return [{json:{...p,eligible:p.targetCount>0&&['asset','ping'].includes(p.route),ready:c.contractReady===true&&urlValid,request:{targets:p.targets}}}];'''
    invalid="const p=$('Parse').first().json;return [{json:{status:'invalid',httpStatus:400,targets:p.targets,invalid:p.invalid,message:'目标不合法或ping需要单个IPv4'}}];"
    notready="const p=$('Parse').first().json;return [{json:{status:'not_ready',httpStatus:503,targets:p.targets,invalid:p.invalid}}];"
    normal="const p=$('Parse').first().json;const result=$input.all().flatMap(i=>Object.hasOwn(i.json,'body')?(Array.isArray(i.json.body)?i.json.body:[i.json.body]):[i.json]);return [{json:{status:result.length?'ok':'empty',httpStatus:200,targets:p.targets,invalid:p.invalid,result}}];"
    error="const p=$('Parse').first().json;return [{json:{status:'request_failed',httpStatus:502,targets:p.targets,invalid:p.invalid,error:'请求失败',detail:$input.first().json.error}}];"
    http={'method':'POST','url':"={{ $('Config').first().json.config.apiUrl }}",'sendBody':True,'specifyBody':'json','jsonBody':'={{ $json.request }}','options':{'response':{'response':{'responseFormat':'json','fullResponse':True}}}}
    nodes=[node('Webhook','webhook',{'responseMode':'responseNode'}),node('Config','code',{'jsCode':config}),node('Parse','code',{'jsCode':(SKILL/'assets/address-query-code.js').read_text(encoding='utf-8')}),node('Ready','code',{'jsCode':ready}),node('Valid?','if',condition('eligible')),node('Ready?','if',condition('ready')),node('Ping?','if',condition('isPing')),node('Invalid','code',{'jsCode':invalid}),node('NotReady','code',{'jsCode':notready}),node('HTTP Asset','httpRequest',copy.deepcopy(http)),node('HTTP Ping','httpRequest',copy.deepcopy(http)),node('Normalize','code',{'jsCode':normal}),node('Error','code',{'jsCode':error}),node('Respond','respondToWebhook',{'respondWith':'json','responseBody':'={{ $json }}','options':{'responseCode':'={{ $json.httpStatus }}'}})]
    for n in nodes:
        if n['type'].endswith('httpRequest'):n['onError']='continueErrorOutput'
    connections={}
    def link(source,ports):connections[source]={'main':[[{'node':target,'type':'main','index':0}] for target in ports]}
    for a,b in [('Webhook','Config'),('Config','Parse'),('Parse','Ready'),('Ready','Valid?'),('Invalid','Respond'),('NotReady','Respond'),('Normalize','Respond'),('Error','Respond')]:link(a,[b])
    link('Valid?',['Ready?','Invalid']);link('Ready?',['Ping?','NotReady']);link('Ping?',['HTTP Ping','HTTP Asset'])
    link('HTTP Asset',['Normalize','Error']);link('HTTP Ping',['Normalize','Error'])
    return {'name':'Synthetic local-r2 verification fixture','active':False,'pinData':{},'nodes':nodes,'connections':connections}


def main(evidence=None):
    tests=[];records=[]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        root=Path(evidence) if evidence else Path(tmp)
        root.mkdir(parents=True,exist_ok=True)
        counter=0
        def invoke(label,w,c,tool='run_graph_contract.mjs',expect=None,static=False):
            nonlocal counter
            counter+=1;stem=f'{counter:03}-{label}';flow=root/(stem+'.workflow.json');case=root/(stem+'.contract.json')
            flow.write_text(json.dumps(w,ensure_ascii=False,indent=2),encoding='utf-8');case.write_text(json.dumps(c,ensure_ascii=False,indent=2),encoding='utf-8')
            cmd=[NODE,str(SKILL/'scripts'/tool),str(flow)]+(['--contract',str(case)] if static else [str(case)])
            p=subprocess.run(cmd,capture_output=True,text=True,encoding='utf-8',timeout=25)
            (root/(stem+'.stdout.json')).write_text(p.stdout,encoding='utf-8');(root/(stem+'.stderr.txt')).write_text(p.stderr,encoding='utf-8')
            data=json.loads(p.stdout);codes={i['code'] for i in data.get('issues',[])}|{i.get('code') for i in data.get('cases',[])}
            record={'label':label,'command':cmd,'exit_code':p.returncode,'expected_diagnostic':expect,'workflow_sha256':hashlib.sha256(flow.read_bytes()).hexdigest(),'diagnostics':sorted(x for x in codes if x),'tool_error':data.get('tool_error',False)};records.append(record)
            (root/'commands-and-exits.json').write_text(json.dumps(records,ensure_ascii=False,indent=2),encoding='utf-8')
            assert not data.get('tool_error'),record
            assert p.returncode==(1 if expect else 0),(record,p.stdout,p.stderr)
            if expect:assert expect in codes,(record,data)
            tests.append(label);return data
        def cases(text,expected,status=503,http=None):
            return {'schema_version':1,'cases':[{'id':'test','trigger':'Webhook','input':[{'json':{'body':{'input':text}}}], 'expected':expected,'expected_status':status,'expected_http_nodes':list((http or {}).keys()),'http_mocks':http or {},'required_nodes':['Config','Parse','Respond']}]}
        base=fixture()
        def n(w,name):return next(x for x in w['nodes'] if x['name']==name)
        def configured(url=None):
            w=copy.deepcopy(base);c=n(w,'Config')['parameters'];c['jsCode']=c['jsCode'].replace('contractReady:false','contractReady:true')
            if url:c['jsCode']=c['jsCode'].replace('https://api.example.invalid/query',url)
            return w
        targets=[{'type':'ip','value':'192.0.2.1'}]
        for label,text in [('bare-ip','192.0.2.1'),('natural-language-ip','帮我查一下192.0.2.1的资产'),('no-space-prefix','查询192.0.2.1')]:invoke(label,base,cases(text,{'status':'not_ready','targets':targets,'invalid':[]}))
        invoke('canonical-mac-dedup',base,cases('aa:bb:cc:dd:ee:ff AA-BB-CC-DD-EE-FF AABBCCDDEEFF',{'targets':[{'type':'mac','value':'AA:BB:CC:DD:EE:FF'}],'invalid':[]}))
        invoke('ip-dedup',base,cases('192.0.2.1 192.0.2.1',{'targets':targets}))
        for label,text in [('overlong-first','1192.0.2.1'),('overlong-last','192.0.2.1234'),('five-part','192.0.2.1.7'),('very-long','123456789.0.2.123456789')]:
            invoke(label,base,cases(text,{'status':'invalid','targets':[],'invalid':[{'value':text,'reason':'IPv4段数或取值不合法'}]},400))
        invoke('mixed-mac-separators',base,cases('AA:BB-CC:DD-EE:FF',{'status':'invalid','invalid':[{'value':'AA:BB-CC:DD-EE:FF','reason':'MAC格式或分隔符不合法'}]},400))
        for word in ['mapping','shopping','pinging']:invoke('not-ping-'+word,base,cases(word+' 192.0.2.1',{'targets':targets,'status':'not_ready'}))
        for label,text in [('ping-missing','ping'),('ping-mac','ping AA:BB:CC:DD:EE:FF'),('ping-many','ping 192.0.2.1 192.0.2.2'),('ping-invalid-mixed','ping 192.0.2.1 10.1.2')]:invoke(label,base,cases(text,{'status':'invalid'},400))
        for text in ['ping 192.0.2.1','PING 192.0.2.1','帮我 ping 一下 192.0.2.1']:invoke('ping-unconfigured-'+str(len(tests)),base,cases(text,{'status':'not_ready','targets':targets}))
        invoke('configured-all-invalid-no-http',configured(),cases('1192.0.2.1',{'status':'invalid'},400))
        for i,url in enumerate(['https://','https://???','https://:443','https://api.example.invalid:99999']):invoke('bad-url-gate-'+str(i),configured(url),cases('192.0.2.1',{'status':'not_ready'}))
        def mock(body=None,status=200,error=None):
            m={'status':status,'body':body,'expected_request':{'method':'POST','url':'https://api.example.invalid/query','body':{'targets':targets}}}
            if error:m['error']=error
            return m
        for label,body,expected in [('object',{'id':1},[{'id':1}]),('two-rows',[{'id':1},{'id':2}],[{'id':1},{'id':2}]),('empty-array',[],[])]:
            invoke('http-full-'+label,configured(),cases('192.0.2.1',{'status':'ok' if expected else 'empty','targets':targets,'result':expected},200,{'HTTP Asset':mock(body)}))
        invoke('ping-actual-edge',configured(),cases('ping 192.0.2.1',{'status':'ok','targets':targets},200,{'HTTP Ping':mock({'alive':True})}))
        for code in [401,403,500]:invoke('http-error-'+str(code),configured(),cases('192.0.2.1',{'status':'request_failed','detail':{'statusCode':code}},502,{'HTTP Asset':mock({},code)}))
        invoke('http-timeout',configured(),cases('192.0.2.1',{'status':'request_failed','detail':{'code':'ETIMEDOUT'}},502,{'HTTP Asset':mock(error={'code':'ETIMEDOUT'})}))
        static={'schema_version':1,'entrypoints':[{'node':'Webhook','required':['Config','Parse','Respond']}], 'edges':[{'source':'Ping?','port':0,'target':'HTTP Ping'}], 'http':[{'node':'HTTP Asset','error_target':'Error','response_node':'Respond','response_options':n(base,'HTTP Asset')['parameters']['options']['response']}], 'bindings':[{'node':'Respond','path':'parameters.responseBody','equals':'={{ $json }}'}]}
        invoke('positive-static',base,static,tool='validate_workflow.mjs',static=True)
        w=copy.deepcopy(base);w['connections']['Webhook']['main'][0][0]['node']='Parse'
        assert not any(e['node']=='Config' for channels in w['connections'].values() for edges in channels['main'] for e in edges)
        invoke('orphan-config-static',w,static,tool='validate_workflow.mjs',static=True,expect='referenced_node_not_trigger_reachable')
        invoke('orphan-config-runtime',w,cases('192.0.2.1',{'status':'not_ready'}),expect='referenced_node_unexecuted')
        w=copy.deepcopy(base);w['connections']['Config']['main']=[[]]
        invoke('missing-config-to-parse-edge',w,cases('192.0.2.1',{'status':'not_ready'}),expect='selected_output_unwired')
        w=copy.deepcopy(base);n(w,'Config')['parameters']['jsCode']="return [{json:{config:{apiUrl:'',contractReady:false}}}];"
        invoke('config-strips-request-body',w,cases('192.0.2.1',{'status':'not_ready','targets':targets}),expect='response_expected_mismatch')
        w=configured();w['connections']['Ping?']['main'][0][0]['node']='HTTP Asset'
        invoke('ping-edge-swapped',w,cases('ping 192.0.2.1',{'status':'ok'},200,{'HTTP Ping':mock({})}),expect='http_mock_or_request_contract_missing')
        invoke('ping-edge-swapped-static',w,static,tool='validate_workflow.mjs',static=True,expect='required_edge_missing')
        w=copy.deepcopy(base);n(w,'Respond')['parameters']['responseBody']='{"message":"固定文案"}'
        invoke('actual-respond-fixed',w,cases('192.0.2.1',{'status':'not_ready','targets':targets}),expect='response_expected_mismatch')
        invoke('actual-respond-fixed-static',w,static,tool='validate_workflow.mjs',static=True,expect='binding_contract_mismatch')
        w=copy.deepcopy(base);n(w,'Respond')['parameters']['options']['responseCode']=200
        invoke('actual-respond-status-wrong',w,cases('192.0.2.1',{'status':'not_ready'}),expect='response_status_mismatch')
        w=configured();n(w,'HTTP Asset')['parameters']['options']['response']['response']['fullResponse']=False
        invoke('bare-empty-array-stops-response',w,cases('192.0.2.1',{'status':'empty'},200,{'HTTP Asset':mock([])}),expect='response_not_reached_empty_items')
        invoke('http-output-option-drift',w,static,tool='validate_workflow.mjs',static=True,expect='http_response_contract_mismatch')
        invoke('bare-two-items-aggregated',w,cases('192.0.2.1',{'result':[{'id':1},{'id':2}]},200,{'HTTP Asset':mock([{'id':1},{'id':2}])}))
        w=configured();n(w,'Normalize')['parameters']['jsCode']="return [{json:{status:'ok',httpStatus:200,result:$input.first().json}}];"
        invoke('response-wrapper-not-normalized',w,cases('192.0.2.1',{'result':[{'id':1}]},200,{'HTTP Asset':mock({'id':1})}),expect='response_expected_mismatch')
        invoke('wrapper-allowed-by-explicit-protocol',w,cases('192.0.2.1',{'result':{'statusCode':200,'headers':{},'body':{'id':1}}},200,{'HTTP Asset':mock({'id':1})}))
        w=configured();n(w,'HTTP Asset')['parameters']['method']='GET'
        invoke('request-mapping-contract-mismatch',w,cases('192.0.2.1',{'status':'ok'},200,{'HTTP Asset':mock({})}),expect='http_request_contract_mismatch')
        w=copy.deepcopy(base);w['connections']['NotReady']['main'][0][0]['index']=1
        invoke('actual-input-port-not-zero',w,cases('192.0.2.1',{'status':'not_ready'}),expect='unsupported_input_port')
        w=copy.deepcopy(base);n(w,'Ready?')['parameters']['conditions']['options']['typeValidation']='loose'
        invoke('unsupported-loose-if-explicit-failure',w,cases('192.0.2.1',{'status':'not_ready'}),expect='unsupported_if_configuration')
        w=copy.deepcopy(base);w['connections']['Parse']['main'][0].append({'node':'Respond','type':'main','index':0})
        invoke('unsupported-fanout-explicit-failure',w,cases('192.0.2.1',{'status':'not_ready'}),expect='fanout_not_supported')
        w=configured();n(w,'HTTP Asset')['parameters']['jsonBody']='={"wrong":[]}'
        invoke('unsupported-body-not-silently-skipped',w,cases('192.0.2.1',{'status':'ok'},200,{'HTTP Asset':mock({})}),expect='unsupported_expression')
        w=copy.deepcopy(base);c=cases('192.0.2.1',{'status':'not_ready'});c['cases'][0]['seeds']={'Config':[{'json':{}}]}
        invoke('forbid-manual-config-output-seed',w,c,expect='manual_output_injection_forbidden')
        c=cases('192.0.2.1',{});invoke('empty-body-assertion-rejected',base,c,expect='empty_final_response_assertion')
        w=copy.deepcopy(base);n(w,'Parse')['parameters']['jsCode']="return [{json:{route:'asset',targets:[]}}];"
        dc={'schema_version':1,'cases':[{'id':'expected-shape','seeds':{'Webhook':[{'json':{}}]},'steps':[{'node':'Config','from':'Webhook'},{'node':'Parse','from':'Config'}],'expected':{'targets':[]}}]}
        data=invoke('data-expected-root-diagnostic',w,dc,tool='run_data_contract.mjs',expect='expected_mismatch')
        assert data['cases'][0]['difference']=={'path':'$','actual_type':'array','expected_type':'object'}
        print(json.dumps({'passed':len(tests),'tests':tests,'live_calls':False,'scope':'synthetic graph/data regressions and intentional mutants; not platform execution'},ensure_ascii=False,indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--evidence',type=Path);main(p.parse_args().evidence)
