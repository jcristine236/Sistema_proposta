@echo off
chcp 65001 >nul
cd /d "%~dp0"
net session >nul 2>&1 || (echo Clique com o botao direito e escolha "Executar como administrador". & pause & exit /b 1)
echo === Registrando o Portal CADDI no Agendador de Tarefas ===
schtasks /Create /F /TN "Portal CADDI - Servidor" /TR "\"%~dp0servico_servidor.bat\"" /SC ONSTART /RU SYSTEM /RL HIGHEST || goto erro
schtasks /Create /F /TN "Portal CADDI - Avisos" /TR "\"%~dp0notificar.bat\"" /SC DAILY /ST 07:30 /RU SYSTEM || goto erro
schtasks /Create /F /TN "Portal CADDI - Backup" /TR "\"%~dp0backup.bat\"" /SC DAILY /ST 23:00 /RU SYSTEM || goto erro
netsh advfirewall firewall delete rule name="Portal CADDI" >nul 2>&1
netsh advfirewall firewall add rule name="Portal CADDI" dir=in action=allow protocol=TCP localport=8000 >nul
schtasks /Run /TN "Portal CADDI - Servidor"
echo.
echo Pronto! O portal sobe sozinho quando o servidor liga (log em data\servidor.log),
echo os avisos saem todo dia as 07:30 e o backup roda as 23:00.
pause
exit /b 0
:erro
echo ERRO ao criar as tarefas agendadas.
pause
exit /b 1
