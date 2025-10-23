@echo off
cd /d "C:\Users\Reah Jane\OneDrive\Desktop\PlantGo\plantgo-backend"
set PLANT_ID_API_KEY=iLEpYdHwzCV4rwTDGyqGloQdOwFKu3iQmw4rXHPAPJhzFFkI0g
echo Starting PlantGo Backend with Plant.id API key...
echo API Key: %PLANT_ID_API_KEY:~0,10%...
python app.py
pause

