import random,re
import pytest
from synbai_nexus import engine as e
from synbai_nexus.mql5_export import generate_ea
from synbai_nexus.pinescript_export import generate_pinescript
from test_engine_repairs import genome

def mql(g):
    return generate_ea(g,name='Regression',strategy_id='abcd1234',risk_percent=.5,stop_loss_points=10,reward_risk=2,max_spread_points=50)

def function_body(source,name):
    # Ignore comment braces: generated function starts are unambiguous.
    start=source.index('void '+name+'()');left=source.index('{',start);depth=1;i=left+1
    while depth:
        depth += (source[i]=='{')-(source[i]=='}');i+=1
    return source[left+1:i-1]

def test_a09_disabled_guard_precedes_account_mutations():
    src=mql(genome());body=function_body(src,'OnTick')
    assert body.index('if(!EnableLiveTrading) return;')<body.index('ManageOpenPosition()')
    assert body.index('if(!EnableLiveTrading) return;')<body.index('CancelPendingStrategyOrders()')
    assert body.index('if(!EnableLiveTrading) return;')<body.index('OpenMarketPosition(')

def test_a04_mql_zero_holds_before_any_position_close():
    body=function_body(mql(genome()),'OnTick')
    assert body.index('if(signal==0) return;')<body.index('CloseStrategyPositions()')
    assert 'signal==gBlockedSignal' in body

def test_a10_pine_brackets_freeze_and_reset_for_reversals():
    src=generate_pinescript(genome(),name='Regression',strategy_id='abcd1234')
    fill=src[src.index('if newPosition'):src.index('if direction==0')]
    assert 'entryAtr:=' in fill and 'stopLevel:=' in fill and 'targetLevel:=' in fill and 'beDone:=false' in fill
    assert 'targetLevel:=anchor+direction*tpMult*entryAtr' in fill
    assert 'target = entryPrice + direction * tpMult * exitAtr' not in src
    assert 'not filledThisCalculation' in src
    # shift 1 on engine open-clock becomes shift 0 at previous Pine close.
    assert 'close[0] > entry1Ema[0]' in src

def test_pine_exports_time_filter_settings():
    src=generate_pinescript(genome(),name='Regression',strategy_id='abcd',time_filters={'session_filter':'london','skip_friday':True})
    assert 'hour(time_close,"Europe/London")>=7' in src
    assert 'dayofweek(time_close,"UTC")!=dayofweek.friday' in src

@pytest.mark.parametrize('block',e.MODULAR_GP_ENTRY_BLOCKS)
@pytest.mark.parametrize('order',e.MODULAR_GP_ORDER_BLOCKS)
def test_generate_every_modular_entry_and_order(block,order):
    g=genome(order);g['entry_conditions']=[{'block':block,'params':e._modular_gp_random_block_params(random.Random(7),block)}]
    ea=mql(g);pine=generate_pinescript(g,name='All blocks',strategy_id='abc123')
    assert '#property strict' in ea and pine.startswith('//@version=6')
    assert not re.search(r'__[A-Z][A-Z_]+__',ea)
    assert ea.count('{')==ea.count('}')
    assert 'EnableLiveTrading=false' in ea
    assert ea.count('void OnTick()')==1
    assert 'RefreshExitSlTpAtr' in ea
