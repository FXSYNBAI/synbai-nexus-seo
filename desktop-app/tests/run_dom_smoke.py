"""DOM smoke of the real local UI/API using the generated synthetic M1 research run."""
from pathlib import Path
import sys,os,tempfile,json,uuid,shutil,socket,threading,time
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
STATE=Path(tempfile.mkdtemp(prefix='sn-browser-smoke-'))
os.environ.update(APP_ENV='local',SYNBAI_DESKTOP='0',SESSION_SECRET='browser-smoke-private-temp-session-key',SYNBAI_ENGINE_WORKERS='1')
for key,sub in [('SYNBAI_DATA_DIR','data'),('SYNBAI_RESULT_DIR','results'),('SYNBAI_EXPORT_DIR','exports'),('SYNBAI_MODEL_DIR','models')]:os.environ[key]=str(STATE/sub)
os.environ['SYNBAI_DB_PATH']=str(STATE/'app.sqlite3')
import app as a
import uvicorn
import subprocess

def main():
    fixture=ROOT/'verification/fixtures'
    if not (fixture/'synthetic_run.json').exists():raise RuntimeError('Run SN_TEST_M1=1 python tests/run_genetic_integration.py first')
    result=json.loads((fixture/'synthetic_run.json').read_text());runid=uuid.uuid4().hex;result.update(run_id=runid,status='completed',created_at_utc=a.iso_now())
    shutil.copyfile(fixture/'XAUUSD_M1_synthetic.csv',a.user_upload_dir('local')/'XAUUSD_M1_synthetic.csv')
    encoded=json.dumps(result,allow_nan=False)
    with a.db() as conn:conn.execute('INSERT INTO runs(id,created_at,dataset,status,result_json,owner_email) VALUES(?,?,?,?,?,?)',(runid,a.iso_now(),result['dataset']['name'],'completed',encoded,'local'))
    (a.RESULT_DIR/(runid+'.json')).write_text(encoded)
    sock=socket.socket();sock.bind(('127.0.0.1',0));sock.listen(128);port=sock.getsockname()[1]
    server=uvicorn.Server(uvicorn.Config(a.app,log_level='error'))
    thread=threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True);thread.start()
    errors=[]
    try:
        command=['node',str(ROOT/'tests/ui_dom_smoke.cjs'),f'http://127.0.0.1:{port}/',runid,str(ROOT/'verification/ui_dom_smoke.json')]
        env=dict(os.environ)
        optional_modules=ROOT.parent/'dom_tests/node_modules'
        if optional_modules.exists():env['NODE_PATH']=str(optional_modules)
        completed=subprocess.run(command,env=env,capture_output=True,text=True,timeout=45)
        print(completed.stdout,flush=True)
        if completed.returncode:raise RuntimeError(completed.stderr)
        with a.db() as conn:
            assert conn.execute("SELECT COUNT(*) FROM final_holdout_evaluations WHERE run_id=? AND status='completed'",(runid,)).fetchone()[0]==1
    finally:
        server.should_exit=True;thread.join(timeout=10);sock.close()
if __name__=='__main__':main()
