from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch
import math
import numpy as np
import pandas as pd
import pytest
from synbai_nexus import engine as e

def bars(n=40,frequency='15min'):
    return pd.DataFrame({'datetime':pd.date_range('2026-01-05',periods=n,freq=frequency), 'open':100.,'high':101.,'low':99.,'close':100.,'spread':0.})

def genome(order='order_market_next_open',sl=10,tp=100):
    return {'architecture':'modular_gp','family':'Modular GP Strategy','params':{},'entry_conditions':[{'block':'price_vs_ema','params':{'period':2,'slope_bars':1,'shift':1}}],
      'order_type':{'block':order,'params':{'atr_period':2,'atr_mult':1.}},
      'exit_blocks':{'sl_tp':{'block':'exit_atr_sl_tp','params':{'atr_period':2,'sl_mult':sl,'tp_mult':tp}},
                     'management':{'block':'exit_trailing_and_time','params':{'trail_atr_mult':0.,'be_trigger_r':0.,'max_bars':0}}}}

INFO=SimpleNamespace(timeframe='M15',symbols=['XAUUSD'],inferred_point_size=.01)
CFG=e.SearchConfig(sizing_mode='notional',exit_mode='fixed_sl_tp',slippage_points=0,commission_bps=0,swap_free=True)

def simulate(f,signal,g=None,cfg=CFG,**kw):
    return e._simulate_for_spec(f,g or genome(),pd.Series(signal,dtype=float),INFO,cfg,**kw)

def assert_reconciles(sim):
    assert np.prod(1+sim['returns'])==pytest.approx(np.prod(1+sim['trades']),abs=1e-10)
    assert sim['metrics']['net_return_pct']==pytest.approx((np.prod(1+sim['returns'])-1)*100,abs=1e-8)
    curve=np.cumprod(1+sim['returns'])
    assert sim['metrics']['max_drawdown_pct']==pytest.approx((curve/np.maximum.accumulate(np.maximum(curve,1))-1).min()*100)

def test_a01_current_bar_cannot_change_entry_risk():
    a=bars(8);b=a.copy();b.loc[3,'high']=121
    sa=simulate(a,[0,0,0,1,0,0,0,0]);sb=simulate(b,[0,0,0,1,0,0,0,0])
    assert sa['trade_sl_distances']==sb['trade_sl_distances']==[20.]

def test_a01_pending_level_uses_closed_bar():
    f=bars(5);g=genome('order_stop_atr_breakout')
    f.loc[2,'high']=110
    sim=simulate(f,[0,0,1,0,0],g)
    assert sim['trade_records'][0]['entry_price']==103. # previous high 101 + ATR 2

def test_a02_pending_fill_reconciles():
    f=bars(3);f['open']=[100.,100.,101.5];f['high']=[100.,102.,102.];f['low']=[100.,100.5,101.];f['close']=[100.,101.5,101.5]
    with patch.object(e,'_atr',lambda df,*a:pd.Series(1.,index=df.index)):
        sim=simulate(f,[0,1,1],genome('order_stop_atr_breakout'))
    assert sim['metrics']['net_return_pct']==pytest.approx((101.5/101-1)*100)
    assert sim['trade_records'][0]['entry_price']==101
    assert_reconciles(sim)

def test_a02_short_and_same_bar_reversal_reconcile():
    f=bars(4);f['open']=[100,100,102,99];f['high']=f.open+.1;f['low']=f.open-.1;f['close']=f.open
    with patch.object(e,'_atr',lambda df,*a:pd.Series(1.,index=df.index)):
        sim=simulate(f,[0,1,-1,0])
    assert sim['metrics']['trades']==2
    assert sim['trade_intervals']==[(1,2),(2,3)]
    assert sim['metrics']['net_return_pct']==pytest.approx(5.)
    assert_reconciles(sim)

def test_a02_account_sizing_pending_uses_actual_fill_pnl():
    f=bars(3);f['open']=[100.,100.,101.5];f['high']=[100.,102.,102.];f['low']=[100.,100.5,101.];f['close']=[100.,101.5,101.5]
    c=replace(CFG,sizing_mode='fixed_lot',fixed_lot_size=.02,risk_per_trade_pct=10)
    with patch.object(e,'_atr',lambda df,*a:pd.Series(1.,index=df.index)):
        sim=simulate(f,[0,1,1],genome('order_stop_atr_breakout'),c)
    assert sim['metrics']['net_return_pct']==pytest.approx(1/5000*100)
    assert_reconciles(sim)

def test_a03_initial_loss_counts_in_drawdown():
    f=bars(6);f['high']=100.;f['low']=100.
    c=replace(CFG,slippage_points=100.)
    with patch.object(e,'_atr',lambda df,*a:pd.Series(1.,index=df.index)):
        sim=simulate(f,[0,1,1,1,1,1],cfg=c)
    assert sim['metrics']['max_drawdown_pct']==pytest.approx(-2.)
    assert_reconciles(sim)

def test_a04_zero_holds_and_opposite_reverses():
    f=bars(6)
    with patch.object(e,'_atr',lambda df,*a:pd.Series(1.,index=df.index)):
        sim=simulate(f,[0,1,0,0,0,0])
    assert sim['trade_intervals']==[(1,5)]

def test_stop_exit_blocks_same_signal_reentry():
    f=bars(7);f.loc[2,'low']=80
    with patch.object(e,'_atr',lambda df,*a:pd.Series(1.,index=df.index)):
        sim=simulate(f,[0,1,1,1,1,0,1])
    assert sim['trade_intervals']==[(1,2),(6,6)]
    assert_reconciles(sim)

def test_pending_expires_after_placement_bar():
    f=bars(5);f.loc[3,'high']=110
    sim=simulate(f,[0,0,1,0,0],genome('order_stop_atr_breakout'))
    assert sim['metrics']['trades']==0

def test_modular_first_validation_signal_is_not_replaced_by_legacy_prior():
    f=bars(10);window=f.iloc[5:].reset_index(drop=True)
    sim=simulate(window,[-1,0,0,0,0],initial_signal=1,indicator_data=f)
    assert sim['trade_records'][0]['direction']==-1

def test_m1_replay_has_no_current_strategy_atr_lookahead():
    minutes=bars(60,'min');minutes['high']=100.1;minutes['low']=99.9
    # 4 strategy bars constructed directly; enough warmup in the prefix.
    strategy=bars(4);strategy['high']=100.1;strategy['low']=99.9
    altered=strategy.copy();altered.loc[2,'high']=120
    sig=pd.Series([0.,0.,1.,0.])
    a=e._simulate_for_spec(strategy,genome(),sig,INFO,CFG,execution_data=minutes)
    b=e._simulate_for_spec(altered,genome(),sig,INFO,CFG,execution_data=minutes)
    assert a['trade_sl_distances']==b['trade_sl_distances']
    assert_reconciles(a)

def test_mc_stress_scales_with_position_and_is_deterministic():
    c=replace(CFG,sizing_mode='fixed_lot',mc_iterations=200,mc_extra_slippage_points=5)
    trades=np.full(6,.01);coeff=np.full(6,100/5000) # 1 lot x 100 contract / 5000 equity
    a=e._monte_carlo(trades,c,3000.,.01,coeff)
    b=e._monte_carlo(trades,c,3000.,.01,coeff)
    assert a==b
    assert a['stress_per_trade_return_fraction']==pytest.approx(.001)
    assert a['net_return_pct_percentiles']['50']==pytest.approx(((1+.01-.001)**6-1)*100)

def test_mc_memory_batch_is_bounded():
    c=replace(CFG,mc_iterations=120)
    r=e._monte_carlo(np.zeros(10000),c,100.,.01)
    assert r['batch_paths']*10000<=200000

def test_a07_fallback_cannot_admit_rejected_candidate():
    f=bars(1000);c=replace(CFG,candidate_space={'preset':'modular_gp','oos_filters':{'net_profit_pct':{'enabled':True,'value':1e6}}},mc_iterations=100,min_is_trades=0)
    g=genome()
    met={'net_return_pct':1.,'trades':10,'max_drawdown_pct':-1.}
    def fixed_search(*args,**kw):
        kw['on_generation_end']([g]);return [(1.,g,met)],1
    dummy={'metrics':met,'daily':pd.Series([.01],index=[f.datetime[0]]),'trades':np.full(10,.001),'returns':np.zeros(150)}
    with patch.object(e,'_genetic_search',fixed_search),patch.object(e,'_iter_oos_sims',lambda *a,**k:iter([dummy])):
        with pytest.raises(e.DataValidationError,match='No candidate was admitted'):
            e._run_search_inner(f,INFO,c)

def test_a06_candidate_reports_never_evaluate_holdout_and_reuse_artifacts():
    f=bars(100);calls=[];actual=e._simulate_for_spec
    def monitored(window,*args,**kw):calls.append(len(window));return actual(window,*args,**kw)
    artifacts={'monte_carlo':{'available':False,'reason':'test'},'wfo':{'anchored':{'folds':[]},'rolling':{'folds':[],'aggregate':None,'method':'retrospective'}}}
    with patch.object(e,'_simulate_for_spec',monitored),patch.object(e,'_monte_carlo',side_effect=AssertionError('must reuse')):
        report=e.evaluate_candidate(f,INFO,CFG,genome(),validation_artifacts=artifacts)
    assert calls==[70,15]
    assert report['final_holdout_metrics'] is None
    assert report['final_holdout_daily_returns']==[]

def test_real_validation_is_unchanged_when_holdout_changes():
    f=bars(100);f['open']=100+np.sin(np.arange(100));f['close']=f.open;f['high']=f.open+.2;f['low']=f.open-.2
    other=f.copy();other.loc[85:,['open','high','low','close']]*=10
    assert e.evaluate_oos_metrics(f,INFO,CFG,genome())==e.evaluate_oos_metrics(other,INFO,CFG,genome())

def test_wfo_is_explicitly_retrospective():
    result=e._wfo(bars(1000),INFO,[genome()],CFG)
    assert result['anchored']['independent'] is False
    assert 'not independent' in result['anchored']['method']
