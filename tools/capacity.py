#!/usr/bin/env python3
"""Fleet and backend sizing from a MEASURED per-node throughput."""
import argparse, math
p = argparse.ArgumentParser()
p.add_argument("--per-node", type=float, required=True, help="measured RPS per node within the latency SLO")
p.add_argument("--target", type=float, default=1_000_000)
p.add_argument("--utilization", type=float, default=0.6)
p.add_argument("--azs", type=int, default=3)
p.add_argument("--hit-ratio", type=float, default=0.95)
p.add_argument("--write-share", type=float, default=0.05)
a = p.parse_args()
nodes = math.ceil(a.target / (a.per_node * a.utilization))
az = math.ceil(nodes * a.azs / (a.azs - 1))
reads, writes = a.target * (1 - a.write_share), a.target * a.write_share
print(f"nodes at {a.utilization:.0%} utilisation : {nodes}")
print(f"nodes surviving loss of 1 AZ : {az}")
print(f"cache misses to replicas /s  : {reads * (1 - a.hit_ratio):,.0f}")
print(f"queued writes /s             : {writes:,.0f}")
print(f"Redis ops /s (approx)        : {a.target + reads:,.0f}")
