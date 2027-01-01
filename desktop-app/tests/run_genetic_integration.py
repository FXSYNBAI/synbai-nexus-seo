"""Real search integration on deterministic synthetic OHLC. No strategy/simulator stubs."""
from pathlib import Path
import sys,os,time,json
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import pandas as pd,numpy as np
from synbai_nexus import engine as e

def main():
    started=time.perf_counter();workers=int(os.environ.get('SN_TEST_WORKERS','1'));os.environ['SYNBAI_ENGINE_WORKERS']=str(workers)
    use_m1=os.environ.get('SN_TEST_M1')=='1'
    n=1600;x=np.arange(n)
    prices=3000+x*.015+6*np.sin(x*.09)+1.5*np.sin(x*.017)
    df=pd.DataFrame({'datetime':pd.date_range('2026-01-05',periods=n,freq='15min'),'open':prices,'high':prices+.18,'low':prices-.18,'close':prices+.02,'spread':2})
    info=e.DatasetInfo('XAUUSD_M15_synthetic.csv','deterministic synthetic test',n,str(df.datetime.iloc[0]),str(df.datetime.iloc[-1]),'M15',['XAUUSD'],None,'none','spread','points',.01,'explicit',0,0,0,900,0,'UTC','synthetic')
    cfg=e.SearchConfig(sizing_mode='fixed_lot',fixed_lot_size=.02,exit_mode='fixed_sl_tp',point_size=.01,slippage_points=1,mc_iterations=100,wfo_folds=2,min_is_trades=10,max_is_trades=100000,genetic_islands=1,genetic_population=75,genetic_generations=1,candidate_space={'preset':'modular_gp','modular_gp_blocks':{'entry':['price_vs_ema'],'order':['order_market_next_open'],'management':{'trailing':False,'breakeven':False,'time_exit':False}}})
    execution=None
    if use_m1:
        execution=pd.DataFrame({key:np.repeat(df[key].to_numpy(),15) for key in ('open','high','low','close','spread')})
        execution.insert(0,'datetime',pd.date_range(df.datetime.iloc[0],periods=n*15,freq='min'))
    previous=[None]
    def progress(phase,current,total,message,details=None):
        if phase!=previous[0]:print(phase,message,flush=True);previous[0]=phase
    result=e.run_search(df,info,cfg,progress=progress,execution_data=execution)
    assert result['run']['candidate_count']>=100
    assert result['run']['candidate_bank_size']>0
    assert result['final_holdout_metrics'] is None
    assert result['run']['final_holdout_bars']==240
    selected=e.evaluate_candidate(df,info,cfg,result['selected_strategy'],execution_data=execution)
    assert selected['is_metrics']==result['is_metrics']
    assert selected['validation_metrics']==result['validation_metrics']
    assert selected['monte_carlo']==result['monte_carlo']
    json.dumps(result,allow_nan=False)
    summary={'status':'passed','elapsed_seconds':round(time.perf_counter()-started,2),'synthetic_bars':n,'tested_genomes':result['run']['candidate_count'],'bank_size':result['run']['candidate_bank_size'],'selected_rank':result['candidate_rank'],'selected_validation_return_pct':result['validation_metrics']['net_return_pct'],'final_holdout_evaluations_during_search':0,'is_report_consistent':True,'validation_report_consistent':True,'monte_carlo_consistent':True,'workers_requested':workers,'execution_feed':'M1 replay' if use_m1 else 'M15 OHLC','scope':'real genetic search and simulation on synthetic data; no strategy/simulator stubs'}
    output=Path(__file__).resolve().parents[1]/'verification';output.mkdir(exist_ok=True)
    (output/f'genetic_integration_workers{workers}_{"m1" if use_m1 else "ohlc"}.json').write_text(json.dumps(summary,indent=2))
    if use_m1:
        fixtures=output/'fixtures';fixtures.mkdir(exist_ok=True)
        source=fixtures/'XAUUSD_M1_synthetic.csv';execution.to_csv(source,index=False)
        _,source_info=e.load_csv(source);source_info.timeframe='M15'
        from dataclasses import asdict
        result['dataset']=asdict(source_info)
        (fixtures/'synthetic_run.json').write_text(json.dumps(result,allow_nan=False))
    print(json.dumps(summary),flush=True)
if __name__=='__main__':main()
