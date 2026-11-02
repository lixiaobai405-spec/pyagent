#requires -Version 7.0
# Forward CLI arguments without changing machine settings or installing packages.
$agentArguments = @($args)
$ErrorActionPreference = 'Stop'
$projectRoot = $PSScriptRoot
$pythonPath = Join-Path $projectRoot '.venv\Scripts\python.exe'
$previousLocation = Get-Location
$agentExitCode = 2

try {
    Set-Location -LiteralPath $projectRoot
    if (-not (Test-Path -LiteralPath $pythonPath -PathType Leaf)) {
        Write-Host '[错误] 未找到项目虚拟环境 .venv\Scripts\python.exe。' -ForegroundColor Red
        Write-Host '请先按照 README.md 的“环境和安装”准备环境，再重新启动。'
    }
    else {
        & $pythonPath -X utf8 -c 'import python_agent, anthropic, dotenv, yaml'
        if ($LASTEXITCODE -ne 0) {
            Write-Host '[错误] 虚拟环境缺少项目或运行依赖。请在项目目录执行：' -ForegroundColor Red
            Write-Host 'uv sync --extra dev --locked'
        }
        else {
            & $pythonPath -X utf8 -m python_agent @agentArguments
            $agentExitCode = $LASTEXITCODE
            if ($agentExitCode -eq 2) {
                Write-Host ''
                Write-Host '若尚未配置模型，请复制 .env.example 为 .env，并填写自己的密钥和 MODEL_ID。' -ForegroundColor Yellow
                Write-Host '无需密钥的离线演示：start.cmd --demo'
            }
        }
    }
}
catch {
    Write-Host '[错误] 启动失败，请检查项目路径、虚拟环境和 PowerShell 7。' -ForegroundColor Red
}
finally {
    Set-Location -LiteralPath $previousLocation.Path
}

exit $agentExitCode
