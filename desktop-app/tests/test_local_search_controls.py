import ast
from pathlib import Path
from types import SimpleNamespace
import pytest
import app as a

@pytest.mark.parametrize('plan,owner,production,desktop,expected',[
 ('local','local',False,False,(2,10)),('trial','user',False,False,(10,40)),
 ('starter','user',True,False,(10,40)),('local','user',False,False,(10,40)),
 ('local','local',True,False,(10,40)),('local','local',False,True,(10,40)),
 ('pro','user',True,True,(2,10))])
def test_actual_run_assignments(plan,owner,production,desktop,expected,monkeypatch):
    monkeypatch.setattr(a,'PRODUCTION',production);monkeypatch.setattr(a,'_desktop_mode',lambda:desktop)
    tree=ast.parse(Path(a.__file__).read_text())
    func=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='_execute_run')
    names={'customizable','genetic_islands','genetic_population','genetic_crossover_rate','genetic_generations'}
    nodes=[n for n in ast.walk(func) if isinstance(n,ast.Assign) and isinstance(n.targets[0],ast.Name) and n.targets[0].id in names]
    nodes.sort(key=lambda n:n.lineno)
    ns={'plan':plan,'owner_email':owner,'_custom_search_allowed':a._custom_search_allowed,'request':SimpleNamespace(genetic_islands=2,genetic_population=80,genetic_crossover_rate=.6,genetic_generations=10)}
    exec(compile(ast.Module(body=nodes,type_ignores=[]),'run-controls','exec'),ns)
    assert (ns['genetic_islands'],ns['genetic_generations'])==expected
