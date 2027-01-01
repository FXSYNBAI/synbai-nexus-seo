"""Chromium smoke of the real local UI/API using the generated synthetic M1 research run."""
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
from playwright.sync_api import sync_playwright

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
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path='/usr/bin/chromium',headless=True,args=['--no-sandbox'])
            page=browser.new_page(viewport={'width':1450,'height':1000})
            page.on('pageerror',lambda err:errors.append(str(err)))
            # External imagery is irrelevant to the local UI/API test and is not fetched.
            page.route('https://**/*',lambda route:route.abort())
            page.goto(f'http://127.0.0.1:{port}/',wait_until='domcontentloaded')
            page.wait_for_function("typeof showRun==='function' && !!window.snFinalHoldout",timeout=15000)
            page.evaluate('(id)=>showRun(id)',runid)
            panel=page.locator('#finalHoldoutPanel');panel.wait_for(state='visible',timeout=15000)
            assert 'IS · Validation · Final Holdout' in panel.inner_text()
            button=panel.get_by_role('button',name='Freeze candidate #1 and evaluate Final Holdout once')
            button.click()
            page.wait_for_function("document.querySelector('#finalHoldoutPanel')?.textContent.includes('Frozen Final Holdout result.')",timeout=20000)
            assert page.locator('#finalHoldoutPanel svg').count()==1
            before=page.locator('#finalHoldoutPanel').inner_text()
            page.reload(wait_until='domcontentloaded')
            page.wait_for_function("typeof showRun==='function' && !!window.snFinalHoldout",timeout=15000)
            page.evaluate('(id)=>showRun(id)',runid)
            page.wait_for_function("document.querySelector('#finalHoldoutPanel')?.textContent.includes('Frozen Final Holdout result.')",timeout=15000)
            assert 'Frozen Final Holdout result.' in page.locator('#finalHoldoutPanel').inner_text()
            assert page.locator('#finalHoldoutPanel button').count()==0
            # Only one committed evaluation exists after the UI round-trip/reload.
            with a.db() as conn:assert conn.execute('SELECT COUNT(*) FROM final_holdout_evaluations WHERE run_id=? AND status=\'completed\'',(runid,)).fetchone()[0]==1
            browser.close()
        report={'status':'passed','browser':'Chromium headless','fixture':'real synthetic M1 genetic run','checks':['local application loads','three-window panel visible','explicit freeze invokes real API/backtest','holdout chart visible','saved result survives browser reload','one persisted evaluation'],'page_errors':errors}
        (ROOT/'verification/browser_smoke.json').write_text(json.dumps(report,indent=2))
        print(json.dumps(report),flush=True)
        assert not errors,errors
    finally:
        server.should_exit=True;thread.join(timeout=10);sock.close()
if __name__=='__main__':main()
