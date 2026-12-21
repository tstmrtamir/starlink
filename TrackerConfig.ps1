Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()

$form = New-Object System.Windows.Forms.Form
$form.Text = 'GPS Tracker Configuration'
$form.ClientSize = New-Object System.Drawing.Size(680, 555)
$form.StartPosition = 'CenterScreen'

function Label($text, $x, $y, $width) {
    $c = New-Object System.Windows.Forms.Label
    $c.Text = $text; $c.SetBounds($x, $y, $width, 24)
    $form.Controls.Add($c)
}
function Button($text, $x, $y, $width) {
    $c = New-Object System.Windows.Forms.Button
    $c.Text = $text; $c.SetBounds($x, $y, $width, 32)
    $form.Controls.Add($c)
    return $c
}
Label 'Tracker port:' 15 20 90
$ports = New-Object System.Windows.Forms.ComboBox
$ports.SetBounds(105, 16, 110, 28)
$ports.DropDownStyle = 'DropDownList'
$form.Controls.Add($ports)
$refresh = Button 'Refresh ports' 225 14 115
Label 'Use the tracker serial port (previously COM10).' 355 20 310
$read = Button 'Read settings' 15 60 140
Label 'Server address:' 15 113 100
$server = New-Object System.Windows.Forms.TextBox
$server.SetBounds(115, 109, 300, 27)
$form.Controls.Add($server)
$write = Button 'Set server' 425 106 120
Label 'Enter a hostname or IP address and port, e.g. 203.0.113.10:9096' 15 145 630
Label 'Location interval:' 15 181 110
$interval = New-Object System.Windows.Forms.TextBox
$interval.SetBounds(130, 177, 120, 27)
$form.Controls.Add($interval)
$writeInterval = Button 'Set interval' 265 174 120
Label 'Units and supported range are not confirmed.' 400 181 265
$log = New-Object System.Windows.Forms.TextBox
$log.SetBounds(15, 220, 650, 290)
$log.Multiline = $true; $log.ReadOnly = $true; $log.ScrollBars = 'Vertical'
$log.Font = New-Object System.Drawing.Font('Consolas', 10)
$log.Anchor = 'Top,Bottom,Left,Right'
$form.Controls.Add($log)
Label 'Close other programs using the port before connecting.' 15 523 620

function Refresh-Ports {
    $previous = [string]$ports.SelectedItem
    $ports.Items.Clear()
    foreach ($name in ([System.IO.Ports.SerialPort]::GetPortNames() | Sort-Object)) { [void]$ports.Items.Add($name) }
    if ($previous -and $ports.Items.Contains($previous)) { $ports.SelectedItem = $previous }
    elseif ($ports.Items.Contains('COM10')) { $ports.SelectedItem = 'COM10' }
    elseif ($ports.Items.Count -gt 0) { $ports.SelectedIndex = 0 }
}
function Send-Queries([string[]]$commands) {
    if (-not $ports.SelectedItem) { throw 'Select a serial port first.' }
    $serial = New-Object System.IO.Ports.SerialPort ([string]$ports.SelectedItem), 115200, 'None', 8, 'One'
    try {
        $serial.Open()
        $responses = @()
        foreach ($command in $commands) {
            $serial.DiscardInBuffer()
            $serial.Write($command + "`r`n")
            Start-Sleep -Milliseconds 1200
            $response = $serial.ReadExisting().Trim()
            if (-not $response) { $response = '(no response)' }
            $log.AppendText("> $command`r`n$response`r`n`r`n")
            $responses += $response
        }
        return $responses
    } finally {
        if ($serial.IsOpen) { $serial.Close() }
        $serial.Dispose()
    }
}
function Show-Error($message) {
    [void][System.Windows.Forms.MessageBox]::Show($message, 'Tracker configuration', 'OK', 'Error')
}
$refresh.Add_Click({ Refresh-Ports })
$read.Add_Click({
    try {
        $form.Cursor = 'WaitCursor'
        $result = @(Send-Queries @('AT+DEVICEID?', 'AT+DEVICETYPE?', 'AT+TIMEZONE?', 'AT+TRACKERSERVER?', 'AT+LOCATIONINTERVAL?', 'AT+ICCID?', 'AT+APN?'))
        if ($result[3] -match '(?m)^\+TRACKERSERVER[=:]\s*([^\r\n]+)') { $server.Text = $Matches[1].Trim() }
        if ($result[4] -match '(?m)^\+LOCATIONINTERVAL[=:]\s*([0-9]+)') { $interval.Text = $Matches[1] }
    } catch { Show-Error $_.Exception.Message } finally { $form.Cursor = 'Default' }
})
$write.Add_Click({
    $value = $server.Text.Trim()
    if ($value -notmatch '^(?<host>[A-Za-z0-9][A-Za-z0-9.-]{0,252}):(?<port>[0-9]{1,5})$' -or [int]$Matches['port'] -lt 1 -or [int]$Matches['port'] -gt 65535) {
        Show-Error 'Enter a hostname or IPv4 address followed by a port from 1 to 65535, for example 203.0.113.10:9096.'
        return
    }
    try {
        $form.Cursor = 'WaitCursor'
        $result = @(Send-Queries @("AT+TRACKERSERVER=$value", 'AT+TRACKERSERVER?'))
        if ($result[0] -match '(?m)^OK\s*$' -and $result[1] -match '(?m)^\+TRACKERSERVER[=:]\s*([^\r\n]+)' -and $Matches[1].Trim() -eq $value) {
            [void][System.Windows.Forms.MessageBox]::Show('Server accepted and verified by reading it back.', 'Tracker configuration')
        } else { Show-Error 'Could not verify the server setting. Check the response log.' }
    } catch { Show-Error $_.Exception.Message } finally { $form.Cursor = 'Default' }
})
$writeInterval.Add_Click({
    $value = $interval.Text.Trim()
    $number = 0
    if ($value -notmatch '^[0-9]{1,10}$' -or -not [int]::TryParse($value, [ref]$number) -or $number -lt 1) {
        Show-Error 'Enter a positive whole number. The device-supported range is not confirmed.'
        return
    }
    try {
        $form.Cursor = 'WaitCursor'
        $result = @(Send-Queries @("AT+LOCATIONINTERVAL=$number", 'AT+LOCATIONINTERVAL?'))
        if ($result[0] -notmatch '(?m)^ERROR\s*$' -and $result[0] -ne '(no response)' -and $result[1] -match '(?m)^\+LOCATIONINTERVAL[=:]\s*([0-9]+)' -and $Matches[1] -eq "$number") {
            $interval.Text = "$number"
            [void][System.Windows.Forms.MessageBox]::Show('Interval verified by reading it back.', 'Tracker configuration')
        } else { Show-Error 'Could not verify the interval setting. Check the response log.' }
    } catch { Show-Error $_.Exception.Message } finally { $form.Cursor = 'Default' }
})
Refresh-Ports
[void]$form.ShowDialog()
