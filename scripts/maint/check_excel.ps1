# Used by check_excel.py: opens a workbook in a hidden Excel of its own and prints {"problems": [...]}.
param([string]$Path, [string]$PidFile)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$problems = New-Object System.Collections.Generic.List[string]
$excel = $null
$book = $null
try {
    $excel = New-Object -ComObject Excel.Application  # always a new process
    Add-Type -Namespace Htp -Name Win -MemberDefinition '[DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint pid);'
    $owner = [uint32]0
    [void][Htp.Win]::GetWindowThreadProcessId([IntPtr]$excel.Hwnd, [ref]$owner)
    Set-Content -LiteralPath $PidFile -Value $owner -Encoding ascii
    $excel.DisplayAlerts = $false
    $excel.AutomationSecurity = 3  # no macros
    $m = [Type]::Missing
    try {
        # Read-only, not added to the recent files. With alerts off, a file Excel would offer to repair fails here.
        $book = $excel.Workbooks.Open($Path, 0, $true, $m, $m, $m, $true, $m, $m, $m, $false, $m, $false)
    } catch {
        $problems.Add("It does not open without a repair: $($_.Exception.Message)")
    }
    if ($book) {
        if ($excel.Caption -match 'Repair' -or $book.Name -match 'Repair') { $problems.Add('Excel repaired it while opening.') }
        $excel.CalculateFull()
        $tables = 0
        foreach ($sheet in $book.Worksheets) {
            $tables += $sheet.ListObjects.Count
            $wrong = $null
            try { $wrong = $sheet.UsedRange.SpecialCells(-4123, 16) } catch { }  # formulas with errors; throws when there are none
            if ($wrong) { $problems.Add("Formula errors on $($sheet.Name): $($wrong.Address($false, $false))") }
        }
        if ($tables -eq 0) { $problems.Add('It has no table: Excel dropped it or it was never there.') }
    }
} catch {
    $problems.Add("The check failed: $($_.Exception.Message)")
} finally {
    if ($book) { $book.Close($false) }
    if ($excel) {
        # A file the user double-clicked meanwhile may have landed in this Excel: then leave it to them.
        if ($excel.Workbooks.Count -eq 0) { $excel.Quit() } else { $excel.Visible = $true }
        [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($excel)
    }
}
ConvertTo-Json -Compress @{ problems = @($problems) }
