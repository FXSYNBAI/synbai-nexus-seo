import sys,types,json
import pytest
import app as a

@pytest.mark.parametrize('years',[1,2,3,4,5])
def test_history_windows_and_metadata(years,tmp_path,monkeypatch):
    calls=[]
    def rates(symbol,tf,start,end):
        calls.append((start,end))
        return [{'time':int(t.timestamp()),'open':3000.,'high':3001.,'low':2999.,'close':3000.,'tick_volume':1,'real_volume':0,'spread':2} for t in (start,end)]
    fake=types.SimpleNamespace(initialize=lambda **k:True,shutdown=lambda:None,symbol_select=lambda *a:True,TIMEFRAME_M1=1,copy_rates_range=rates,last_error=lambda:(0,'ok'))
    monkeypatch.setitem(sys.modules,'MetaTrader5',fake);monkeypatch.setattr(a,'find_mt5_installation',lambda:None)
    job='test'+str(years);a.MT5_AUTO_JOBS[job]={}
    a._mt5_download_history_worker(job,'XAUUSD','M1',years,tmp_path)
    state=a.MT5_AUTO_JOBS[job];assert state['status']=='complete',state
    metadata=state['metadata'];assert metadata['requested_months']==years*12
    assert calls[-1][1].year-calls[0][0].year==years
    assert metadata['timezone']=='UTC (MetaTrader5 Python API)'
    assert (tmp_path/state['dataset']).exists()

def test_mt5_errors_are_not_silently_skipped(tmp_path,monkeypatch):
    fake=types.SimpleNamespace(initialize=lambda **k:True,shutdown=lambda:None,symbol_select=lambda *a:True,TIMEFRAME_M1=1,copy_rates_range=lambda *a:None,last_error=lambda:(-1,'unavailable'))
    monkeypatch.setitem(sys.modules,'MetaTrader5',fake);monkeypatch.setattr(a,'find_mt5_installation',lambda:None)
    a.MT5_AUTO_JOBS['fail']={};a._mt5_download_history_worker('fail','XAUUSD','M1',1,tmp_path)
    assert a.MT5_AUTO_JOBS['fail']['status']=='error'
    assert not list(tmp_path.glob('*.csv'))

def test_explicit_mt5_path(tmp_path,monkeypatch):
    path=tmp_path/'terminal64.exe';path.write_bytes(b'fixture')
    monkeypatch.setenv('SYNBAI_MT5_PATH',str(path));assert a.find_mt5_installation()==str(path.resolve())
