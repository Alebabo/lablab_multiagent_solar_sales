@echo off
for /f "tokens=2" %%P in ('tasklist /fi "imagename eq python.exe" /v ^| findstr /i "telegram_polling_bot.py"') do taskkill /pid %%P /f
