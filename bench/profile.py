from collections import defaultdict
from pathlib import Path
from statistics import median
from time import perf_counter
import sys

stage = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(stage))

import httpx
from langgraph.checkpoint.postgres import PostgresSaver

from app.agent.graph import Agent
from app.config import Settings
from app.db import open_pool
from app.fleet.history import overview, vehicle_history
from app.knowledge.retrieve import Knowledge


def profile_workload():
    settings = Settings(llm_model=None)
    knowledge = Knowledge(settings)
    timings = defaultdict(list)
    examples = [
        ("B418HK98", "S-0009", "ЯМЗ-236М2", "Как проверить тепловой зазор клапанов?"),
        ("P456AT178", "S-0002", "ЯМЗ-236М2", "Какое давление масла при проверке?"),
        ("P456AT178", "S-0003", "ЯМЗ-236М2", "Как регулируют клапаны?"),
    ]
    with open_pool(settings) as pool, httpx.Client(trust_env=False) as http:
        agent = Agent(settings, http, knowledge, PostgresSaver(pool))
        for iteration in range(10):
            for vehicle_id, session_id, engine, question in examples:
                with pool.connection() as conn:
                    start = perf_counter()
                    assert len(overview(conn, "demo")["vehicles"]) == 50
                    timings["fleet"].append(perf_counter() - start)
                    start = perf_counter()
                    assert vehicle_history(conn, "demo", vehicle_id)["sessions"]
                    timings["detail"].append(perf_counter() - start)
                context = dict(fleet_id="demo", vehicle_id=vehicle_id, session_id=session_id, engine=engine)
                start = perf_counter()
                assert agent.turn("diagnose", **context)["diagnosis"]
                timings["diagnosis"].append(perf_counter() - start)
                start = perf_counter()
                knowledge.search("demo", engine, f"{question} {' ' * (iteration % 2)}")
                timings["search"].append(perf_counter() - start)
    for path, records in timings.items():
        print(f"{path}: {len(records)} samples, median {median(records) * 1000:.1f} ms")


if __name__ == "__main__":
    profile_workload()
