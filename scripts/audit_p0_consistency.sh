#!/usr/bin/env bash
set -euo pipefail

WEIGHTS="src/ad_leak_engine/self_improve/weights.py"
CONFIG="src/ad_leak_engine/orchestrator/config.py"
DB="src/ad_leak_engine/persistence/db.py"
PROBE="src/ad_leak_engine/leak_scan/l2_probe.py"

echo "[1] Duplicate literal keys in weights.py"
python - "$WEIGHTS" <<'PY'
import ast, collections, sys, pathlib

p = pathlib.Path(sys.argv[1])
tree = ast.parse(p.read_text(encoding="utf-8"))
found = False

for n in ast.walk(tree):
    if isinstance(n, ast.Dict):
        keys = []
        for k in n.keys:
            if isinstance(k, ast.Constant) and isinstance(k.value, str):
                keys.append(k.value)

        c = collections.Counter(keys)
        dup = {k: v for k, v in c.items() if v > 1}

        if dup:
            found = True
            print(f"DUPLICATE KEYS at line {n.lineno}: {dup}")

if not found:
    print("OK: no duplicate literal string keys")
PY

echo
echo "[2] get_settings consumers"
grep -rn "get_settings\|orchestrator\.config import\|from \.\.orchestrator\.config" src --include=*.py || echo "NONE"

echo
echo "[3] DB/settings contract"
grep -rn "DB_PATH\|db_url\|sqlite:///\|adleak\.db" src --include=*.py || true

echo
echo "[4] network_log binding census"
grep -n "requests_log = \|network_log\[\"requests\"\]\|return network_log\|page.on(\"request\"\|page.on(\"response\"" "$PROBE" | sed -n '1,160p'

echo
echo "[5] AST: returns before requests bind"
python - "$PROBE" <<'PY'
import ast, sys, pathlib

p = pathlib.Path(sys.argv[1])
tree = ast.parse(p.read_text(encoding="utf-8"))


def slice_key(sub):
    sl = sub.slice

    if isinstance(sl, ast.Constant):
        return sl.value

    if hasattr(ast, "Index") and isinstance(sl, ast.Index):
        v = sl.value
        if isinstance(v, ast.Constant):
            return v.value

    return None


for node in ast.walk(tree):
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        continue

    returns = []
    binds = []
    inits = []

    for sub in ast.walk(node):
        if isinstance(sub, ast.Return) and isinstance(sub.value, ast.Name) and sub.value.id == "network_log":
            returns.append(sub.lineno)

        if isinstance(sub, ast.Assign):
            for tgt in sub.targets:
                if isinstance(tgt, ast.Name) and tgt.id == "requests_log":
                    inits.append(sub.lineno)

                if (
                    isinstance(tgt, ast.Subscript)
                    and isinstance(tgt.value, ast.Name)
                    and tgt.value.id == "network_log"
                ):
                    if slice_key(tgt) == "requests":
                        binds.append(sub.lineno)

    if not returns:
        continue

    if not binds:
        print(
            f"{node.name}: returns network_log but no network_log['requests'] bind; "
            f"returns={returns}; requests_log_inits={inits}"
        )
    else:
        first_bind = min(binds)
        suspect = [r for r in returns if r < first_bind]
        if suspect:
            print(
                f"{node.name}: suspect return(s) before first bind; "
                f"returns={returns}; first_bind={first_bind}; suspect={suspect}; "
                f"requests_log_inits={inits}"
            )
PY

echo
echo "[6] Context around each return network_log"
grep -n 'return network_log' "$PROBE" | cut -d: -f1 | while read -r ln; do
  s=$((ln > 30 ? ln - 30 : 1))
  e=$((ln + 12))
  echo "----- return network_log line $ln -----"
  awk -v s="$s" -v e="$e" 'NR>=s && NR<=e {printf "%4d: %s\n", NR, $0}' "$PROBE"
done

echo
echo "[7] Consumers of network_log requests outside l2_probe"
grep -rn "network_log\[.requests.\]\|network_log\.get(.requests.\|\[\"requests\"\]" src --include=*.py | grep -v "l2_probe.py" || true

echo
echo "[8] Compile check"
python -m compileall -q src || true