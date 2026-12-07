@echo off
cd /d "%~dp0"
echo Arranque opcional del buscador web local (no usa claves ni tokens de IA).
docker version --format "{{.Server.Version}}" >nul 2>nul || goto sin_docker
set "version="
for /f "tokens=1 delims=." %%V in ('docker version --format "{{.Server.Version}}"') do set "version=%%V"
if not defined version goto sin_docker
if %version% LSS 28 goto version_antigua
where py >nul 2>nul
if errorlevel 1 (
  python buscador_local\preparar.py
) else (
  py -3 buscador_local\preparar.py
)
if errorlevel 1 goto error_fin
docker compose -f buscador_local\compose.yml up -d
if errorlevel 1 goto error_fin
echo.
echo Configura el puerto 8878 en Oficina ^> Buscador ^> Busqueda de webs candidatas.
echo En la primera ejecucion, deja que termine el arranque antes de buscar.
echo Para pararlo: docker compose -f buscador_local\compose.yml down
goto listo
:sin_docker
echo Abre Docker Desktop y espera a que el motor este en marcha.
goto error_fin
:version_antigua
echo Actualiza Docker a la version 28 o posterior para usar el puerto solo en este PC.
goto error_fin
:error_fin
echo Sin buscador externo puedes seguir usando los datos de Overture o la busqueda manual.
:listo
pause
