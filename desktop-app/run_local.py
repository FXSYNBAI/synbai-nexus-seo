"""Local source runner; no Windows installer or trading terminal is launched."""
import os,sys
from pathlib import Path
if __name__ == '__main__':
    root=Path(__file__).resolve().parent
    sys.path.insert(0,str(root/'src'))
    os.environ.setdefault('APP_ENV','local')
    os.environ.setdefault('SYNBAI_ENGINE_WORKERS','2')
    if getattr(sys,'frozen',False):
        if sys.platform == 'win32':
            data=Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'Synbai Nexus Free Forever'
        elif sys.platform == 'darwin':
            data=Path.home()/'Library'/'Application Support'/'Synbai Nexus Free Forever'
        else:
            data=Path(os.environ.get('XDG_DATA_HOME',str(Path.home()/'.local'/'share')))/'synbai-nexus-free-forever'
        data.mkdir(parents=True,exist_ok=True)
        for key,sub in [('SYNBAI_DATA_DIR','data'),('SYNBAI_RESULT_DIR','results'),('SYNBAI_EXPORT_DIR','exports'),('SYNBAI_MODEL_DIR','models')]:
            os.environ.setdefault(key,str(data/sub))
        os.environ.setdefault('SYNBAI_DB_PATH',str(data/'nexus.sqlite3'))
    import uvicorn
    from app import app
    uvicorn.run(app,host='127.0.0.1',port=8765)
