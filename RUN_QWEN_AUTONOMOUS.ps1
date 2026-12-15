# SA Viral Bot Step 3 (pre-existing untracked source guard fix V4) - bounded DEV-only OpenCode orchestration
# Requires Windows PowerShell 5.1+, Git, Python 3.11, OpenCode v2 and an existing SSH tunnel.
# Performs at most one architect->engineer->reviewer implementation batch, NOT publishing or production.
[CmdletBinding()]
param(
    [ValidateRange(1,180)][int]$MaxMinutes = 60,
    [ValidateRange(0.50,22.00)][double]$SessionBudgetUsd = 1.50,
    [switch]$Resume,
    [switch]$SelfTest
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$Dev = 'C:\Users\Bulel\sa_viral_bot_dev_planv2_gate_20261014_172223'
$ExpectedBranch = 'qwen-runpod-dev'
$Model = 'runpod/qwen3.8:27b'  # Explicitly verified custom provider; upstream Ollama ID is qwen3.8:27b.
$Work = Join-Path $Dev '.autonomy'
$script:LastStdoutPath = ''
$Report = Join-Path $Work 'acceptance_report.md'
$Log = Join-Path $Work 'loop_log.jsonl'
$StatePath = Join-Path $Work 'stage_state.json'
$Rate = 1.01
$OldConfig = $env:OPENCODE_CONFIG_CONTENT
$Started = [DateTime]::UtcNow
$Ceiling = $Started.AddMinutes([Math]::Min(180, [Math]::Min($MaxMinutes, 60 * $SessionBudgetUsd / $Rate)))
$Stages = @('architect','engineer','reviewer')
$AllowedNew = @('tools/quality_loop/loop_controller.py', 'tests/test_quality_loop.py')
# Six files predate this launcher, per the owner's 2026-11-07 source-guard failure.
# They are NOT authorized engineer edits. Hash-lock and back up any that exist.
$script:PreExistingKnown = @(
    'tools/quality_loop/advisor.py',
    'tools/quality_loop/git_guard.py',
    'tools/quality_loop/judges.py',
    'tools/quality_loop/loop_config.json',
    'tools/quality_loop/metrics.py',
    'tools/quality_loop/rubric.schema.json'
)
$script:PreExistingHashes = @{}
$script:PreExistingBackupRoot = Join-Path $Work 'rollback\preexisting_untracked'


function Log-Event([string]$Event, [hashtable]$Data = @{}) {
    $record = [ordered]@{utc=[DateTime]::UtcNow.ToString('o'); event=$Event; data=$Data}
    ($record | ConvertTo-Json -Compress -Depth 9) | Add-Content -LiteralPath $Log -Encoding UTF8
    Write-Host "[$Event] $(if($Data.ContainsKey('status')){$Data['status']}else{'-'})" 
}
function Invoke-Git([string[]]$Arguments) {
    $result = & git -C $Dev @Arguments 2>&1
    if ($LASTEXITCODE -ne 0) { throw "git $($Arguments -join ' ') failed: $($result -join ' ')" }
    if ($null -eq $result) { return }
    return @($result | Where-Object { $_ -ne $null -and [string]$_ -ne '' })
}
function Test-Deadline {
    if ([DateTime]::UtcNow -ge $Ceiling) { throw 'STOP_TIME_OR_SPEND_CAP' }
}
function Verify-Scope {
    if (-not (Test-Path -LiteralPath $Dev -PathType Container)) { throw 'DEV_NOT_FOUND' }
    $resolved = (Resolve-Path -LiteralPath $Dev).Path.TrimEnd('\')
    if ($resolved -ne $Dev.TrimEnd('\')) { throw 'DEV_PATH_MISMATCH' }
    if (((Invoke-Git @('rev-parse','--show-toplevel') | Select-Object -First 1).Trim() -replace '/', '\') -ne $resolved) {
        throw 'GIT_ROOT_MISMATCH'
    }
    if ((Invoke-Git @('branch','--show-current') | Select-Object -First 1).Trim() -ne $ExpectedBranch) { throw 'WRONG_BRANCH' }
    & git -C $Dev merge-base --is-ancestor '9ec922e' 'HEAD' 2>$null
    if ($LASTEXITCODE -ne 0) { throw 'BASELINE_NOT_ANCESTOR' }
    $tracked = @(Invoke-Git @('status','--porcelain','--untracked-files=no'))
    if ($tracked.Count -gt 0) { throw "TRACKED_WORKTREE_DIRTY: $($tracked.Count)" }
}
function Read-ArchitectureMap {
    $path = Join-Path $Work 'arch_map.json'
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw 'ARCH_MAP_MISSING' }
    $map = Get-Content -LiteralPath $path -Raw -Encoding UTF8 | ConvertFrom-Json
    foreach ($field in @('git_branch','git_commit','modules','dependency_edges','parse_errors')) {
        if ($map.PSObject.Properties.Name -notcontains $field) { throw "ARCH_MAP_SCHEMA_MISSING=$field" }
    }
    if ([string]$map.git_branch -ne $ExpectedBranch) { throw 'ARCH_MAP_BRANCH_MISMATCH' }
    if (-not ([string]$map.git_commit).StartsWith('9ec922e')) { throw 'ARCH_MAP_BASELINE_MISMATCH' }
    if (@($map.parse_errors).Count -gt 0) { throw 'ARCH_MAP_PARSE_ERRORS' }
    return $map
}
function Get-DirtyTracked {
    return @(& git -C $Dev diff --name-only HEAD -- | Where-Object { $_ })
}
function Get-NewAllowed {
    $out = @()
    foreach ($relative in $AllowedNew) {
        $full = Join-Path $Dev ($relative.Replace('/', '\'))
        if (Test-Path -LiteralPath $full -PathType Leaf) {
            $existing = & git -C $Dev ls-files --error-unmatch -- $relative 2>$null
            if ($LASTEXITCODE -ne 0) { $out += $relative }
        }
    }
    return @($out)
}
function Get-QualityUntracked {
    # This list is taken from Git itself; ignored .autonomy state isn't included.
    return @(& git -C $Dev ls-files --others --exclude-standard -- 'tools/quality_loop' 'tests/test_quality_loop.py' | Where-Object { $_ })
}
function Initialize-PreExistingGuard {
    $script:PreExistingHashes = @{}
    $present = @(Get-QualityUntracked)
    $unexpected = @($present | Where-Object { $_ -notin $AllowedNew -and $_ -notin $script:PreExistingKnown })
    if ($unexpected.Count) { throw "UNRECOGNIZED_PREEXISTING_SOURCE=$($unexpected -join ',')" }
    [void](New-Item -ItemType Directory -Path $script:PreExistingBackupRoot -Force)
    foreach ($relative in $script:PreExistingKnown) {
        if ($relative -notin $present) { continue }
        $full = Join-Path $Dev ($relative.Replace('/', '\'))
        if (-not (Test-Path -LiteralPath $full -PathType Leaf)) { throw "PREEXISTING_SOURCE_NOT_FILE=$relative" }
        if ((Get-Item -LiteralPath $full -Force).LinkType) { throw "PREEXISTING_SOURCE_SYMLINK=$relative" }
        $script:PreExistingHashes[$relative] = (Get-FileHash -LiteralPath $full -Algorithm SHA256).Hash
        Copy-Item -LiteralPath $full -Destination (Join-Path $script:PreExistingBackupRoot ([IO.Path]::GetFileName($full))) -Force
    }
    Log-Event 'PREEXISTING_SOURCE_GUARD' @{status='PASS'; count=$script:PreExistingHashes.Count; mode='SHA256_LOCKED_NO_EDITS'}
}
function Assert-PreExistingUnchanged {
    $present = @(Get-QualityUntracked)
    $unexpected = @($present | Where-Object { $_ -notin $AllowedNew -and -not $script:PreExistingHashes.ContainsKey([string]$_) })
    if ($unexpected.Count) { throw "UNEXPECTED_NEW_SOURCE=$($unexpected -join ',')" }
    foreach ($relative in @($script:PreExistingHashes.Keys)) {
        if ($relative -notin $present) { throw "PREEXISTING_SOURCE_REMOVED=$relative" }
        $full = Join-Path $Dev ($relative.Replace('/', '\'))
        if (-not (Test-Path -LiteralPath $full -PathType Leaf)) { throw "PREEXISTING_SOURCE_REMOVED=$relative" }
        $actual = (Get-FileHash -LiteralPath $full -Algorithm SHA256).Hash
        if ($actual -ne $script:PreExistingHashes[$relative]) { throw "PREEXISTING_SOURCE_CHANGED=$relative" }
    }
}
function Verify-Changes([string]$Stage, [string[]]$PreviouslyExistingNew) {
    $changed = @(Get-DirtyTracked)
    $created = @(Get-NewAllowed | Where-Object { $_ -notin $PreviouslyExistingNew })
    $all = @($changed + $created)
    $unauthorized = @($all | Where-Object { $_ -notin $AllowedNew })
    if ($unauthorized.Count) { throw "UNAUTHORIZED_TRACKED_CHANGE=$($unauthorized -join ',')" }
    if ($all.Count -gt 2) { throw 'MORE_THAN_TWO_SOURCE_FILES_CHANGED' }
    if ($Stage -ne 'engineer' -and $all.Count) { throw "NON_ENGINEER_SOURCE_CHANGE=$($all -join ',')" }
    # Pre-existing untracked quality-loop files are allowed to EXIST, not to change.
    # Unknown newly-created files still fail closed.
    Assert-PreExistingUnchanged
    return @($all)
}
function Restore-Attempt([string[]]$PreviouslyExistingNew) {
    # Precondition: the tracked tree was clean before this stage. Never use reset --hard.
    $dirty = @(Get-DirtyTracked)
    if ($dirty.Count) {
        & git -C $Dev restore --staged --worktree -- .
        if ($LASTEXITCODE -ne 0) { throw 'GIT_RESTORE_FAILED' }
    }
    foreach ($name in @(Get-NewAllowed | Where-Object { $_ -notin $PreviouslyExistingNew })) {
        if ($name -notin $AllowedNew) { throw 'ROLLBACK_PATH_NOT_ALLOWED' }
        $file = Join-Path $Dev ($name.Replace('/', '\'))
        Remove-Item -LiteralPath $file -Force -ErrorAction Stop
    }
    # Restore the original bytes of the six pre-existing, untracked quality-loop files
    # if the agent altered them. Never delete these pre-existing files on rollback.
    foreach ($relative in @($script:PreExistingHashes.Keys)) {
        $target = Join-Path $Dev ($relative.Replace('/', '\'))
        $backup = Join-Path $script:PreExistingBackupRoot ([IO.Path]::GetFileName($target))
        if (-not (Test-Path -LiteralPath $backup -PathType Leaf)) { throw "PROTECTED_BACKUP_MISSING=$relative" }
        $backupHash = (Get-FileHash -LiteralPath $backup -Algorithm SHA256).Hash
        if ($backupHash -ne $script:PreExistingHashes[$relative]) { throw "PROTECTED_BACKUP_DRIFT=$relative" }
        if ((Test-Path -LiteralPath $target -PathType Leaf) -and (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash -eq $backupHash) { continue }
        Copy-Item -LiteralPath $backup -Destination $target -Force
        if ((Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash -ne $backupHash) { throw "PREEXISTING_RESTORE_FAILED=$relative" }
        Log-Event 'PREEXISTING_SOURCE_RESTORED' @{status='PASS'; file=$relative}
    }
}
function Run-Process([string]$Label, [string]$CommandText, [int]$Minutes) {
    Test-Deadline
    $stamp = [DateTime]::UtcNow.ToString('yyyyMMdd_HHmmss_fff')
    $out = Join-Path $Work ("$Label" + "_$stamp.stdout.log")
    $err = Join-Path $Work ("$Label" + "_$stamp.stderr.log")
    $commandFile = Join-Path $Work ("$Label" + "_$stamp.run.ps1")
    $receipt = Join-Path $Work ("$Label" + "_$stamp.exit.txt")
    $remaining = [Math]::Floor(($Ceiling - [DateTime]::UtcNow).TotalSeconds)
    if ($remaining -lt 20) { throw 'STOP_TIME_OR_SPEND_CAP' }
    $allowedSeconds = [int][Math]::Min($remaining, 60 * $Minutes)
    $script:LastStdoutPath = $out

    # An explicit exit-code receipt is mandatory.  Start-Process -PassThru
    # occasionally exposes a null ExitCode in Windows PowerShell 5.1 even
    # after WaitForExit(); null must never be interpreted as failure or PASS.
    # All command bodies intentionally RETURN; only this wrapper calls exit.
    $wrapped = @"
`$ErrorActionPreference = 'Stop'
`$code = 0
try {
$CommandText
    if (`$null -ne `$LASTEXITCODE) { `$code = [int]`$LASTEXITCODE }
} catch {
    [Console]::Error.WriteLine(`$_.Exception.ToString())
    `$code = 1
} finally {
    [System.IO.File]::WriteAllText('$receipt', [string]`$code, [System.Text.Encoding]::ASCII)
}
exit `$code
"@
    [System.IO.File]::WriteAllText($commandFile, $wrapped, (New-Object System.Text.UTF8Encoding($false)))
    $p = Start-Process -FilePath 'powershell.exe' -WorkingDirectory $Dev -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-File', ('"' + $commandFile + '"')) -PassThru -RedirectStandardOutput $out -RedirectStandardError $err -WindowStyle Hidden
    $finished = $p.WaitForExit($allowedSeconds * 1000)
    if (-not $finished) {
        & taskkill.exe /T /F /PID $p.Id *> $null
        Log-Event 'PROCESS_TIMEOUT' @{label=$Label; status='FAIL'; out=$out; err=$err}
        throw "PROCESS_TIMEOUT=$Label"
    }
    $p.Refresh()
    if (-not (Test-Path -LiteralPath $receipt -PathType Leaf)) {
        Log-Event 'PROCESS_RESULT' @{label=$Label;status='FAIL';exit='MISSING_RECEIPT';stdout=$out;stderr=$err}
        throw "PROCESS_EXIT_RECEIPT_MISSING=$Label"
    }
    $rawExit = (Get-Content -LiteralPath $receipt -Raw -Encoding ASCII).Trim()
    [int]$exitCode = 0
    if (-not [int]::TryParse($rawExit, [ref]$exitCode)) {
        throw "PROCESS_EXIT_RECEIPT_INVALID=$Label"
    }
    if ($null -ne $p.ExitCode -and $p.ExitCode -ne $exitCode) {
        throw "PROCESS_EXIT_RECEIPT_CONFLICT=$Label"
    }
    Log-Event 'PROCESS_RESULT' @{label=$Label;status=$(if($exitCode -eq 0){'PASS'}else{'FAIL'});exit=$exitCode;stdout=$out;stderr=$err}
    return [int]$exitCode
}
function Run-Tests([string]$Stage, [int]$Attempt) {
    $suite = if ($Stage -eq 'engineer' -or $Stage -eq 'reviewer') {
        'tests/test_quality_loop.py'
    } else {
        'tests/test_native_local_integration.py'
    }
    if (-not (Test-Path (Join-Path $Dev $suite))) { throw "REQUIRED_TEST_MISSING=$suite" }
    $cmd = @"
Set-Location -LiteralPath '$Dev'
& py -3.11 -m pytest -q '$suite'
# The Run-Process wrapper records the external exit code.
"@
    $exit = Run-Process "pytest_${Stage}_${Attempt}" $cmd 8
    if ($exit -ne 0) { throw "PYTEST_FAILED=$Stage" }
}
function Commit-Changes([string]$Stage, [string[]]$Files) {
    if (-not $Files.Count) { Log-Event 'NO_CHANGES' @{status='PASS';stage=$Stage}; return '' }
    $pathspecs = @($Files | ForEach-Object { ":(literal)$_" })
    [void](Invoke-Git (@('add','--') + $pathspecs))
    $staged = @(Invoke-Git @('diff','--cached','--name-only'))
    if (@($staged | Where-Object { $_ -notin $Files }).Count) { throw 'STAGED_UNAUTHORIZED_FILE' }
    $message = "autonomy: $Stage verified batch"
    [void](Invoke-Git @('-c','user.name=SA Viral Bot Qwen','-c','user.email=local-autonomy@localhost.invalid','commit','-m',$message))
    $hash = (Invoke-Git @('rev-parse','--short','HEAD') | Select-Object -First 1).Trim()
    Log-Event 'GIT_COMMIT' @{status='PASS'; stage=$Stage; hash=$hash; files=$Files}
    return $hash
}
function Make-Config {
    $rules = New-Object System.Collections.ArrayList
    $items = @(
        @('read','*','allow'), @('glob','*','allow'), @('grep','*','allow'),
        @('edit','*','allow'), @('shell','*','allow'), @('subagent','*','allow'),
        @('external_directory','*','deny'), @('webfetch','*','deny'), @('websearch','*','deny'),
        @('read','*.env*','deny'), @('read','config.json','deny'), @('read','*/config.json','deny'),
        @('read','*credentials*','deny'), @('read','*token*','deny'),
        @('edit','*.env*','deny'), @('edit','config.json','deny'), @('edit','*/config.json','deny'),
        @('edit','*credentials*','deny'), @('edit','*token*','deny'),
        @('shell','git push*','deny'), @('shell','git remote*','deny'),
        @('shell','git reset --hard*','deny'), @('shell','git commit*','deny'),
        @('shell','git add*','deny'), @('shell','git checkout*','deny'), @('shell','git switch*','deny'),
        @('shell','git restore*','deny'), @('shell','git clean*','deny'), @('shell','git revert*','deny'),
        @('shell','*runpodctl*','deny'),
        @('shell','*shutdown*','deny'), @('shell','*rm -rf*','deny'),
        @('shell','*upload*','deny'), @('shell','*publish*','deny')
    )
    foreach ($i in $items) { [void]$rules.Add(@{action=$i[0];resource=$i[1];effect=$i[2]}) }
    $reviewRules = @(
        @{action='edit';resource='*';effect='deny'},
        @{action='shell';resource='*';effect='deny'}
    )
    $architect = @{ description='DEV architecture planner'; mode='all'; model=$Model; steps=14;
        system='Read only project architecture. Return a concise plain-text architecture plan in your final answer. Never edit files or run commands. Never read secrets or access production.';
        permissions=$reviewRules }
    $reviewer = @{ description='DEV reviewer, not independent video judge'; mode='all'; model=$Model; steps=16;
        system='Read-only technical reviewer. Return REVIEW_STATUS=PASS or REVIEW_STATUS=FAIL on its own line, followed by actionable findings grounded in code and test logs. Do not edit files or run commands. You are the same model as engineer, not an independent judge.';
        permissions=$reviewRules }
    $engineer = @{ description='DEV implementation worker'; mode='primary'; model=$Model; steps=32;
        system='Implement exactly the bounded task. Only change tools/quality_loop/loop_controller.py and tests/test_quality_loop.py; no other files, no uploads, no production, no secrets. Execute local tests; report executed results.' }
    $cfg = @{
        model=$Model
        providers=@{runpod=@{name='RunPod Qwen';package='@opencode/ai/providers/openai-compatible';settings=@{baseURL='http://127.0.0.1:11434/v1';apiKey='ollama'};models=@{'qwen3.8:27b'=@{modelID='qwen3.8:27b';limit=@{context=65536;output=8192}}}}}
        permissions=@($rules.ToArray()); agents=@{architect=$architect;engineer=$engineer;reviewer=$reviewer}
        compaction=@{auto=$false}
    }
    return ($cfg | ConvertTo-Json -Depth 20 -Compress)
}
function Stage-Prompt([string]$Stage) {
    switch ($Stage) {
        'architect' { return @'
SA VIRAL BOT: AUTONOMY STAGE 1 / ARCHITECT.
Read .autonomy/arch_focus.json (metadata only) and up to two relevant modules, with no secrets.
Return a concise plan with exact interfaces for a bounded three-state controller: PENDING, RUNNING, ACCEPTED or REJECTED, and a testable stop policy. Plan only two files: tools/quality_loop/loop_controller.py and tests/test_quality_loop.py. Include API signatures, testing strategy, and no production/queue/network access. Do not edit any files. The controller saves your reply to .autonomy/architecture_plan.md. Stop after the plan.
'@
        }
        'engineer' { return @'
SA VIRAL BOT: AUTONOMY STAGE 2 / ENGINEER.
Read .autonomy/architecture_plan.md and .autonomy/arch_focus.json. Implement a functional DEV-only bounded task-state controller in tools/quality_loop/loop_controller.py and its comprehensive offline failure/rollback state-transition tests in tests/test_quality_loop.py. At most these two new files; NO edits to bot.py, production_controller.py, configs or any existing files. Include persistent JSON checkpoint writes with atomic replace, max six iterations, two consecutive non-improvements, 8-read stall, timeout, and rollback decision state. The implementation must not start providers, RunPod, queues or publishing. Use only standard Python library in the controller and pytest for tests. Verify Python syntax and run the focused tests. End with a concise summary.
'@
        }
        'reviewer' { return @'
SA VIRAL BOT: AUTONOMY STAGE 3 / REVIEWER.
Inspect tools/quality_loop/loop_controller.py and tests/test_quality_loop.py together with .autonomy/architecture_plan.md and test reports inside .autonomy. Do not edit any source or run commands. Return REVIEW_STATUS=PASS or REVIEW_STATUS=FAIL as a separate line, followed by findings grounded in code and executed test logs. The controller saves your reply. Review the six-iteration cap, failure handling, atomic state persistence, no external side effects, and recovery. This is same-model technical review, NOT independent quality judging. Stop after report is written.
'@
        }
    }
}
function Stage-Shell([string]$Stage, [string]$PromptFile) {
    return @"
Set-Location -LiteralPath '$Dev'
`$prompt = Get-Content -LiteralPath '$PromptFile' -Raw -Encoding UTF8
& opencode run --standalone --auto --agent $Stage --model '$Model' `$prompt
# The Run-Process wrapper records the external exit code.
"@
}


if ($SelfTest) {
    try {
        Verify-Scope
        $arch = Read-ArchitectureMap
        if (@($arch.modules).Count -lt 1) { throw 'ARCH_MAP_EMPTY' }
        $cfg = Make-Config | ConvertFrom-Json
        if ($cfg.model -ne $Model) { throw 'MODEL_INCONSISTENT' }
        if (@($cfg.agents.PSObject.Properties).Count -lt 3) { throw 'AGENT_COUNT_INVALID' }
        if ((Stage-Prompt 'architect').Length -lt 80) { throw 'ARCHITECT_PROMPT_EMPTY' }
        if ((Stage-Prompt 'engineer').Length -lt 80) { throw 'ENGINEER_PROMPT_EMPTY' }
        if ((Stage-Prompt 'reviewer').Length -lt 80) { throw 'REVIEWER_PROMPT_EMPTY' }
        if (@(Get-DirtyTracked).Count -ne 0) { throw 'WORKTREE_NOT_CLEAN' }
        [void](New-Item -ItemType Directory -Path $Work -Force)
        Initialize-PreExistingGuard
        Assert-PreExistingUnchanged
        Write-Host "PREEXISTING_SOURCE_GUARD=PASS; FILES=$($script:PreExistingHashes.Count)"
        $passCode = Run-Process 'selftest_rc_pass' 'Write-Output "CHILD_PASS"; $global:LASTEXITCODE=0' 1
        $failCode = Run-Process 'selftest_rc_fail' 'Write-Output "CHILD_EXPECTED_FAIL"; $global:LASTEXITCODE=7' 1
        if ($passCode -ne 0 -or $failCode -ne 7) { throw 'SUBPROCESS_RECEIPT_SELFTEST_FAILED' }
        Write-Host 'SUBPROCESS_RECEIPT_SELFTEST=PASS'
        Write-Host 'LAUNCHER_SELFTEST=PASS'
        Write-Host "MODEL=$Model"
        Write-Host 'PRODUCTION=NOT_ACCESSED'
        exit 0
    } catch {
        Write-Host "LAUNCHER_SELFTEST=FAIL: $($_.Exception.Message)"
        exit 1
    }
}

$Failure = $null
$state = $null
try {
    Verify-Scope
    $architecture = Read-ArchitectureMap
    $targets = @('bot.py','production_controller.py','edit_compiler.py','sources/native_local_production.py')
    $focus = @{ baseline=$architecture.git_commit; modules=@($architecture.modules | Where-Object { $_.file -in $targets }); dependency_edges=@($architecture.dependency_edges | Where-Object { $_.from -in $targets }) }
    [System.IO.File]::WriteAllText((Join-Path $Work 'arch_focus.json'), ($focus | ConvertTo-Json -Depth 20), (New-Object System.Text.UTF8Encoding($false)))
    if (-not (Get-Command 'opencode' -ErrorAction SilentlyContinue)) { throw 'OPENCODE_NOT_INSTALLED' }
    if (-not (Get-Command 'py' -ErrorAction SilentlyContinue)) { throw 'PY_LAUNCHER_NOT_FOUND' }
    $tags = Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/tags' -TimeoutSec 8
    if ('qwen3.8:27b' -notin @($tags.models.name)) { throw 'RUNPOD_TUNNEL_OR_MODEL_MISSING' }
    [void](New-Item -ItemType Directory -Path $Work -Force)
    Initialize-PreExistingGuard
    Assert-PreExistingUnchanged
    $env:OPENCODE_CONFIG_CONTENT = Make-Config
    $state = @{ completed=@(); started=$Started.ToString('o'); branch=$ExpectedBranch; baseline='9ec922e'; engineer_commit='' }
    if ($Resume -and (Test-Path -LiteralPath $StatePath)) {
        $prior = Get-Content -LiteralPath $StatePath -Raw | ConvertFrom-Json
        $state.completed = @($prior.completed)
        $state.engineer_commit = [string]$prior.engineer_commit
    }
    Log-Event 'SESSION_START' @{status='PASS';maxMinutes=$MaxMinutes;budgetUsd=$SessionBudgetUsd;costRate=$Rate;mode='DEV_ONLY'}
    foreach ($stage in $Stages) {
        if ($stage -in $state.completed) { Log-Event 'STAGE_RESUMED_SKIP' @{status='PASS';stage=$stage}; continue }
        Test-Deadline
        Verify-Scope
        $attemptSuccess = $false
        $before = @(Get-NewAllowed)
        $stageCommit = ''
        # The previous V2 run produced valid architect text twice, but the
        # launcher incorrectly recorded null for the completed child exit.
        # Reuse that read-only plan once instead of paying for a third call.
        if ($stage -eq 'architect') {
            $priorPlans = @(Get-ChildItem -LiteralPath $Work -Filter 'opencode_architect_*.stdout.log' -File |
                Sort-Object LastWriteTime -Descending)
            foreach ($priorPlan in $priorPlans) {
                $text = Get-Content -LiteralPath $priorPlan.FullName -Raw -Encoding UTF8
                if ($text.Length -ge 500 -and
                    $text.Contains('loop_controller.py') -and
                    $text.Contains('test_quality_loop.py') -and
                    @(Verify-Changes $stage $before).Count -eq 0) {
                    [System.IO.File]::WriteAllText((Join-Path $Work 'architecture_plan.md'), $text, (New-Object System.Text.UTF8Encoding($false)))
                    Run-Tests $stage 0
                    $state.completed += $stage
                    $state | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $StatePath -Encoding UTF8
                    Log-Event 'ARCHITECT_PLAN_REUSED' @{status='PASS';file=$priorPlan.FullName}
                    $attemptSuccess = $true
                    break
                }
            }
            if ($attemptSuccess) { continue }
        }
        for ($attempt=1; $attempt -le 2; $attempt++) {
            Test-Deadline
            Log-Event 'STAGE_BEGIN' @{status='RUNNING';stage=$stage;attempt=$attempt}
            $snapshot = Join-Path $Work ("rollback\${stage}_${attempt}")
            [void](New-Item -ItemType Directory -Path $snapshot -Force)
            (Invoke-Git @('rev-parse','HEAD') | Select-Object -First 1) | Set-Content -LiteralPath (Join-Path $snapshot 'preedit_commit.txt') -Encoding ASCII
            foreach ($relative in $AllowedNew) {
                $original = Join-Path $Dev ($relative.Replace('/', '\'))
                if (Test-Path -LiteralPath $original -PathType Leaf) {
                    Copy-Item -LiteralPath $original -Destination (Join-Path $snapshot ([IO.Path]::GetFileName($original))) -Force
                }
            }
            $promptFile = Join-Path $Work ("prompt_${stage}_${attempt}.txt")
            [System.IO.File]::WriteAllText($promptFile, (Stage-Prompt $stage), (New-Object System.Text.UTF8Encoding($false)))
            try {
                $rc = Run-Process "opencode_${stage}_${attempt}" (Stage-Shell $stage $promptFile) 35
                if ($rc -ne 0) { throw "OPENCODE_NONZERO=$rc" }
                $diff = @(Verify-Changes $stage $before)
                if ($stage -eq 'architect') {
                    $answer = Get-Content -LiteralPath $script:LastStdoutPath -Raw -Encoding UTF8
                    if ($answer.Length -lt 150) { throw 'ARCHITECT_PLAN_TOO_SHORT' }
                    [System.IO.File]::WriteAllText((Join-Path $Work 'architecture_plan.md'), $answer, (New-Object System.Text.UTF8Encoding($false)))
                }
                if ($stage -eq 'engineer' -and $diff.Count -ne 2) { throw 'ENGINEER_DID_NOT_CREATE_BOTH_FILES' }
                if ($stage -eq 'reviewer') {
                    $answer = Get-Content -LiteralPath $script:LastStdoutPath -Raw -Encoding UTF8
                    [System.IO.File]::WriteAllText($Report, $answer, (New-Object System.Text.UTF8Encoding($false)))
                    if ($answer -notmatch '(?m)^REVIEW_STATUS=PASS\s*$') { throw 'REVIEWER_NO_PASS' }
                }
                Run-Tests $stage $attempt
                $diff = @(Verify-Changes $stage $before)
                $stageCommit = Commit-Changes $stage $diff
                $attemptSuccess = $true
                Log-Event 'STAGE_PASS' @{status='PASS';stage=$stage;attempt=$attempt;commit=$stageCommit}
                break
            } catch {
                Log-Event 'STAGE_FAIL' @{status='FAIL';stage=$stage;attempt=$attempt;error=$_.Exception.Message}
                Restore-Attempt $before
                if ($attempt -eq 2) { throw "STAGE_FAILED_TWICE=$stage" }
            }
        }
        if (-not $attemptSuccess) { throw "STAGE_NOT_COMPLETED=$stage" }
        if ($stage -eq 'engineer') { $state.engineer_commit = $stageCommit }
        $state.completed += $stage
        $state | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $StatePath -Encoding UTF8
    }
    if (-not (Test-Path -LiteralPath $Report)) { throw 'ACCEPTANCE_REPORT_NOT_FOUND' }
    Log-Event 'SESSION_COMPLETE' @{status='PASS';report=$Report;commit=(Invoke-Git @('rev-parse','--short','HEAD') | Select-Object -First 1)}
    Write-Host "AUTONOMY_STAGE3=PASS"
    Write-Host "REPORT=$Report"
} catch {
    $Failure = $_.Exception.Message
    if (($null -ne $state) -and ($state.completed -contains 'engineer') -and ($state.completed -notcontains 'reviewer') -and $state.engineer_commit) {
        try {
            $head = (& git -C $Dev rev-parse --short HEAD).Trim()
            if ($head -eq $state.engineer_commit -and @(Get-DirtyTracked).Count -eq 0) {
                & git -C $Dev -c user.name='SA Viral Bot Qwen' -c user.email='local-autonomy@localhost.invalid' revert --no-edit $head | Out-Null
                if ($LASTEXITCODE -ne 0) { throw 'GIT_REVERT_FAILED' }
                Log-Event 'ENGINEER_COMMIT_REVERTED' @{status='PASS';commit=$head}
                $state.completed = @($state.completed | Where-Object { $_ -ne 'engineer' })
                $state.engineer_commit = ''
                $state | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $StatePath -Encoding UTF8
            } else { Log-Event 'REVERT_NOT_SAFE' @{status='FAIL';head=$head;expected=$state.engineer_commit} }
        } catch { Log-Event 'REVERT_FAILED' @{status='FAIL';error=$_.Exception.Message} }
    }
    if (Test-Path -LiteralPath $Work) { Log-Event 'SESSION_STOP' @{status='FAIL';reason=$Failure} }
    Write-Warning "AUTONOMY_STAGE3=FAIL: $Failure"
} finally {
    $env:OPENCODE_CONFIG_CONTENT = $OldConfig
    if (Test-Path -LiteralPath $Work) {
        $summary = @(
            '# SA Viral Bot - Stage 3 controller session',
            "Start UTC: $($Started.ToString('o'))",
            "End UTC: $([DateTime]::UtcNow.ToString('o'))",
            "Branch: $ExpectedBranch",
            "Status: $(if($Failure){'FAIL'}else{'PASS'})",
            "Reason: $Failure",
            "Estimated hourly pod cost: USD $Rate",
            "Maximum estimated session authorization: USD $SessionBudgetUsd",
            'This launcher cannot stop RunPod or enforce your overall account spending ceiling.',
            'STOP RUNPOD POD NOW IF IDLE.'
        )
        $summary | Set-Content -LiteralPath (Join-Path $Work 'loop_report.md') -Encoding UTF8
    }
    Write-Host 'STOP RUNPOD POD NOW IF IDLE — billing continues.'
}
if ($Failure) { exit 1 }
exit 0
