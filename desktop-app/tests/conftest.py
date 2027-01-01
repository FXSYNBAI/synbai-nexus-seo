import os,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
STATE=Path(tempfile.mkdtemp(prefix='sn-checkpoint3-tests-'))
os.environ.update(APP_ENV='local',SYNBAI_DESKTOP='0',SYNBAI_ENGINE_WORKERS='1',SESSION_SECRET='functional-tests-only-not-a-production-secret')
for key,sub in [('SYNBAI_DATA_DIR','data'),('SYNBAI_RESULT_DIR','results'),('SYNBAI_EXPORT_DIR','exports'),('SYNBAI_MODEL_DIR','models')]:os.environ[key]=str(STATE/sub)
os.environ['SYNBAI_DB_PATH']=str(STATE/'test.sqlite3')
