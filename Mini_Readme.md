Daily Prospecting (Local):
./scripts/ale scan "your_niche" "US" --limit 10


(This pulls from your local DB, crawls live sites, and generates the teardown packs in the output/ folder).
Unlimited Scale (Cloud Swarm):
# Fire 5 ephemeral runners to scrape a new keyword
export MSYS_NO_PATHCONV=1
gh api --method POST -H "Accept: application/vnd.github+json" /repos/Divi-World/ad-leak-engine/actions/workflows/swarm_matrix.yml/dispatches -f ref='main' -f 'inputs[keyword]'='supplements' -f 'inputs[country]'='US'

# Wait 3 minutes, then pull the data
python scripts/aggregate_swarm.py --download


AI Training (Feedback Loop):
When a prospect replies to your outreach, feed it back to the engine to make it smarter:
./scripts/ale feedback <page_id> "Thanks, our CAPI was indeed dropping events."


System Health:
./scripts/ale test

Install the New Dependencies:
   pip install -e ".[scrape]"

Ensure Redis is Running:
If you don't have Redis installed locally, the easiest way on Windows is via Docker:
   docker run -d -p 6379:6379 redis:alpine

python -c "import redis; r = redis.Redis(host='localhost', port=6379, db=0); r.flushdb(); print('Redis Flushed')"

ps aux | grep celery

Start the Celery Worker (in a NEW terminal):
celery -A src.ad_leak_engine.orchestrator.celery_app worker --loglevel=info --pool=solo

Start Uvicorn (in your main backend terminal):
uvicorn src.ad_leak_engine.orchestrator.app:app --reload --port 8000



cd ~/Documents/Projects/Ad-Leak-Engine
source .venv/Scripts/activate
clear


Terminate the python terminal
MSYS_NO_PATHCONV=1 taskkill /F /IM python.exe

Any engineer can run the below to have the full knownledge of the system:
python tools/system_kit.py fix --src src            
python tools/system_kit.py fix --src src --apply
python tools/system_kit.py fix --src src --apply    
python -m compileall -q src/ad_leak_engine
python tools/system_kit.py inventory --src src
python tools/system_kit.py rebase --src src
python tools/system_kit.py census --src src         # C: GATE PASS
python tools/system_kit.py guard --src src          # D: PUSH GATE PASS  <-- secrets
python tools/system_kit.py ledger --src src


python tools/system_kit.py atlas --src src     # re-index: clears the kit's own 221-line drift
python tools/system_kit.py gap   --src src     # expect src_deficit=0, other_deficit shrinks
python tools/system_kit.py scope --src src     # live graph
ALE_TARGET=src/ad_leak_engine/outreach/bundle.py:107 python tools/system_kit.py brief --src src
cat AUDIT/BRIEF.md

Then, for any target you intend to change:
ALE_TARGET=src/ad_leak_engine/outreach/bundle.py:_redact_text python tools/system_kit.py brief --src src
cat AUDIT/BRIEF.md



davidarchy.com phixclothing.com pureseoul.co.uk, beautyfrombees.ca, eltamd.com