# run_queue.ps1
# Pillar C Sequential Evaluation Queue
# IMPORTANT: DO NOT START UNTIL EXPLICIT USER INSTRUCTION

param(
    [switch]$SmokeTest
)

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
    
    # 1. Print ollama ps (guarded against stderr NativeCommandError)
    $prevEAP = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    $ollamaOutput = (ollama ps 2>&1 | Out-String).Trim()
    $ErrorActionPreference = $prevEAP
    Log-Message "Ollama Status:`n$ollamaOutput"
    
    # 2. Print skip_reason counts for latest eval_run_id
    $prevEAP = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    $pyCmd = "from backend.app.db.session import SessionLocal; from sqlalchemy import text; db=SessionLocal(); rid=db.execute(text('SELECT max(id) FROM eval_runs')).scalar(); rows=db.execute(text('SELECT skip_reason, count(*) FROM consultations WHERE eval_run_id = ' + str(rid) + ' GROUP BY 1')).fetchall(); print('EvalRun ' + str(rid) + ' skip_reasons:'); [print('  ' + str(r[0] or 'NONE') + ': ' + str(r[1])) for r in rows]; db.close()"
    $skipOutput = (& $PYTHON -c $pyCmd 2>&1 | Out-String).Trim()
    $ErrorActionPreference = $prevEAP
    Log-Message "$skipOutput"
    Log-Message "------------------------------------------------------------"
}

function Invoke-RunStep {
    param(
        [string]$step,
        [string[]]$pyArgs
    )
    Log-Message ">>> [$step] Running backend.eval.run $($pyArgs -join ' ')"
    
    # Set $ErrorActionPreference to 'Continue' around native calls so stderr output
    # (such as Python DeprecationWarnings) never triggers a fatal NativeCommandError.
    $prevEAP = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & $PYTHON -m backend.eval.run @pyArgs *>> $LOG_FILE
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prevEAP
    }
    
    # Decide success or failure only by the Python exit code.
    # Log "[time] <step> exit=<code>" after each run.
    Log-Message "$step exit=$code"
    
    if ($code -ne 0) {
        Log-Message "FATAL ERROR: Step $step failed with exit code $code. Stopping queue."
        exit $code
    }
    
    Report-RunSummary $step
}

# ---------------------------------------------------------------------------
# Smoke Test Switch: runs only 2 queries dry-run and exits
# ---------------------------------------------------------------------------
if ($SmokeTest) {
    Log-Message "=== RUNNING SMOKE TEST (-SmokeTest) ==="
    Invoke-RunStep "SmokeTest" @("--config", "full", "--split", "gold-synthetic", "--seed", "42", "--subset", "2", "--dry-run")
    Log-Message "=== SMOKE TEST COMPLETE ==="
    exit 0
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
Invoke-RunStep "Q1.1" @("--config", "full", "--split", "gold-synthetic", "--seed", "42", "--subset", "60")
Invoke-RunStep "Q1.2" @("--config", "no_ehr", "--split", "gold-synthetic", "--seed", "42", "--subset", "60")

# ---------------------------------------------------------------------------
# Q2: NoEHR45 x {full, no_ehr} (Hard failure if file missing)
# ---------------------------------------------------------------------------
Invoke-RunStep "Q2.1" @("--config", "full", "--split", "gold-synthetic", "--seed", "42", "--queries-file", $noehr_path)
Invoke-RunStep "Q2.2" @("--config", "no_ehr", "--split", "gold-synthetic", "--seed", "42", "--queries-file", $noehr_path)

# ---------------------------------------------------------------------------
# Q3: Silver-Test Family-Stratified (--per-family 10, 8 families = 80 queries) x {full, no_ehr}
# ---------------------------------------------------------------------------
Invoke-RunStep "Q3.1" @("--config", "full", "--split", "silver-test", "--seed", "42", "--subset-strategy", "family-stratified", "--per-family", "10")
Invoke-RunStep "Q3.2" @("--config", "no_ehr", "--split", "silver-test", "--seed", "42", "--subset-strategy", "family-stratified", "--per-family", "10")

Log-Message "=== PILLAR C EVALUATION QUEUE COMPLETE ==="
