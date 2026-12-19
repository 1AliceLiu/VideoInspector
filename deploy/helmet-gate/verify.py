from pathlib import Path
import sys
root = Path(sys.argv[1])
def load(name):
    lines = (root / (name + '.log')).read_text().splitlines()
    assert 'DONE' in lines and not any('Traceback' in x for x in lines)
    rows = [x.split()[1:] for x in lines if x.startswith('ROW ')]
    by_frame = {(int(s),int(f)):tuple(map(int,v)) for s,f,*v in rows}
    assert len(rows)==len(by_frame)==700
    stats = [list(map(int,x.split()[1:])) for x in lines if x.startswith('VI_GATE ')]
    if name in ['original','off']:
        assert not stats
    else:
        assert sum(x[0] for x in stats)==700
        assert sum(x[1] for x in stats)==(28 if name=='empty' else 364)
    return by_frame
a = load('original')
assert a==load('hold')==load('off')
assert all(v==(0,0,0) for v in load('empty').values())
assert sum(v[2] for v in a.values())==5
print('PASS 700 matched frames each: original/hold/off; 5 hits; mixed 364/700; black 28/700')
