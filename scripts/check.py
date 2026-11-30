"""Ask the orchestrator for a background check and print the report readably.

    python scripts/check.py "Run a background check on CAND-0007"
    python scripts/check.py CAND-0011 --json        # raw NLIP reply
"""

from __future__ import annotations

import argparse
import json
import sys

import httpx

ICON = {"clear": "OK ", "flagged": "!! ", "no_record": "-- "}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("request", help='free text, e.g. "Run a background check on CAND-0007", or just CAND-0007')
    ap.add_argument("--url", default="http://localhost:8100/nlip/")
    ap.add_argument("--json", action="store_true", help="print the raw NLIP reply")
    args = ap.parse_args()

    text = args.request if " " in args.request else f"Run a background check on {args.request}"
    reply = httpx.post(args.url, json={"format": "text", "subformat": "english", "content": text},
                       timeout=600, follow_redirects=True).json()
    if args.json:
        print(json.dumps(reply, indent=2))
        return 0
    if reply["format"] == "error":
        print(f"Request refused: {reply['content']['code']}: {reply['content']['message']}")
        return 1

    r = reply["content"]
    print(f"\n{r['case_id']}  {r['candidate_id']}  status: {r['status'].upper()}"
          f"   (request understood by: {r['intake']['method']}{' / ' + r['intake']['model'] if r['intake'].get('model') else ''})\n")
    for res in r["results"]:
        p = res["provenance"]
        print(f"  {ICON[res['status']]}{res['check_type']:9s} {res['status']:9s} from {p['org']} [{p['implementation']}"
              f"{', ' + p['model'] if p['model'] else ''}]")
        print(f"       {res['summary']}")
        for f in res["findings"]:
            print(f"       - [{f['severity']}] {f['code']}: {f['detail']}")
        if res.get("remarks"):
            print(f"       remarks: {res['remarks']}")
    for e in r["errors"]:
        print(f"  XX {e['check_type']:9s} not completed: {e['error']['code']} - {e['error']['message']}")
    print("\n  Delegation trace:")
    for s in r["trace"]:
        print(f"    {s['check_type']:9s} -> {s['agent_id']:18s} attempt {s['attempt']}  {s['outcome']:24s}"
              f" {s['latency_ms']:7.1f} ms   sent: {', '.join(s['fields_sent'])}")
    print(f"\n  Summary for HR ({r['narrative']['model'] or 'template'}):\n    {r['narrative']['text']}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
