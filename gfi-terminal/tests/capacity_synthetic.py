"""Opt-in Windows synthetic capacity trial. Run from backend with python -B."""
import ctypes
import json
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import time

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.services.data_warehouse import duckdb_manager, import_service, parquet_reader, recovery
from app.services.analytics.analytics_utils import VALID
from app.services.analytics.market_breadth_service import MarketBreadthService
from app.services.analytics.market_turnover_service import MarketTurnoverService


def available():
    memory = (ctypes.c_ulonglong * 8)(64)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(memory):
        raise ctypes.WinError()
    return memory[2] / 2**30


def peak_mib():
    counters = (ctypes.c_size_t * 10)()
    if not ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1), counters, ctypes.sizeof(counters)):
        raise ctypes.WinError()
    return round(counters[1] / 2**20, 1)


def run(root, n):
    if n not in (100000, 1000000, 9450000) or available() < 4 or shutil.disk_usage(root).free < 15*2**30:
        raise RuntimeError("Insufficient headroom or invalid size")
    path = root / "synthetic.duckdb"
    source = root / "synthetic.parquet"
    manifest = root / "meta" / "manifest.json"
    manifest.parent.mkdir()
    with duckdb.connect() as db:
        db.execute("set threads=2")
        db.execute(f"""COPY (SELECT printf('%06d.SH',600000+i%5000) thscode,
            'CNY' currency, '1d' AS "interval", 'none' adjusted,
            1451577600000+(i//5000)*86400000 date_ms,
            p open_price,p+2 high_price,p-1 low_price,p+1 close_price,v volume,p*v turnover
            FROM (SELECT i, 5+(hash(i)%20000)/100 AS p, (hash(i+1)%10000000)::BIGINT AS v
                  FROM range({n}) t(i))) TO ? (FORMAT PARQUET, COMPRESSION ZSTD)""", [str(source)])
    manifest.write_text(json.dumps(dict(dump_id=parquet_reader.DAILY, version="synthetic",
        file_name=source.name, sha256=recovery._digest(source), row_count=n, ticker_count=5000)))
    metrics = dict(synthetic_rows=n, parquet=source.stat().st_size, peak_disk=0, spill_wal=0)
    done = threading.Event()

    def sample():
        while not done.is_set():
            sizes = {}
            try:
                for f in root.rglob("*"):
                    if f.is_file():
                        sizes[f] = f.stat().st_size
            except OSError:
                continue
            metrics["peak_disk"] = max(metrics["peak_disk"], sum(sizes.values()))
            metrics["spill_wal"] = max(metrics["spill_wal"], sum(v for k,v in sizes.items()
                                        if k not in (path,source,manifest)))
            done.wait(.1)

    monitor = threading.Thread(target=sample)
    monitor.start()
    start, cpu = time.perf_counter(), time.process_time()
    try:
        with duckdb_manager.connect(path) as db:
            db.execute("SET memory_limit='2GiB'")
            report = import_service.import_dump(db, manifest)
            assert report["written_count"] == n
        duration = time.perf_counter()-start
        metrics.update(seconds=round(duration,3), cpu_cores=round((time.process_time()-cpu)/duration,2),
                       database=path.stat().st_size)
        tick = time.perf_counter()
        with duckdb.connect(str(path), read_only=True) as db:
            assert db.sql("select count(*) from stock_daily_k").fetchone()[0] == n
            metrics["reopen_ms"] = round((time.perf_counter()-tick)*1000,2)
            db.execute("SET threads=2; SET memory_limit='2GiB'")
            assert db.sql("select count(*) from import_chunks").fetchone()[0] >= (n+65535)//65536
            for label, sql in [("stock", "select * exclude(ingested_at) from stock_daily_k where thscode='600001.SH' order by date_ms"),
                               ("breadth", MarketBreadthService.sql), ("turnover", MarketTurnoverService.sql)]:
                tick = time.perf_counter()
                rows = db.execute(f"WITH base AS (SELECT *, ({VALID}) AS valid FROM stock_daily_k) SELECT * FROM ({sql})").fetchall()
                assert len(rows) == n//5000
                metrics[label+"_ms"] = round((time.perf_counter()-tick)*1000,2)
    finally:
        done.set()
        monitor.join()
        print(metrics, "peak_MiB", peak_mib(), "available_GiB",round(available(),2),flush=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="gfi-synthetic-") as directory:
        run(Path(directory), int(sys.argv[1]))
