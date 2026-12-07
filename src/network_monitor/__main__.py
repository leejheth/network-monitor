import argparse
import logging
import tempfile
import time
from dataclasses import replace
from pathlib import Path
from .config import Config
from .db import Store
from .scanner import run_loop, scan
from .demo import seed
from .web import make_server


def main():
    p = argparse.ArgumentParser(description='Home Network Monitor')
    p.add_argument('command', choices=['serve','scan','scan-once','demo','init-db'])
    p.add_argument('--port', type=int)
    p.add_argument('--interface')
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    cfg = Config.from_env()
    if args.port is not None:
        if not 1 <= args.port <= 65535: p.error('Invalid port')
        cfg = replace(cfg,port=args.port)
    if args.interface: cfg = replace(cfg,interface=args.interface)
    if args.command == 'init-db':
        Store(cfg).initialize()
    elif args.command == 'scan-once':
        for d in scan(cfg): print(f'{d.ip}\t{d.mac}\t{d.vendor}')
    elif args.command == 'scan':
        run_loop(cfg)
    else:
        def serve(c, demo=False, clock=None):
            with make_server(c,demo,clock) as server:
                logging.info('Dashboard at http://127.0.0.1:%s%s',c.port,' (demo)' if demo else '')
                server.serve_forever()
        if args.command == 'demo':
            with tempfile.TemporaryDirectory(prefix='home-monitor-demo-') as directory:
                cfg = replace(cfg,db=Path(directory)/'demo.db',names=Path(directory)/'names.json')
                now = int(time.time())
                seed(cfg, now)
                serve(cfg,True,lambda:now)
        else:
            serve(cfg)


def cli():
    try:
        main()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    cli()
