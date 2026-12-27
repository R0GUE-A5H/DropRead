param([string]$Folder,[switch]$Read,[switch]$SelfTest)
$ErrorActionPreference="Stop"
Add-Type -AssemblyName System.Security
$path=Join-Path $Folder "providers.dpapi"
$scope=[Security.Cryptography.DataProtectionScope]::CurrentUser
if($Read){
    if(![Console]::IsOutputRedirected){throw "Application pipe required"}
    $raw=[Security.Cryptography.ProtectedData]::Unprotect([IO.File]::ReadAllBytes($path),$null,$scope)
    [Console]::Write([Text.Encoding]::UTF8.GetString($raw))
    exit
}
$patterns=[ordered]@{
    GROQ_API_KEY='gsk_[a-zA-Z0-9_-]+'
    RESEND_API_KEY='re_[a-zA-Z0-9_-]+'
    LANGFUSE_SECRET_KEY='sk-lf-[a-zA-Z0-9-]+'
    LANGFUSE_PUBLIC_KEY='(?:pk-lf-[a-zA-Z0-9-]+|cm[a-z0-9]{18,})'
    GOOGLE_CLIENT_ID='[0-9]+-[a-zA-Z0-9-]+\.apps\.googleusercontent\.com'
    GOOGLE_CLIENT_SECRET='GOCSPX-[a-zA-Z0-9_-]+'
    NEWSAPI_KEY='\b[0-9a-fA-F]{32}\b'
}
function Save-DropReadKeys($values){
    $data=[Text.Encoding]::UTF8.GetBytes(($values|ConvertTo-Json -Compress))
    $protected=[Security.Cryptography.ProtectedData]::Protect($data,$null,$scope)
    [IO.File]::WriteAllBytes("$path.new",$protected)
    Move-Item -LiteralPath "$path.new" -Destination $path -Force
}
if($SelfTest){
    if(Test-Path $path){throw "Use an empty test directory"}
    Save-DropReadKeys @{fixture="test"}
    exit
}
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[Windows.Forms.Application]::EnableVisualStyles()
$form=New-Object Windows.Forms.Form
$form.Text="DropRead | Private local setup"
$form.ClientSize=New-Object Drawing.Size(620,462)
$form.StartPosition="CenterScreen"
$form.Font=New-Object Drawing.Font("Segoe UI",10)
function Add-DropReadControl($kind,$caption,$x,$y,$w,$h){
    $item=New-Object "Windows.Forms.$kind"
    $item.Text=$caption
    $item.SetBounds($x,$y,$w,$h)
    $form.Controls.Add($item)
    return $item
}
$null=Add-DropReadControl Label "Paste your key block or enter each value. Windows encrypts the saved fields for this user. Save checks provider metadata. No email, model generation or tracing." 16 12 585 48
$paste=Add-DropReadControl Button "Paste key block from clipboard" 16 62 300 34
$inputs=@{}
$y=112
foreach($key in $patterns.Keys){
    $null=Add-DropReadControl Label $key 16 $y 210 26
    $box=Add-DropReadControl TextBox "" 229 $y 374 26
    $box.UseSystemPasswordChar=$true
    $inputs[$key]=$box
    $y+=36
}
$status=Add-DropReadControl Label "Langfuse region: Japan. Check every field before saving." 16 371 585 32
$save=Add-DropReadControl Button "Save, check and open localhost:8080" 16 408 300 38
$paste.Add_Click({
    $block=[Windows.Forms.Clipboard]::GetText()
    foreach($key in $patterns.Keys){
        $inputs[$key].Text=[regex]::Match($block,$patterns[$key]).Value
    }
    $status.Text="Parsed the clipboard locally. Check for missing fields."
})
$save.Add_Click({
    $values=@{}
    foreach($key in $patterns.Keys){
        $value=$inputs[$key].Text.Trim()
        if(!$value -or $value -match '\s'){
            $status.Text="Missing or invalid field: $key"
            return
        }
        $values[$key]=$value
    }
    Save-DropReadKeys $values
    $form.DialogResult="OK"
    $form.Close()
})
if($form.ShowDialog() -ne "OK"){exit 2}
