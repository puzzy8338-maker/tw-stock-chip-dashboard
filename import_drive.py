"""Import a first-time Drive folder ZIP without overwriting existing files."""
import argparse
from pathlib import Path, PurePosixPath
import zipfile
import re
import hashlib

def main():
    p=argparse.ArgumentParser()
    p.add_argument('zip')
    args=p.parse_args()
    target=Path(__file__).resolve().parent/'data'
    added=identical=0
    conflicts=[]
    with zipfile.ZipFile(args.zip) as src:
        for member in src.infolist():
            path=PurePosixPath(member.filename)
            name=path.name
            if member.is_dir() or not re.fullmatch(r'(MARKET_|TWT72U_|AGG_)[A-Za-z0-9_]+\.csv',name): continue
            dest=target/('_bulk_daily_cache' if '_bulk_daily_cache' in path.parts else '')/name
            dest.parent.mkdir(exist_ok=True,parents=True)
            raw=src.read(member)
            if dest.exists():
                if hashlib.sha256(dest.read_bytes()).digest()==hashlib.sha256(raw).digest(): identical+=1
                else: conflicts.append(str(dest))
                continue
            dest.write_bytes(raw); added+=1
    print(f'新增 {added}；相同 {identical}；衝突 {len(conflicts)}（保留舊檔）')
    for f in conflicts: print(f)
    if conflicts: raise SystemExit(1)

if __name__=='__main__': main()
