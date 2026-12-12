import argparse,json
from pathlib import Path
from scheduler import clock, solve,prepare
p=argparse.ArgumentParser(); p.add_argument('config',nargs='?',default=str(Path(__file__).with_name('example.json'))); p.add_argument('--output',default='result.json'); p.add_argument('--seconds',type=float,default=15); args=p.parse_args()
try:
    config=json.loads(Path(args.config).read_text()); result=solve(config,seconds=args.seconds)
except (ValueError,KeyError,TypeError) as e:
    p.exit(2,f'Invalid or infeasible input: {e}\n')
Path(args.output).write_text(json.dumps(result,indent=2)); print(result['status'])
if result['status']=='valid':
    info,_,_=prepare(config)
    for b in config['branches']:
        print('\n'+b)
        for a in result['schedule']:
            if b in info[a['course']]['branches']: print(f"{a['day']:10} {clock(a['hour'])}  {a['course']:22} {a['room']}")
    print(result['quality'])
