"""Run every backend E2E suite against the running stubbed server and summarise.

Suites either print [PASS]/[BUG]/[FAIL] lines or record rows in api_results.json
(section, name, status, detail); both are counted. A suite that exits non-zero
is reported as CRASH.
"""
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
SUITES = ["test_api", "test_jobs", "test_jobs2", "test_regressions_all", "test_regressions2", "test_regressions3",
          "test_round3", "test_backend_r4", "test_round5", "test_sweep", "test_load", "test_burst_pooled", "test_plan_expiry", "test_money_lock", "test_app_download", "test_ai_providers", "test_books", "test_family",
          "test_plans", "test_goals_summary", "test_budget_categories", "test_devices", "test_goal_history",
          "test_calendar_dates", "test_ai_correctness", "test_app_control", "test_texts", "test_tunables", "test_user_admin", "test_admin_accounts", "test_money", "test_broadcasts", "test_ko_toe_pwar", "test_category_editor", "test_category_ids", "test_accounts", "test_account_analysis", "test_budget_figures", "test_repeats", "test_currencies", "test_plan_history", "test_family_deletions", "test_entry_races", "test_auth_codes", "test_verify_page", "test_admin_people", "test_admin_data", "test_admin_ops", "test_admin_growth", "test_admin_workflow", "test_many_users_b", "test_pdf", "test_schema_fixes", "test_save_once", "test_everyday", "test_input_limits", "test_chat_lookups"]

# A run killed mid-check can leave the fake-AI failure control behind (stubenv.FAKE_CONTROL); the stubbed
# server re-reads it on every fake call, so clear it before any suite starts.
FAKE_CONTROL = os.path.join(HERE, ".data", "fake_ai.json")
PAUSE_CONTROL = os.path.join(HERE, ".data", "pause.json")  # likewise the race pause point (stubenv.PAUSE_CONTROL)
for _control in (FAKE_CONTROL, PAUSE_CONTROL):
    for _attempt in range(20):  # on Windows a reader (the stubbed server) can briefly lock the file
        try:
            os.remove(_control)
            break
        except FileNotFoundError:
            break
        except PermissionError:
            if _attempt == 19:
                raise
            time.sleep(0.05)

res_path = os.path.join(HERE, "api_results.json")
if os.path.exists(res_path):
    os.remove(res_path)

printed = Counter()
problems = []
crashes = []
timing = {}
for name in SUITES:
    t0 = time.time()
    env = dict(os.environ, PYTHONIOENCODING="utf-8", E2E_IN_SUITE="1")  # test_category_ids' seed section needs this
    p = subprocess.run([PY, "-u", os.path.join(HERE, name + ".py")], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=env, cwd=HERE, timeout=5400)
    timing[name] = time.time() - t0
    out = p.stdout + p.stderr
    with open(os.path.join(HERE, "logs_" + name + ".txt"), "w", encoding="utf-8") as f:
        f.write(out)
    for line in out.splitlines():
        m = re.match(r"\s*\[(PASS|BUG|FAIL|INFO)\]\s*(.*)", line)
        if m:
            printed[(name, m.group(1))] += 1
            if m.group(1) in ("BUG", "FAIL"):
                problems.append(f"{name}: {line.strip()[:300]}")
    if p.returncode != 0:
        tail = "\n    ".join(out.strip().splitlines()[-6:])
        crashes.append(f"{name} exited {p.returncode}:\n    {tail}")
    print(f"--- {name}: exit {p.returncode} in {timing[name]:.0f}s", flush=True)

rows = json.load(open(res_path, encoding="utf-8"))["results"] if os.path.exists(res_path) else []
by_section = Counter((r[0], r[2]) for r in rows)
print("\n== api_results.json sections ==")
for (sec, st), n in sorted(by_section.items()):
    print(f"  {sec:36} {st:5} {n}")
print("\n== printed checks per suite ==")
for (suite, st), n in sorted(printed.items()):
    print(f"  {suite:24} {st:5} {n}")
# Suites that only print; the others also record every check in api_results.json,
# so counting their printed lines too would double-count.
PRINT_ONLY = {"test_jobs2", "test_regressions2", "test_regressions3", "test_backend_r4", "test_round5", "test_plan_expiry", "test_money_lock", "test_app_download", "test_ai_providers", "test_books", "test_family", "test_plans", "test_goals_summary", "test_budget_categories", "test_devices", "test_goal_history", "test_calendar_dates", "test_ai_correctness", "test_app_control", "test_texts", "test_tunables", "test_user_admin", "test_admin_accounts", "test_broadcasts", "test_ko_toe_pwar", "test_category_editor", "test_category_ids", "test_accounts", "test_account_analysis", "test_budget_figures", "test_repeats", "test_entry_races", "test_auth_codes", "test_verify_page", "test_admin_people", "test_admin_data", "test_admin_ops", "test_admin_growth", "test_admin_workflow", "test_many_users_b", "test_pdf", "test_schema_fixes", "test_save_once", "test_everyday", "test_chat_lookups"}
total = Counter(r[2] for r in rows)
for (suite, st), n in printed.items():
    if suite in PRINT_ONLY:
        total[st] += n
print("\nTOTAL:", dict(total))
problems = [p for p in problems if p.split(":", 1)[0] in PRINT_ONLY]
for r in rows:
    if r[2] not in ("PASS", "INFO"):
        problems.append(f"{r[0]}: {r[1]} -- {r[3][:250]}")
print(f"\n== problems ({len(problems)}) ==")
for x in problems:
    print("  " + x)
print(f"\n== crashes ({len(crashes)}) ==")
for x in crashes:
    print("  " + x)
