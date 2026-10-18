# run_queue.ps1
# Pillar C Sequential Evaluation Queue
# IMPORTANT: DO NOT START UNTIL EXPLICIT USER INSTRUCTION

$ErrorActionPreference = "Stop"
$PYTHON = ".\.venv\Scripts\python.exe"
$LOG_FILE = "data\reports\run_queue.log"

# Ensure reports directory exists
New-Item -ItemType Directory -Force -Path "data\reports" | Out-Null

function Log-Message {
    param([string]$msg)
    $ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    $line = "[$ts] $msg"
    Write-Host $line
    Add-Content -Path $LOG_FILE -Value $line
}

function Report-RunSummary {
    param([string]$label)
    Log-Message "------------------------------------------------------------"
    Log-Message "Post-run telemetry and status for $label"
    Log-Message "------------------------------------------------------------"
    
    # 1. Print ollama ps
    $ollamaOutput = (ollama ps 2>&1 | Out-String).Trim()
    Log-Message "Ollama Status:`n$ollamaOutput"
    
    # 2. Print skip_reason counts for latest eval_run_id
    $skipOutput = (& $PYTHON -c "from backend.app.db.session import SessionLocal; from sqlalchemy import text; db=SessionLocal(); rid=db.execute(text('SELECT max(id) FROM eval_runs')).scalar(); rows=db.execute(text(f'SELECT COALESCE(skip_reason, ''NONE'') AS reason, count(*) FROM consultations WHERE eval_run_id = {rid} GROUP BY 1')).fetchall(); print(f'EvalRun {rid} skip_reasons:'); [print(f'  {r[0]}: {r[1]}') for r in rows]; db.close()" 2>&1 | Out-String).Trim()
    Log-Message "$skipOutput"
    Log-Message "------------------------------------------------------------"
}

Log-Message "=== STARTING PILLAR C EVALUATION QUEUE ==="

# ---------------------------------------------------------------------------
# Strict Input File Verification (Hard failure if any missing)
# ---------------------------------------------------------------------------
$pilot_path = "data\annotation\gold_synthetic_pilot.jsonl"
$noehr_path = "data\annotation\queries_noehr_45.jsonl"
$silver_path = "data\queries\silver.jsonl"

foreach ($f in @($pilot_path, $noehr_path, $silver_path)) {
    if (-not (Test-Path $f)) {
        Log-Message "FATAL ERROR: Required input file '$f' is missing!"
        throw "Hard failure: missing input file $f"
        exit 1
    }
}

# ---------------------------------------------------------------------------
# Q1: Pilot (60 queries) x {full, no_ehr}
# ---------------------------------------------------------------------------
Log-Message ">>> [Q1.1] Running Pilot (split=gold-synthetic, config=full, subset=60)"
& $PYTHON -m backend.eval.run --config full --split gold-synthetic --seed 42 --subset 60 *>> $LOG_FILE
Log-Message ">>> [Q1.1] Finished Pilot full"
Report-RunSummary "Q1.1 Pilot (full)"

Log-Message ">>> [Q1.2] Running Pilot (split=gold-synthetic, config=no_ehr, subset=60)"
& $PYTHON -m backend.eval.run --config no_ehr --split gold-synthetic --seed 42 --subset 60 *>> $LOG_FILE
Log-Message ">>> [Q1.2] Finished Pilot no_ehr"
Report-RunSummary "Q1.2 Pilot (no_ehr)"

# ---------------------------------------------------------------------------
# Q2: NoEHR45 x {full, no_ehr} (Hard failure if file missing)
# ---------------------------------------------------------------------------
Log-Message ">>> [Q2.1] Running NoEHR45 (config=full, queries_file=$noehr_path)"
& $PYTHON -m backend.eval.run --config full --split gold-synthetic --seed 42 --queries-file $noehr_path *>> $LOG_FILE
Log-Message ">>> [Q2.1] Finished NoEHR45 full"
Report-RunSummary "Q2.1 NoEHR45 (full)"

Log-Message ">>> [Q2.2] Running NoEHR45 (config=no_ehr, queries_file=$noehr_path)"
& $PYTHON -m backend.eval.run --config no_ehr --split gold-synthetic --seed 42 --queries-file $noehr_path *>> $LOG_FILE
Log-Message ">>> [Q2.2] Finished NoEHR45 no_ehr"
Report-RunSummary "Q2.2 NoEHR45 (no_ehr)"

# ---------------------------------------------------------------------------
# Q3: Silver-Test Family-Stratified (--per-family 10, 8 families = 80 queries) x {full, no_ehr}
# ---------------------------------------------------------------------------
Log-Message ">>> [Q3.1] Running Silver-Test Stratified (config=full, per-family=10)"
& $PYTHON -m backend.eval.run --config full --split silver-test --seed 42 --subset-strategy family-stratified --per-family 10 *>> $LOG_FILE
Log-Message ">>> [Q3.1] Finished Silver-Test full"
Report-RunSummary "Q3.1 Silver-Test (full)"

Log-Message ">>> [Q3.2] Running Silver-Test Stratified (config=no_ehr, per-family=10)"
& $PYTHON -m backend.eval.run --config no_ehr --split silver-test --seed 42 --subset-strategy family-stratified --per-family 10 *>> $LOG_FILE
Log-Message ">>> [Q3.2] Finished Silver-Test no_ehr"
Report-RunSummary "Q3.2 Silver-Test (no_ehr)"

Log-Message "=== PILLAR C EVALUATION QUEUE COMPLETE ==="
