from dataclasses import asdict
import json,uuid
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from threading import Event
import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
import app as a
from synbai_nexus import engine as e
from test_engine_repairs import genome,CFG

@pytest.fixture
def client(monkeypatch):
    with a.db() as conn:
        for table in ('runs','final_holdout_evaluations','strategies','export_log'):
            conn.execute('DELETE FROM '+table)
    a.CANDIDATE_REPORT_CACHE.clear()
    monkeypatch.setattr(a,'current_user',lambda request:request.headers.get('x-test-owner','local'))
    with TestClient(a.app) as c:yield c

@pytest.fixture
def saved_run(client):
    runid=uuid.uuid4().hex
    path=a.user_upload_dir('local')/('XAUUSD_M1_'+runid+'.csv')
    n=6000;prices=3000+np.arange(n)*.002+np.sin(np.arange(n)*.08)*3
    f=pd.DataFrame({'datetime':pd.date_range('2026-01-05',periods=n,freq='min'),'open':prices,'high':prices+.1,'low':prices-.1,'close':prices+.02,'spread':2})
    f.to_csv(path,index=False)
    _,info=e.load_csv(path);info.timeframe='M15'
    g1=genome();g2=genome();g2['entry_conditions'][0]['params']['period']=3
    config=asdict(CFG);config.pop('is_sketches');config.pop('is_prop_rules');config.update(mc_iterations=100,point_size=.01)
    mc={'available':False,'reason':'API fixture'}
    wfo={'anchored':{'folds':[],'aggregate':None,'method':'retrospective'},'rolling':{'folds':[],'aggregate':None,'method':'retrospective'}}
    entries=[{'rank':i+1,'genome_id':e._genome_id(g),'strategy':g,'oos_metrics':{'net_return_pct':1},'is_metrics':{'net_return_pct':2},'passed_all_validation_gates':True,'monte_carlo':mc,'wfo':wfo} for i,g in enumerate((g1,g2))]
    result={'run_id':runid,'status':'completed','run':{'engine_version':'0.2.2.1-checkpoint3'},'dataset':asdict(info),'selection_config':config,'selected_strategy':g1,'candidate_rank':1,'candidate_leaderboard_oos':entries,'final_holdout_metrics':None}
    with a.db() as conn:
        conn.execute('INSERT INTO runs(id,created_at,dataset,status,result_json,owner_email) VALUES(?,?,?,?,?,?)',(runid,a.iso_now(),path.name,'completed',json.dumps(result),'local'))
    return result

def post_holdout(client,run,rank=1):
    row=run['candidate_leaderboard_oos'][rank-1]
    return client.post(f"/api/runs/{run['run_id']}/final-holdout",json={'rank':rank,'genome_id':row['genome_id']})

def test_a06_real_holdout_evaluated_once_and_persisted(client,saved_run):
    with patch.object(a,'evaluate_final_holdout',wraps=a.evaluate_final_holdout) as evaluator:
        first=post_holdout(client,saved_run);assert first.status_code==200,first.text
        a.CANDIDATE_REPORT_CACHE.clear()
        second=post_holdout(client,saved_run);assert second.status_code==200,second.text
        assert second.json()['idempotent'] is True
        assert evaluator.call_count==1
        get=client.get(f"/api/runs/{saved_run['run_id']}/final-holdout")
        assert get.json()['final_holdout_metrics']==first.json()['final_holdout_metrics']
        download=client.get(f"/api/runs/{saved_run['run_id']}/download")
        assert download.json()['final_holdout_metrics']==first.json()['final_holdout_metrics']
        # Closing/reopening SQLite connections and the HTTP client reuses the saved result.
        with TestClient(a.app) as reopened:
            assert post_holdout(reopened,saved_run).json()['idempotent'] is True
        assert evaluator.call_count==1

def test_a06_freeze_different_candidate_rejected(client,saved_run):
    assert post_holdout(client,saved_run).status_code==200
    assert post_holdout(client,saved_run,2).status_code==409

def test_a06_same_dataset_cannot_be_reselected_in_another_run(client,saved_run):
    assert post_holdout(client,saved_run).status_code==200
    second=dict(saved_run);second['run_id']=uuid.uuid4().hex
    with a.db() as conn:conn.execute('INSERT INTO runs VALUES(?,?,?,?,?,?)',(second['run_id'],a.iso_now(),second['dataset']['name'],'completed',json.dumps(second),'local'))
    assert post_holdout(client,second,2).status_code==409

def test_a06_failed_attempt_stays_locked(client,saved_run):
    with patch.object(a,'evaluate_final_holdout',side_effect=ValueError('controlled failure')) as ev:
        first=post_holdout(client,saved_run);assert first.status_code==409
        second=post_holdout(client,saved_run);assert second.status_code==409
        assert ev.call_count==1
    with a.db() as conn:
        assert conn.execute('SELECT status FROM final_holdout_evaluations').fetchone()['status']=='failed'

def test_a06_simultaneous_requests_reserve_only_one_evaluation(client,saved_run):
    entered=Event();release=Event();real=a.evaluate_final_holdout
    def delayed(*args,**kwargs):
        entered.set();assert release.wait(5);return real(*args,**kwargs)
    with patch.object(a,'evaluate_final_holdout',side_effect=delayed) as ev,ThreadPoolExecutor(2) as pool:
        one=pool.submit(post_holdout,client,saved_run)
        assert entered.wait(5)
        try:assert post_holdout(client,saved_run).status_code==409
        finally:release.set()
        assert one.result(timeout=10).status_code==200
        assert ev.call_count==1

def test_a06_changed_dataset_invalidates_and_locks_attempt(client,saved_run):
    path=a.dataset_path(saved_run['dataset']['name'],'local')
    path.write_text(path.read_text().replace('3000.0','3001.0',1)+'\n')
    response=post_holdout(client,saved_run)
    assert response.status_code==409
    assert 'bytes changed' in response.text

def test_a06_no_evaluation_during_candidate_prefetch_or_get(client,saved_run):
    with patch.object(a,'evaluate_final_holdout',side_effect=AssertionError('unexpected holdout')):
        a._prefetch_candidate_reports(saved_run['run_id'],'local')
        response=client.get(f"/api/runs/{saved_run['run_id']}/candidates/2")
        assert response.status_code==200,response.text
        assert response.json()['final_holdout_metrics'] is None

def test_a06_candidate_two_freeze_remains_identifiable(client,saved_run):
    frozen=post_holdout(client,saved_run,2);assert frozen.status_code==200,frozen.text
    other=client.get(f"/api/runs/{saved_run['run_id']}/candidates/1").json()
    assert other['final_holdout_metrics'] is None
    matching=client.get(f"/api/runs/{saved_run['run_id']}/candidates/2").json()
    assert matching['final_holdout_metrics']==frozen.json()['final_holdout_metrics']
    assert client.get(f"/api/runs/{saved_run['run_id']}/final-holdout").json()['genome_id']==saved_run['candidate_leaderboard_oos'][1]['genome_id']

def test_a06_identity_and_eligibility_checked(client,saved_run):
    endpoint=f"/api/runs/{saved_run['run_id']}/final-holdout"
    assert client.post(endpoint,json={'rank':1,'genome_id':'staleidentity'}).status_code==409
    saved_run['candidate_leaderboard_oos'][0]['passed_all_validation_gates']=False
    with a.db() as conn:conn.execute('UPDATE runs SET result_json=? WHERE id=?',(json.dumps(saved_run),saved_run['run_id']))
    assert post_holdout(client,saved_run).status_code==409
    with a.db() as conn:assert conn.execute('SELECT COUNT(*) FROM final_holdout_evaluations').fetchone()[0]==0

def test_a08_nonwinner_archive_and_both_exports(client,saved_run):
    selected=saved_run['candidate_leaderboard_oos'][1]['strategy']
    response=client.post('/api/strategies',json={'name':'Candidate B','payload':{'run_id':saved_run['run_id'],'strategy':selected,'candidate_rank':2}})
    assert response.status_code==200,response.text
    strategy_id=response.json()['id']
    with a.db() as conn:snapshot=json.loads(conn.execute('SELECT payload_json FROM strategies WHERE id=?',(strategy_id,)).fetchone()[0])['source_run_snapshot']
    assert snapshot['selected_strategy']==selected
    assert snapshot['run_selected_strategy']==saved_run['selected_strategy']
    mql=client.post('/api/exports',json={'strategy_id':strategy_id,'risk_percent':.5,'stop_loss_points':10,'reward_risk':2,'max_spread_points':50})
    assert mql.status_code==200,mql.text
    assert 'EnableLiveTrading=false' in client.get(mql.json()['download']).text
    pine=client.post('/api/exports/pinescript',json={'strategy_id':strategy_id})
    assert pine.status_code==200,pine.text
    assert 'targetLevel:=anchor+direction*tpMult*entryAtr' in client.get(pine.json()['download']).text

def test_a08_unknown_candidate_not_archivable(client,saved_run):
    invalid=genome();invalid['entry_conditions'][0]['params']['period']=50
    response=client.post('/api/strategies',json={'name':'invalid','payload':{'run_id':saved_run['run_id'],'strategy':invalid}})
    assert response.status_code==422

def test_holdout_ownership_and_run_ownership_enforced(client,saved_run):
    response=client.post(f"/api/runs/{saved_run['run_id']}/final-holdout",headers={'X-Test-Owner':'other'},json={'rank':1,'genome_id':saved_run['candidate_leaderboard_oos'][0]['genome_id']})
    assert response.status_code==404
    assert client.get(f"/api/runs/{saved_run['run_id']}/candidates/1",headers={'X-Test-Owner':'other'}).status_code==404

def test_api_health_and_app_assets(client):
    assert client.get('/api/health').status_code==200
    response=client.get('/');assert response.status_code==200
    assert 'final-holdout.js' in response.text
    assert client.get('/static/final-holdout.js').status_code==200

def test_a06_saved_holdout_is_reused_in_fresh_python_process(client,saved_run):
    import subprocess,sys,os
    from pathlib import Path
    assert post_holdout(client,saved_run).status_code==200
    payload={'rank':1,'genome_id':saved_run['candidate_leaderboard_oos'][0]['genome_id']}
    code="""import app
from fastapi.testclient import TestClient
def forbidden(*a,**k): raise AssertionError('Persisted holdout must not be re-evaluated')
app.evaluate_final_holdout=forbidden
with TestClient(app.app) as client:
    response=client.post(URL,json=PAYLOAD)
    assert response.status_code==200,response.text
    assert response.json()['idempotent'] is True
print('PASS: fresh process reused the persisted evaluation')
""".replace('URL',repr('/api/runs/'+saved_run['run_id']+'/final-holdout')).replace('PAYLOAD',repr(payload))
    env=dict(os.environ,PYTHONPATH=str(Path(a.__file__).parent))
    result=subprocess.run([sys.executable,'-c',code],env=env,capture_output=True,text=True,timeout=20)
    assert result.returncode==0,result.stdout+result.stderr
