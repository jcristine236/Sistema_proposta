@echo off
chcp 65001 >nul
net session >nul 2>&1 || (echo Execute como administrador. & pause & exit /b 1)
schtasks /End /TN "Portal CADDI - Servidor" >nul 2>&1
schtasks /Delete /F /TN "Portal CADDI - Servidor"
schtasks /Delete /F /TN "Portal CADDI - Avisos"
schtasks /Delete /F /TN "Portal CADDI - Backup"
netsh advfirewall firewall delete rule name="Portal CADDI" >nul 2>&1
echo Tarefas removidas.
pause
